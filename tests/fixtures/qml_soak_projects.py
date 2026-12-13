"""Drive two same-title projects through one long-lived PySide6 application."""

from __future__ import annotations

import argparse
import json
import logging
import os
import random
import sys
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from queue import Queue
from typing import TypeVar

from soak_painted_graph_support import PORTS, register_painted_graph

from qtpy_mcp import registry
from qtpy_mcp.client import QtClient
from qtpy_mcp.json_types import as_json_object
from qtpy_mcp.probe import install
from qtpy_mcp.probe._qt import QtCore, QtGui, QtWidgets, native

_LOG = logging.getLogger(__name__)
_Result = TypeVar("_Result")
_MODES = ("app", "idle", "read", "active")
_DOCS = ("projectA", "projectB")


class _Project(QtCore.QObject):
    def __init__(self, name: str, journal: Path) -> None:
        super().__init__()
        self._name = name
        self._journal = journal
        self.revision = 0
        self._value = "baseline"
        self._connected = False

    @QtCore.Property(str, constant=True)
    def documentId(self) -> str:
        return self._name

    @QtCore.Property(str)
    def value(self) -> str:
        return self._value

    @QtCore.Property(bool)
    def connected(self) -> bool:
        return self._connected

    @QtCore.Slot(str, int, bool, bool)
    def decide(self, value: str, birth: int, accept: bool, connected: bool) -> None:
        event = {
            "document": self._name,
            "key": "record-1",
            "value": value,
            "birth": birth,
            "edge": ["output-0", "input-1"] if connected else [],
        }
        with self._journal.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"kind": "attempt", "accept": accept, **event}) + "\n")
            if accept:
                self.revision += 1
                self._value = value
                self._connected = connected
                stream.write(
                    json.dumps(
                        {
                            "kind": "commit",
                            "revision": self.revision,
                            **event,
                        }
                    )
                    + "\n"
                )
                stream.flush()
                os.fsync(stream.fileno())


class _GuiQueue:
    """Run direct Qt control actions and observations on the GUI thread."""

    def __init__(self) -> None:
        self._pending: Queue[Callable[[], None]] = Queue()
        self._last_tick: float | None = None
        self._max_gap = 0.0

    def heartbeat_ms(self) -> float:
        gap = self._max_gap
        self._max_gap = 0.0
        return gap * 1000

    def call(self, action: Callable[[], _Result]) -> _Result:
        result: Future[_Result] = Future()

        def complete() -> None:
            try:
                value = action()
            except Exception as exc:  # Transfer any fixture failure to the test driver.
                _LOG.error("GUI fixture action failed", exc_info=True)
                result.set_exception(exc)
            else:
                result.set_result(value)

        self._pending.put(complete)
        return result.result(timeout=8)

    def drain(self) -> None:
        now = time.monotonic()
        if self._last_tick is not None:
            self._max_gap = max(self._max_gap, now - self._last_tick)
        self._last_tick = now
        if not self._pending.empty():
            self._pending.get_nowait()()


class _Host:
    def __init__(self, journal: Path) -> None:
        self.projects = {name: _Project(name, journal) for name in _DOCS}
        source = Path(__file__).resolve().parent / "qml" / "soak_project.qml"
        self.views = {}
        for name, model in self.projects.items():
            view = native("QtQuick").QQuickView()
            view.rootContext().setContextProperty("project", model)
            view.setTitle("Shared title")
            view.setSource(QtCore.QUrl.fromLocalFile(str(source)))
            assert view.rootObject() is not None, view.errors()
            view.show()
            self.views[name] = view

    def root(self, name: str) -> QtCore.QObject:
        root = self.views[name].rootObject()
        assert isinstance(root, QtCore.QObject)
        return root

    def draft(self, name: str) -> QtCore.QObject:
        item = self.root(name).findChild(QtCore.QObject, "recordDraft")
        assert item is not None
        return item

    def state(self, name: str) -> tuple[int, str, bool]:
        model = self.projects[name]
        return model.revision, model.value, model.connected

    def drag_ports(self, name: str, source: list[int], target: list[int]) -> None:
        view = self.views[name]
        test = native("QtTest").QTest
        button = QtCore.Qt.MouseButton.LeftButton
        modifiers = QtCore.Qt.KeyboardModifier.NoModifier
        test.mousePress(view, button, modifiers, QtCore.QPoint(*source))
        test.mouseMove(view, QtCore.QPoint(*target))
        test.mouseRelease(view, button, modifiers, QtCore.QPoint(*target))

    def grab_landmarks(self, name: str) -> tuple[str, bool]:
        return _landmarks(self.views[name].grabWindow())

    def close(self) -> None:
        for view in self.views.values():
            view.close()
            view.deleteLater()
        QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def _landmarks(image: QtGui.QImage) -> tuple[str, bool]:
    assert not image.isNull(), "project capture returned a null image"
    project = image.pixelColor(round(image.width() * 0.88), round(image.height() * 0.78)).name()
    # The midpoint of the graph edge is (90, 116) in the 340-by-200 fixture.
    x, y = round(image.width() * 90 / 340), round(image.height() * 116 / 200)
    colors = {image.pixelColor(x + dx, y + dy).name() for dx in (-1, 0, 1) for dy in (-1, 0, 1)}
    return project, "#f2dc82" in colors


def _find(client: QtClient, object_name: str, root: str | None = None) -> str:
    result = as_json_object(
        client.call("find_semantic", object_name=object_name, root_ref=root, min_score=1.0)
    )
    matches = result["widgets"]
    assert isinstance(matches, list) and len(matches) == 1, result
    ref = as_json_object(matches[0])["ref"]
    assert isinstance(ref, str)
    return ref


class _Driver:
    def __init__(self, host: _Host, gui: _GuiQueue, client: QtClient | None, active: bool) -> None:
        self.host, self.gui, self.client, self.active = host, gui, client, active
        self.expected = dict.fromkeys(_DOCS, (0, "baseline", False))

    def _property(self, doc: str, key: str) -> object:
        return self.gui.call(lambda: self.host.root(doc).property(key))

    def _wait_for(self, doc: str, key: str, predicate: Callable[[object], bool]) -> object:
        deadline = time.monotonic() + 8
        while True:
            value = self._property(doc, key)
            if predicate(value):
                return value
            assert time.monotonic() < deadline, (doc, key, value)
            time.sleep(0.01)

    def _invoke(self, doc: str, method: str, arg: bool | None = None) -> None:
        if self.active:
            assert self.client is not None
            self.client.invoke_slot(_find(self.client, doc), method, [] if arg is None else [arg])
            return
        if arg is None:
            assert self.gui.call(
                lambda: QtCore.QMetaObject.invokeMethod(self.host.root(doc), method)
            )
        else:
            assert self.gui.call(
                lambda: QtCore.QMetaObject.invokeMethod(
                    self.host.root(doc), method, native("QtCore").Q_ARG(bool, arg)
                )
            )

    def _type(self, doc: str, value: str) -> None:
        if self.active:
            assert self.client is not None
            ref = _find(self.client, "recordDraft", _find(self.client, doc))
            self.client.set_property(ref, "text", value)
        else:
            assert self.gui.call(lambda: self.host.draft(doc).setProperty("text", value))

    def _edit_graph(self, doc: str) -> bool:
        previous = self.expected[doc][2]
        assert self._property(doc, "draftEdge") is previous
        source, target = ([20 + x, 72 + y] for x, y in PORTS)
        if self.active:
            assert self.client is not None
            ref = _find(self.client, doc)
            self.client.call(
                "drag",
                source={"ref": ref, "position": source},
                target={"ref": ref, "position": target},
            )
        else:
            self.gui.call(lambda: self.host.drag_ports(doc, source, target))
        assert self._property(doc, "edgeGestures") == 1
        assert self._property(doc, "draftEdge") is not previous
        self._invoke(doc, "undoEdge")
        assert self._property(doc, "draftEdge") is previous
        self._invoke(doc, "redoEdge")
        assert self._property(doc, "draftEdge") is not previous
        return not previous

    def _capture(self, doc: str) -> tuple[str, bool]:
        expected = "#59b6df" if doc == "projectA" else "#d68b56"
        if self.client is not None:
            image = QtGui.QImage.fromData(self.client.screenshot(ref=_find(self.client, doc)))
            landmark, edge = _landmarks(image)
        else:
            landmark, edge = self.gui.call(lambda: self.host.grab_landmarks(doc))
        assert landmark == expected, (doc, landmark, expected)
        return landmark, edge

    def cycle(self, doc: str, cycle: int, accept: bool) -> None:
        started = time.monotonic()
        self._wait_for(doc, "currentBirth", lambda value: isinstance(value, int) and value > 0)
        previous_birth = self._property(doc, "currentBirth")
        value = f"draft-{cycle}-{doc}"
        if self.client is not None:
            self.client.snapshot()
            _find(self.client, "recordDraft", _find(self.client, doc))
        self._type(doc, value)
        self._invoke(doc, "setEditorVisible", False)
        self._invoke(doc, "setEditorVisible", True)
        assert self._property(doc, "currentBirth") == previous_birth
        assert self.gui.call(lambda: self.host.draft(doc).property("text")) == value
        proposed_edge = self._edit_graph(doc)
        self._invoke(doc, "beginSave")
        self._wait_for(doc, "popupOpen", lambda state: state is True)
        capture = cycle <= 2 or cycle % 25 == 0
        landmark = self._capture(doc)[0] if capture else None
        self._invoke(doc, "finishSave", accept)
        self._wait_for(doc, "popupOpen", lambda state: state is False)
        if accept:
            self.expected[doc] = (self.expected[doc][0] + 1, value, proposed_edge)
        self._invoke(doc, "replaceEditor")
        birth = self._wait_for(
            doc, "currentBirth", lambda state: bool(state) and state != previous_birth
        )
        assert self.gui.call(lambda: self.host.draft(doc).property("text")) == self.expected[doc][1]
        assert self._property(doc, "draftEdge") is self.expected[doc][2]
        if capture:
            _, restored_edge = self._capture(doc)
            assert restored_edge is self.expected[doc][2], (doc, birth, restored_edge)
        for name, expected in self.expected.items():
            assert self.gui.call(lambda name=name: self.host.state(name)) == expected, (
                name,
                expected,
            )
        print(
            json.dumps(
                {
                    "kind": "cycle",
                    "cycle": cycle,
                    "document": doc,
                    "accept": accept,
                    "old_birth": previous_birth,
                    "new_birth": birth,
                    "expected_revision": self.expected[doc][0],
                    "landmark": landmark,
                    "cycle_ms": (time.monotonic() - started) * 1000,
                    "max_heartbeat_gap_ms": self.gui.call(self.gui.heartbeat_ms),
                }
            ),
            flush=True,
        )


def _drive(
    host: _Host, gui: _GuiQueue, mode: str, instance: str, cycles: int, seconds: float, seed: int
) -> None:
    rng = random.Random(seed)
    client = QtClient.connect(instance) if mode in ("read", "active") else None
    driver = _Driver(host, gui, client, mode == "active")
    started = time.monotonic()
    cycle = 0
    try:
        while cycle < cycles or time.monotonic() - started < seconds:
            cycle += 1
            doc = _DOCS[(cycle - 1) % 2]
            driver.cycle(doc, cycle, (cycle - 1) % 4 < 2)
            if seconds:
                time.sleep(rng.uniform(0.08, 0.22))
    finally:
        if client is not None:
            client.close()
    print(
        json.dumps({"kind": "complete", "cycles": cycle, "seconds": time.monotonic() - started}),
        flush=True,
    )


def _run(journal: Path, mode: str, cycles: int, seconds: float, seed: int) -> None:
    app = QtWidgets.QApplication([])
    app.setQuitOnLastWindowClosed(False)
    register_painted_graph()
    host = _Host(journal)
    gui = _GuiQueue()
    probe = None if mode == "app" else install(port=0, name="qml-soak-projects")
    assert mode == "app" or probe is not None
    instance = probe.instance_id if probe is not None else ""
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            run = executor.submit(_drive, host, gui, mode, instance, cycles, seconds, seed)
            timer = QtCore.QTimer()
            timer.setInterval(5)

            def tick() -> None:
                gui.drain()
                if run.done():
                    timer.stop()
                    app.quit()

            timer.timeout.connect(tick)
            timer.start()
            assert app.exec() == 0
            assert run.done(), "GUI loop exited before the workflow"
            run.result()
    finally:
        if probe is not None:
            probe.shutdown()
        host.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=_MODES)
    parser.add_argument("journal", type=Path)
    parser.add_argument("--cycles", type=int, default=4)
    parser.add_argument("--seconds", type=float, default=0)
    parser.add_argument("--seed", type=int, default=6512)
    args = parser.parse_args()
    assert args.cycles >= 4 and args.seconds >= 0
    assert os.environ.get("QTPY_MCP_PROBE") != "1", "disable automatic probe installation"
    # Exclusive initialization protects evidence from a prior run.
    with args.journal.open("x", encoding="utf-8") as stream:
        stream.write(
            json.dumps(
                {
                    "kind": "manifest",
                    "mode": args.mode,
                    "seed": args.seed,
                    "python": sys.version.split()[0],
                    "qt": QtCore.qVersion(),
                }
            )
            + "\n"
        )
    os.environ[registry._ENV_DIR] = str(args.journal.resolve().with_suffix(".registry"))
    _run(args.journal, args.mode, args.cycles, args.seconds, args.seed)
