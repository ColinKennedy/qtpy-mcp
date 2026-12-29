"""Real OS-mouse scenarios against disposable windows (QTMCP-001, mouse path).

Run as ``python os_mouse_real.py {widget,quickview,quickwidget}`` on a real desktop (the
``windows`` Qt platform, not offscreen). It opens its OWN top-level windows only: a target, and a
``sink`` window that covers the target. Real clicks go through ``MouseInput(input_mode="os")``.
Prints one JSON line: for each scenario the outcome and the click counts each window really
received (real state, not the tool's ``ok``).
"""

from __future__ import annotations

import json
import logging
import sys
import time
from pathlib import Path

from qtpy_mcp.probe._qt import QtCore, QtGui, QtWidgets, native
from qtpy_mcp.probe.mouse import MouseInput
from qtpy_mcp.probe.ref_registry import RefRegistry

log = logging.getLogger("os_mouse_real")
QML = Path(__file__).resolve().parent / "qml" / "os_mouse.qml"
TARGET_POS = (120, 120)


class Counter(QtWidgets.QPushButton):
    """The widget target: counts real clicks."""

    def __init__(self) -> None:
        """Store the collaborators and initial state."""
        super().__init__("target")
        self.count = 0
        self.clicked.connect(self._hit)

    def _hit(self) -> None:
        self.count += 1


class Sink(QtWidgets.QWidget):
    """A window on top of the target that counts any press that lands on it."""

    def __init__(self, always_on_top: bool) -> None:
        """Store the collaborators and initial state."""
        super().__init__()
        self.setWindowTitle("SINK")
        self.presses = 0

        if always_on_top:
            self.setWindowFlag(QtCore.Qt.WindowType.WindowStaysOnTopHint, True)

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        """Count the press."""
        self.presses += 1
        super().mousePressEvent(event)


class Target:
    """A target window of one kind plus how to read its real click count."""

    def __init__(self, kind: str) -> None:
        """Store the collaborators and initial state."""
        self.kind = kind
        self.holder: QtWidgets.QWidget | QtCore.QObject

        if kind == "widget":
            # NOTE: test fixture widget; a tooltip would change what the tools under test see.
            self.holder = QtWidgets.QWidget()
            lay = QtWidgets.QVBoxLayout(self.holder)
            self.button = Counter()
            lay.addWidget(self.button)
            self.window: QtWidgets.QWidget | QtGui.QWindow = self.holder
            self.item: QtCore.QObject = self.button
            self.root: QtCore.QObject | None = None
        elif kind == "quickview":
            view = native("QtQuick").QQuickView()
            view.setSource(QtCore.QUrl.fromLocalFile(str(QML)))
            self.holder = view
            self.window = view
            self.root = view.rootObject()
            self.item = self.root.findChild(QtCore.QObject, "target")
        else:
            # NOTE: test fixture widget; a tooltip would change what the tools under test see.
            host = QtWidgets.QWidget()
            lay = QtWidgets.QVBoxLayout(host)
            # NOTE: test fixture widget; a tooltip would change what the tools under test see.
            qw = native("QtQuickWidgets").QQuickWidget()
            qw.setSource(QtCore.QUrl.fromLocalFile(str(QML)))
            qw.setMinimumSize(300, 200)
            lay.addWidget(qw)
            self.holder = host
            self.window = host
            self.root = qw.rootObject()
            self.item = self.root.findChild(QtCore.QObject, "target")

        self.window.setTitle("TARGET") if isinstance(
            self.window, QtGui.QWindow
        ) else self.window.setWindowTitle("TARGET")

    def show(self) -> None:
        """Show the window at the target position."""
        if isinstance(self.window, QtGui.QWindow):
            self.window.setPosition(*TARGET_POS)
            self.window.resize(300, 200)
        else:
            self.window.move(*TARGET_POS)
            self.window.resize(300, 200)

        self.window.show()
        _pump(400)

    def clicks(self) -> int:
        """Return how many clicks the target has received."""
        if self.root is not None:
            return int(self.root.property("clicks"))

        return self.button.count

    def close(self) -> None:
        """Close the window."""
        self.window.close()


def _pump(ms: int) -> None:
    end = time.monotonic() + ms / 1000.0
    app = QtWidgets.QApplication.instance()

    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.005)


def _click(mouse: MouseInput, ref: str) -> dict[str, object]:
    try:
        reply = mouse.mouse(ref, "click", input_mode="os")
    except (ValueError, RuntimeError) as exc:
        log.info("click refused: '%s'", exc)

        return {"raised": True, "error": str(exc)}

    return {"raised": False, "ok": reply.get("ok")}


def _scenario(kind: str, name: str, cover: str, minimized: bool = False) -> dict[str, object]:
    """cover: 'none', 'plain' (raise_ can beat it) or 'topmost' (WindowStaysOnTop)."""
    target = Target(kind)
    reg = RefRegistry()
    ref = reg.register(target.item)
    mouse = MouseInput(reg)
    target.show()
    sink: Sink | None = None

    if cover != "none":
        # NOTE: test fixture widget; a tooltip would change what the tools under test see.
        sink = Sink(cover == "topmost")
        sink.move(TARGET_POS[0] - 40, TARGET_POS[1] - 40)
        sink.resize(500, 400)
        sink.show()
        sink.raise_()
        _pump(400)

    if minimized:
        target.window.showMinimized()
        _pump(400)

    outcome = _click(mouse, ref)
    _pump(300)
    outcome.update(
        scenario=name,
        target_clicks=target.clicks(),
        sink_presses=sink.presses if sink is not None else 0,
    )

    # Only None means missing; this type's truthiness is not guaranteed.
    if sink is not None:  # colint: ignore[API-006]
        sink.close()

    target.close()
    _pump(100)

    return outcome


def main(kind: str) -> None:
    """Check OS mouse input against a target and a covering window."""
    app = QtWidgets.QApplication(sys.argv)

    if str(QtGui.QGuiApplication.platformName()).lower() in ("offscreen", "minimal"):
        print(json.dumps({"skipped": "offscreen platform"}))

        return

    results = [
        _scenario(kind, "uncovered", "none"),
        _scenario(kind, "covered_plain", "plain"),
        _scenario(kind, "covered_topmost", "topmost"),
        _scenario(kind, "minimized", "none", minimized=True),
    ]
    print(json.dumps({"kind": kind, "results": results}))
    app.quit()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)
    main(sys.argv[1])
