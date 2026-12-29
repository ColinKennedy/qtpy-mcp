"""Probe shutdown: deterministic, host-free coverage of the exit-crash fix.

A host such as Nuke finalises Python right after ``aboutToQuit``; any Qt-delivered Python callback
that runs afterwards crashes it. These tests assert the real state shutdown leaves behind: the
``_down`` flag, the registry entry, the listening socket, client sockets, queued dispatches and
capture timers.
"""

from __future__ import annotations

import gc
import json
import os
import socket
import subprocess
import sys
import time
import weakref
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Protocol

import pytest

from qtpy_mcp import registry
from qtpy_mcp.json_types import JsonObject, as_json_object
from qtpy_mcp.probe import Probe, install
from qtpy_mcp.probe._qt import QT_BINDING, QtCore, QtWidgets, native
from qtpy_mcp.probe._quick import quick_module
from qtpy_mcp.probe.recording import RecordingManager, _Recording
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.rpc_server import JsonRpcServer

pytestmark = pytest.mark.qt

FIXTURES = Path(__file__).resolve().parent / "fixtures"
SRC = Path(__file__).resolve().parents[1] / "src"
HAS_QUICK = quick_module() is not None
needs_quick = pytest.mark.skipif(not HAS_QUICK, reason="QtQuick is not installed")


# (1) idempotent shutdown, registry, sockets ---------------------------------------------------


# PyQt cannot instantiate QMessageLogContext; the handler only forwards it to the previous one.
_NO_CONTEXT: QtCore.QMessageLogContext = None  # type: ignore[assignment]


class _Hook(Protocol):
    """A callback handed to ``atexit``."""

    def __call__(self, *args: object) -> object:
        """Run the callback."""


def _pump(qapp: QtWidgets.QApplication, seconds: float = 0.3) -> None:
    deadline = time.monotonic() + seconds

    while time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.005)


def _registered_ids() -> list[str]:
    # list_instances() hides entries whose port is closed, so look at the files themselves.
    return [path.stem for path in registry.registry_dir().glob("*.json")]


def _request(method: str = "ping", request_id: int = 1, token: str = "") -> bytes:
    body = {"jsonrpc": "2.0", "method": method, "id": request_id, "token": token}

    return json.dumps(body).encode() + b"\n"


@pytest.fixture
def isolated_registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the instance registry at a temporary folder."""
    monkeypatch.setenv(registry._ENV_DIR, str(tmp_path))

    return tmp_path


@pytest.fixture
def probe(qapp: QtWidgets.QApplication, isolated_registry: Path) -> Iterator[Probe]:
    """Provide a probe and shut it down afterwards."""
    p = Probe(qapp, port=0, name="shutdown-test")
    assert p.start()
    _pump(qapp, 0.05)

    yield p
    p.shutdown()
    p.setParent(None)
    p.deleteLater()
    qapp.processEvents()


@pytest.fixture
def rpc_server(qapp: QtWidgets.QApplication) -> Iterator[tuple[JsonRpcServer, list[str]]]:
    """Start an RPC server that records the methods it dispatches."""
    calls: list[str] = []

    def spy(method: str, params: dict[str, object]) -> str:
        calls.append(method)

        return "ok"

    server = JsonRpcServer(spy)
    assert server.start(0)

    yield server, calls
    server.close()
    server.setParent(None)
    server.deleteLater()
    qapp.processEvents()


def _is_down(probe: Probe) -> bool:
    """Read ``_down`` through a call so mypy does not narrow it across ``shutdown()``."""
    return bool(probe._down)


def _is_running(recording: _Recording) -> bool:
    """Same for a recording's ``running`` flag, which ``stop_all`` flips."""
    return bool(recording.running)


def _assert_stopped_probe(probe: Probe) -> None:
    """Assert the probe is down, unregistered and not listening."""
    assert _is_down(probe)
    assert probe.instance_id not in _registered_ids()
    assert not probe._rpc._server.isListening()


@pytest.mark.requires_socket
def test_shutdown_is_idempotent_and_leaves_registry(
    qapp: QtWidgets.QApplication, probe: Probe
) -> None:
    """A second shutdown is harmless and the probe stays unregistered."""
    assert probe.instance_id in _registered_ids()
    assert not _is_down(probe)

    probe.shutdown()
    _assert_stopped_probe(probe)
    assert probe._rpc._closed

    probe.shutdown()  # a second call changes nothing and raises nothing
    assert _is_down(probe)
    assert probe.instance_id not in _registered_ids()


@pytest.mark.requires_socket
def test_shutdown_disconnects_clients_and_refuses_new_connections(
    qapp: QtWidgets.QApplication, probe: Probe
) -> None:
    """Shutdown hangs up existing clients and stops listening."""
    port = probe.port()
    client = socket.create_connection(("127.0.0.1", port), timeout=5)

    try:
        client.sendall(_request(token=probe._token))
        client.settimeout(5)
        _pump(qapp, 0.3)
        assert b"pong" in client.recv(4096)  # served while up
        assert probe._rpc._buffers  # the server tracks this client

        probe.shutdown()
        _pump(qapp, 0.3)

        assert not probe._rpc._buffers

        try:
            data = client.recv(4096)
        except ConnectionError:  # an abort may surface as a reset instead of a clean EOF
            data = b""

        assert b"" == data  # the server side hung up

        # Linux refuses at once; Windows retries the SYN first, so a short timeout also means
        # "nobody is accepting".
        with pytest.raises((ConnectionRefusedError, TimeoutError)):
            socket.create_connection(("127.0.0.1", port), timeout=3).close()
    finally:
        client.close()


# (2) nothing runs after shutdown ---------------------------------------------------------------


def test_message_handler_ignores_messages_after_shutdown(probe: Probe) -> None:
    """Qt messages after shutdown are not collected."""
    probe._message_handler(QtCore.QtMsgType.QtWarningMsg, _NO_CONTEXT, "up")
    assert ["up"] == [m["message"] for m in probe._messages]
    probe.shutdown()
    probe._message_handler(QtCore.QtMsgType.QtWarningMsg, _NO_CONTEXT, "down")
    assert ["up"] == [m["message"] for m in probe._messages]


@pytest.mark.requires_socket
def test_queued_dispatch_is_dropped_when_closed(
    qapp: QtWidgets.QApplication, rpc_server: tuple[JsonRpcServer, list[str]]
) -> None:
    """A call queued before close never reaches the handler."""
    server, calls = rpc_server
    client = socket.create_connection(("127.0.0.1", server.port()), timeout=5)

    try:
        client.sendall(_request("first"))
        deadline = time.monotonic() + 3

        while not calls and time.monotonic() < deadline:  # control: it does run while open
            qapp.processEvents()

        assert ["first"] == calls
        # Queue a dispatch (data read, single-shot timer pending), then close before it fires.
        client.sendall(_request("second", 2))
        deadline = time.monotonic() + 3

        while not any(server._buffers) and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.005)

        client.settimeout(0.2)
        server._on_data(next(iter(server._buffers)))  # reads "second", queues the dispatch
        server.close()
        _pump(qapp, 0.3)
        assert ["first"] == calls  # the queued "second" never reached the handler
    finally:
        client.close()


@pytest.mark.requires_socket
def test_callbacks_after_close_touch_nothing(
    qapp: QtWidgets.QApplication, rpc_server: tuple[JsonRpcServer, list[str]]
) -> None:
    """Socket callbacks arriving after close do nothing."""
    server, calls = rpc_server
    client = socket.create_connection(("127.0.0.1", server.port()), timeout=5)

    try:
        deadline = time.monotonic() + 3

        while not server._buffers and time.monotonic() < deadline:
            qapp.processEvents()

        sock = next(iter(server._buffers))
        client.sendall(_request("late"))
        server.close()
        assert not server._buffers

        server._on_connection()
        server._on_data(sock)
        server._dispatch_later(sock, {"jsonrpc": "2.0", "method": "late", "id": 9})
        server._cleanup(sock)
        _pump(qapp, 0.2)

        assert [] == calls  # no handler ran
        assert not server._buffers  # no socket was (re)registered or buffered
    finally:
        client.close()


@pytest.mark.requires_socket
def test_dispatch_later_ignores_a_tracked_socket_once_closed(
    qapp: QtWidgets.QApplication, rpc_server: tuple[JsonRpcServer, list[str]]
) -> None:
    """A tracked socket is not dispatched once the server closes."""
    server, calls = rpc_server
    client = socket.create_connection(("127.0.0.1", server.port()), timeout=5)

    try:
        deadline = time.monotonic() + 3

        while not server._buffers and time.monotonic() < deadline:
            qapp.processEvents()

        sock = next(iter(server._buffers))
        request = {"jsonrpc": "2.0", "method": "late", "id": 1}
        server._dispatch_later(sock, request)  # control: a tracked socket is served while open
        assert ["late"] == calls
        server._closed = True
        server._dispatch_later(sock, request)
        assert ["late"] == calls
    finally:
        client.close()


def _record_messages() -> list[str]:
    """Install a message handler and return the list it fills."""
    seen: list[str] = []

    def earlier(_msg_type: object, _context: object, message: str) -> None:
        seen.append(message)

    QtCore.qInstallMessageHandler(earlier)

    return seen


def test_shutdown_restores_the_previous_message_handler(
    qapp: QtWidgets.QApplication, isolated_registry: Path
) -> None:
    """The earlier Qt message handler is put back."""
    seen = _record_messages()
    p = Probe(qapp, port=0, name="handler-test")

    try:
        QtCore.qWarning("while up")
        assert "while up" in [m["message"] for m in p._messages]
        p.shutdown()
        p._messages.clear()
        seen.clear()
        QtCore.qWarning("after down")
        assert ["after down"] == seen  # Qt is back to the earlier handler
        assert p._messages == type(p._messages)(maxlen=p._messages.maxlen)  # probe saw nothing
    finally:
        QtCore.qInstallMessageHandler(None)
        p.shutdown()
        p.setParent(None)
        p.deleteLater()
        qapp.processEvents()


@pytest.mark.requires_socket
def test_probe_rpc_does_not_dispatch_after_shutdown(
    qapp: QtWidgets.QApplication, probe: Probe, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No request is dispatched after shutdown."""
    seen: list[str] = []
    monkeypatch.setattr(probe, "_dispatch", lambda method, params: seen.append(method))
    client = socket.create_connection(("127.0.0.1", probe.port()), timeout=5)

    try:
        client.sendall(_request("ping", token=probe._token))
        probe.shutdown()
        _pump(qapp, 0.3)
        assert [] == seen
    finally:
        client.close()


# (3) aboutToQuit and the atexit backstop ---------------------------------------------------------


def test_about_to_quit_shuts_probe_down(qapp: QtWidgets.QApplication, probe: Probe) -> None:
    """Qt's ``aboutToQuit`` signal shuts the probe down."""
    assert not _is_down(probe)
    qapp.aboutToQuit.emit()
    _assert_stopped_probe(probe)


def _assert_backstop_removed(backstops: list[_Hook], p: Probe, unregistered: list[_Hook]) -> None:
    """Assert the atexit hook was removed and the probe is down."""
    assert unregistered == backstops
    assert p._down
    assert p.instance_id not in _registered_ids()


def test_atexit_backstop_registered_once_and_safe_after_shutdown(
    qapp: QtWidgets.QApplication, isolated_registry: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One atexit hook is registered and removed again on shutdown."""
    registered: list[tuple[_Hook, tuple[object, ...]]] = []
    unregistered: list[_Hook] = []

    def spy(func: _Hook, *args: object) -> _Hook:
        registered.append((func, args))

        return func

    monkeypatch.setattr("qtpy_mcp.probe.atexit.register", spy)
    monkeypatch.setattr("qtpy_mcp.probe.atexit.unregister", unregistered.append)
    p = Probe(qapp, port=0, name="atexit-test")

    try:
        assert p.start()
        backstops = [f for f, _ in registered if f == p._shutdown_at_exit]
        assert 1 == len(backstops)
        assert 1 == len(registered)

        p.shutdown()
        assert p._down
        assert unregistered == backstops
        backstops[0]()  # safe after shutdown
        _assert_backstop_removed(backstops, p, unregistered)
    finally:
        p.shutdown()
        p.setParent(None)
        p.deleteLater()
        qapp.processEvents()


def test_atexit_backstop_performs_shutdown_when_quit_never_fired(probe: Probe) -> None:
    """The atexit hook shuts down a probe that never saw a quit."""
    assert not _is_down(probe)
    probe._shutdown_at_exit()
    assert _is_down(probe)
    assert probe.instance_id not in _registered_ids()


def _assert_fully_down(probe: Probe) -> None:
    """Assert the probe is down and released everything."""
    assert probe.is_down
    assert probe.instance_id not in _registered_ids()
    assert 0 == len(probe._registry)


def test_atexit_unregisters_even_when_qt_has_deleted_a_service(
    probe: Probe, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A deleted Qt service does not stop the atexit cleanup."""
    probe._registry.register(object())
    close = probe._rpc.close

    def deleted() -> None:
        raise RuntimeError("RPC server C++ object already deleted")

    monkeypatch.setattr(probe._rpc, "close", deleted)

    try:
        probe._shutdown_at_exit()
        _assert_fully_down(probe)
    finally:
        close()
        probe._restore_message_handler()


# (4) recordings are stopped ----------------------------------------


def _start_recording(
    qapp: QtWidgets.QApplication, widget: object
) -> tuple[RecordingManager, RefRegistry, str]:
    refs = RefRegistry()
    manager = RecordingManager(refs)
    ref = refs.register(widget, "w")
    reply = manager.record_start(ref=ref, fps=30.0, max_seconds=30.0)

    return manager, refs, reply["recording_id"]


def _assert_recording_stopped(manager: RecordingManager, rec: _Recording) -> None:
    """Assert the recording and its timer stopped and were forgotten."""
    assert not _is_running(rec)
    assert rec.timer is not None and not rec.timer.isActive()
    assert {} == manager._recordings


def _assert_stopped(qapp: QtWidgets.QApplication, manager: RecordingManager, rid: str) -> None:
    rec = manager._recordings[rid]
    assert _is_running(rec)  # control: capturing before stop_all
    _pump(qapp, 0.15)
    frames_before = len(rec.frames)
    assert frames_before >= 2  # the timer really fires

    manager.stop_all()

    _assert_recording_stopped(manager, rec)
    _pump(qapp, 0.2)
    assert len(rec.frames) == frames_before  # no capture after stop_all

    with pytest.raises(ValueError, match="Unknown recording"):
        manager.record_stop(rid)


def test_stop_all_stops_widget_recording(qapp: QtWidgets.QApplication) -> None:
    """Shutdown stops a widget recording and its timer."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    label = QtWidgets.QLabel("recording me")
    label.resize(120, 40)
    label.show()
    _pump(qapp, 0.05)

    try:
        manager, _refs, rid = _start_recording(qapp, label)
        _assert_stopped(qapp, manager, rid)
    finally:
        label.close()
        label.deleteLater()


@needs_quick
def test_stop_all_stops_quick_widget_recording(qapp: QtWidgets.QApplication) -> None:
    """Shutdown stops a QQuickWidget recording."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    qw = native("QtQuickWidgets").QQuickWidget()
    qw.setSource(QtCore.QUrl.fromLocalFile(str(FIXTURES / "qml" / "basic.qml")))
    qw.show()
    _pump(qapp, 0.2)
    assert qw.rootObject() is not None, "basic.qml failed to load"

    try:
        manager, _refs, rid = _start_recording(qapp, qw)
        _assert_stopped(qapp, manager, rid)
    finally:
        qw.close()
        qw.deleteLater()


@needs_quick
def test_stop_all_stops_quick_item_recording(qapp: QtWidgets.QApplication) -> None:
    """Shutdown stops a recording of a QML item."""
    view = native("QtQuick").QQuickView()
    view.setSource(QtCore.QUrl.fromLocalFile(str(FIXTURES / "qml" / "basic.qml")))
    view.show()
    _pump(qapp, 0.2)
    root = view.rootObject()
    assert root is not None, "basic.qml failed to load"

    try:
        manager, _refs, rid = _start_recording(qapp, root.findChild(QtCore.QObject, "box"))
        _assert_stopped(qapp, manager, rid)
    finally:
        view.close()
        view.deleteLater()


def _record_on_probe(label: QtWidgets.QLabel, probe: Probe) -> _Recording:
    """Start a recording of ``label`` through the probe and return it."""
    ref = probe._registry.register(label, "w")
    reply = probe._recorder.record_start(ref=ref, fps=30.0, max_seconds=30.0)

    return probe._recorder._recordings[reply["recording_id"]]


def test_probe_shutdown_stops_recordings(qapp: QtWidgets.QApplication, probe: Probe) -> None:
    """``Probe.shutdown`` stops recordings it started."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    label = QtWidgets.QLabel("recording me")
    label.resize(120, 40)
    label.show()
    _pump(qapp, 0.05)

    try:
        rec = _record_on_probe(label, probe)
        assert _is_running(rec)
        probe.shutdown()
        assert not _is_running(rec)
        assert {} == probe._recorder._recordings
    finally:
        label.close()
        label.deleteLater()


# (5) QGuiApplication host (no QApplication) ---------------


def _assert_down_after_quit(out: dict[str, object]) -> None:
    """Assert the probe was down and unregistered after quitting."""
    assert out["down_after_quit"] is True
    assert out["registered_after"] is False
    assert out["listening_after"] is False


def _assert_running_before_quit(out: dict[str, object]) -> None:
    """Assert the probe was registered and listening before quitting."""
    assert "QGuiApplication" == out["application"]
    assert out["registered_before"] is True
    assert out["listening_before"] is True


def _shutdown_result(done: subprocess.CompletedProcess[str]) -> dict[str, object]:
    """Parse the script's result line."""
    marker = "SHUTDOWN_RESULT "
    lines = [ln for ln in done.stdout.splitlines() if ln.startswith(marker)]
    assert lines, f"no result (rc={done.returncode}):\n{done.stdout}\n{done.stderr}"

    return dict(json.loads(lines[-1][len(marker) :]))


def _run_qgui_shutdown_app(tmp_path: Path) -> subprocess.CompletedProcess[str]:
    """Run the QGuiApplication shutdown script."""
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env[registry._ENV_DIR] = str(tmp_path)
    env["PYTHONPATH"] = os.pathsep.join([str(SRC), env.get("PYTHONPATH", "")])

    return subprocess.run(
        [sys.executable, str(FIXTURES / "qgui_shutdown_app.py")],
        capture_output=True,
        text=True,
        timeout=90,
        env=env,
        check=False,
    )


@needs_quick
def test_shutdown_under_qguiapplication(tmp_path: Path) -> None:
    """Quit shuts the probe down in an app without widgets."""
    done = _run_qgui_shutdown_app(tmp_path)
    out = _shutdown_result(done)
    assert 0 == done.returncode, done.stderr
    _assert_running_before_quit(out)
    _assert_down_after_quit(out)
    assert out["messages_after"] == out["messages_at_shutdown"]


def _assert_fresh_probe(first_id: str, second: Probe | None) -> None:
    """Assert a new, running probe replaced the first."""
    assert second is not None
    assert second.instance_id != first_id
    assert not second.is_down


def test_install_after_shutdown_returns_a_fresh_listening_probe(
    qapp: QtWidgets.QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``install`` must not hand back a probe that was shut down (its server is closed).

    A leftover down probe made every later ``install()`` return a corpse listening on port 0.
    """
    monkeypatch.setenv(registry._ENV_DIR, str(tmp_path))
    first = install(port=0, name="shutdown-first")
    assert first is not None
    first_id = first.instance_id
    first.shutdown()
    assert first.is_down

    second = install(port=0, name="shutdown-second")

    try:
        _assert_fresh_probe(first_id, second)
        assert second.port() > 0
    finally:
        if second is not None:
            second.shutdown()


@needs_quick
@pytest.mark.requires_socket
def test_shutdown_closes_live_quick_highlights(qapp: QtWidgets.QApplication, probe: Probe) -> None:
    """Shutdown hides QML highlight overlays and stops their timers."""
    view = native("QtQuick").QQuickView()
    view.setSource(QtCore.QUrl.fromLocalFile(str(FIXTURES / "qml" / "soak_registry.qml")))
    view.show()
    qapp.processEvents()
    root = view.rootObject()
    assert root is not None, view.errors()
    ref = probe._registry.register(root)

    try:
        pinned = probe._highlighter.highlight(ref, duration_ms=0, capture=False)
        timed = probe._highlighter.highlight(ref, duration_ms=30_000, capture=False)
        overlays = [probe._highlighter._overlays[item["highlight_id"]] for item in (pinned, timed)]
        assert all(overlay.isVisible() for overlay in overlays)
        timers = overlays[1].findChildren(QtCore.QTimer)

        probe.shutdown()

        assert all(not overlay.isVisible() for overlay in overlays)
        assert len(timers) == 1 and not timers[0].isActive()
        assert not probe._highlighter._overlays
        assert not probe._highlighter.highlight_stop(timed["highlight_id"])["ok"]
    finally:
        for highlight_id in list(probe._highlighter._overlays):
            probe._highlighter.highlight_stop(highlight_id)

        view.close()
        view.deleteLater()
        qapp.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


@needs_quick
@pytest.mark.skipif(QT_BINDING != "PySide6", reason="requires PySide6 QML signal callbacks")
@pytest.mark.requires_socket
def test_shutdown_disconnects_qml_spies_before_probe_restart(
    qapp: QtWidgets.QApplication, probe: Probe
) -> None:
    """Old signal spies stop collecting once a new probe starts."""
    view = native("QtQuick").QQuickView()
    view.setSource(QtCore.QUrl.fromLocalFile(str(FIXTURES / "qml" / "soak_signal_spy.qml")))
    view.show()
    qapp.processEvents()
    root = view.rootObject()
    assert root is not None, view.errors()
    emitter = root.findChild(QtCore.QObject, "emitter")
    assert emitter is not None
    method = "dumpObjectTree"

    def emit_value(value: int) -> None:
        core = native("QtCore")
        assert core.QMetaObject.invokeMethod(
            emitter, "emitBurst", core.Q_ARG(int, value), core.Q_ARG(int, 1)
        )
        qapp.processEvents()

    control = probe._app_control
    stored = control.spy_start(probe._registry.register(emitter), method)
    assert stored["qml"] is True
    old_spy = control._spies[stored["spy_id"]]
    replacement = Probe(qapp, port=0, name="after-spy-shutdown")

    try:
        emit_value(1)
        assert [1] == [event["args"][0] for event in old_spy.events]
        probe.shutdown()
        assert replacement.start()
        current = replacement._app_control
        next_spy = current.spy_start(replacement._registry.register(emitter), method)
        emit_value(2)
        assert [1] == [event["args"][0] for event in old_spy.events]
        assert not control._spies
        stopped = current.spy_stop(next_spy["spy_id"])
        assert [2] == [event["args"][0] for event in stopped["events"]]
    finally:
        replacement.shutdown()
        replacement.deleteLater()

        if stored["spy_id"] in control._spies:
            control.spy_stop(stored["spy_id"])

        view.close()
        view.deleteLater()
        qapp.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


@needs_quick
@pytest.mark.requires_socket
def test_quick_refs_from_a_stopped_probe_cannot_edit_a_replacement(
    qapp: QtWidgets.QApplication, probe: Probe
) -> None:
    """A ref from a stopped probe cannot change items through a new one."""
    view = native("QtQuick").QQuickView()
    source = QtCore.QUrl.fromLocalFile(str(FIXTURES / "qml" / "soak_registry.qml"))

    def open_editor() -> QtCore.QObject:
        view.setSource(source)
        view.show()
        qapp.processEvents()
        root = view.rootObject()
        assert root is not None, view.errors()
        field = root.findChild(QtCore.QObject, "permanentSentinel")
        assert isinstance(field, QtCore.QObject)

        return field

    def call(port: int, token: str, method: str, params: JsonObject) -> JsonObject:
        request = {"jsonrpc": "2.0", "id": 1, "token": token, "method": method, "params": params}

        with socket.create_connection(("127.0.0.1", port), timeout=3) as client:
            client.sendall(json.dumps(request).encode() + b"\n")

            with client.makefile("rb") as stream:
                return as_json_object(json.loads(stream.readline()))

    def request(target: Probe, method: str, params: JsonObject) -> JsonObject:
        with ThreadPoolExecutor(max_workers=1) as pool:
            reply = pool.submit(call, target.port(), target._token, method, params)
            deadline = time.monotonic() + 5

            while not reply.done():
                assert time.monotonic() < deadline, "probe reply timed out"
                qapp.processEvents()
                time.sleep(0.001)

            return reply.result()

    def find_ref(target: Probe) -> str:
        data = as_json_object(
            request(target, "find_semantic", {"object_name": "permanentSentinel"})["result"]
        )
        matches = data["widgets"]
        assert isinstance(matches, list) and len(matches) == 1, data
        ref = as_json_object(matches[0])["ref"]
        assert isinstance(ref, str)

        return ref

    replacement = Probe(qapp, port=0, name="shutdown-test")

    try:
        original = open_editor()
        old_ref = find_ref(probe)
        probe.shutdown()
        view.setSource(QtCore.QUrl())
        qapp.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        fresh = open_editor()
        assert fresh is not original
        assert replacement.start()
        new_ref = find_ref(replacement)
        stale = request(
            replacement, "set_property", {"ref": old_ref, "property_name": "width", "value": 67}
        )
        assert "error" in stale, (old_ref, new_ref, stale, fresh.property("width"))
        assert "may have expired" in str(stale["error"])
        assert fresh.property("width") != 67

        accepted = request(
            replacement, "set_property", {"ref": new_ref, "property_name": "width", "value": 89}
        )
        assert as_json_object(accepted["result"])["ok"]
        assert 89 == fresh.property("width")
    finally:
        replacement.shutdown()
        replacement.deleteLater()
        view.close()
        view.deleteLater()
        qapp.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


@pytest.mark.requires_socket
def test_repeated_shutdown_releases_stopped_probes_and_their_refs(
    qapp: QtWidgets.QApplication, isolated_registry: Path
) -> None:
    """Stopped probes and their registered objects are garbage collected."""

    class Retained:
        pass

    stopped: list[weakref.ReferenceType[Probe]] = []
    objects: list[weakref.ReferenceType[Retained]] = []

    for _ in range(10):
        probe = Probe(qapp, port=0, name="retired-probe")
        assert probe.start()
        retained = Retained()
        probe._registry.hold(retained)
        stopped.append(weakref.ref(probe))
        objects.append(weakref.ref(retained))

        probe.shutdown()
        probe.setParent(None)
        probe.deleteLater()
        qapp.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        del probe, retained

    gc.collect()
    counts = (sum(ref() is not None for ref in stopped), sum(ref() is not None for ref in objects))
    assert (0, 0) == counts, f"Stopped probes and registry objects still alive: {counts}"


@needs_quick
@pytest.mark.skipif(
    QT_BINDING != "PySide6", reason="exercises the PySide6 embedded Quick render loop"
)
def test_probe_shutdown_during_first_recording_frame_leaves_no_timer(
    qapp: QtWidgets.QApplication, probe: Probe
) -> None:
    """Shutting down mid-first-frame fails the recording and leaves no timer."""
    view = native("QtQuick").QQuickView()
    view.setSource(QtCore.QUrl.fromLocalFile(str(FIXTURES / "qml" / "embedded_popup.qml")))
    dialog = QtWidgets.QDialog()
    widget = QtWidgets.QWidget.createWindowContainer(view, dialog)
    widget.setMinimumSize(300, 200)
    QtWidgets.QVBoxLayout(dialog).addWidget(widget)
    dialog.show()
    _pump(qapp, 0.3)
    assert view.isVisible() and view.parent() is not None
    assert view.rootObject() is not None, view.errors()
    recorder = probe._recorder
    ref = probe._registry.register(view)

    try:
        QtCore.QTimer.singleShot(0, probe.shutdown)

        with pytest.raises(ValueError, match="shut down during the first frame"):
            recorder.record_start(ref=ref, fps=30, max_seconds=30)

        assert probe.is_down
        assert not recorder._recordings
    finally:
        recorder.stop_all()
        dialog.close()
        dialog.deleteLater()
        qapp.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
