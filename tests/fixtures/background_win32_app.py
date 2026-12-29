"""Real-window (Windows platform plugin) checks that a tool leaves the window state alone.

Run as ``python background_win32_app.py <scenario>``; prints one JSON object. Used by
``tests/test_background_win32.py``, which runs it in a fresh process.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING

from qtpy_mcp.untyped import ProbeResult

os.environ["QT_QPA_PLATFORM"] = "windows"
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

from qtpy_mcp.client import InProcessQtClient
from qtpy_mcp.probe._qt import QtCore, QtWidgets, native

if TYPE_CHECKING:
    from PySide6.QtQuick import QQuickView

QML = Path(__file__).resolve().parent / "qml" / "background_item.qml"
USER32 = ctypes.windll.user32  # type: ignore[attr-defined, unused-ignore]
USER32.GetForegroundWindow.restype = ctypes.c_void_p
USER32.IsIconic.argtypes = [ctypes.c_void_p]
USER32.SetForegroundWindow.argtypes = [ctypes.c_void_p]


def pump(app: QtWidgets.QApplication, seconds: float) -> None:
    """Process Qt events for a while."""
    end = time.monotonic() + seconds

    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)


def _widget_target() -> tuple[QtCore.QObject, str]:
    """Show a widget window holding the field."""
    win = QtWidgets.QMainWindow()
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    central = QtWidgets.QWidget()
    layout = QtWidgets.QVBoxLayout(central)
    edit = QtWidgets.QLineEdit()
    edit.setObjectName("field")
    layout.addWidget(edit)
    win.setCentralWidget(central)
    win.resize(320, 260)
    win.show()

    return win, "field"


def _show_quick_view() -> QQuickView:
    """Show a Qt Quick view of the field scene."""
    QtQuick = native("QtQuick")

    view = QtQuick.QQuickView()
    view.setSource(QtCore.QUrl.fromLocalFile(str(QML)))
    view.resize(320, 260)
    view.show()

    return view


def _quick_target() -> tuple[QtCore.QObject, str]:
    """Show a Qt Quick view holding the field."""
    view = _show_quick_view()

    return view, "field"


def make_target(kind: str) -> tuple[QtCore.QObject, str]:
    """Return the top-level target and the objectName of its text field."""
    if kind == "widget":
        return _widget_target()

    return _quick_target()


def _hwnd_of(target: QtCore.QObject) -> int:
    """Return the native window handle of ``target``."""
    return int(target.winId())  # type: ignore[attr-defined]


def _resize_target(qt: InProcessQtClient, target: QtCore.QObject) -> ProbeResult:
    """Resize the target window through the probe."""
    tree = qt.call("snapshot")["tree"]
    match = re.search(rf"{type(target).__name__}[^\n]*?\[ref=(\w+)\]", tree)
    assert match, tree

    return qt.call("window_control", action="resize", ref=match.group(1), width=350, height=280)


def main(scenario: str, kind: str) -> dict[str, object]:
    """Drive the target while it is minimized or behind another window."""
    app = QtWidgets.QApplication([])
    qt = InProcessQtClient.create()
    target, field = make_target(kind)
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    occluder = QtWidgets.QWidget()
    occluder.setGeometry(900, 100, 300, 200)
    occluder.show()
    pump(app, 0.5)
    hwnd = _hwnd_of(target)
    out: dict[str, object] = {}

    if scenario == "minimized_resize":
        target.showMinimized()  # type: ignore[attr-defined]
        pump(app, 0.5)
        reply = _resize_target(qt, target)
        out["state"] = reply["state"]
        out["size"] = [reply["width"], reply["height"]]
        pump(app, 0.3)
        out["iconic"] = bool(USER32.IsIconic(hwnd))

        return out

    # foreground scenario: the occluder owns the foreground, then keys go to the target
    USER32.keybd_event(0x12, 0, 0, 0)
    USER32.SetForegroundWindow(_hwnd_of(occluder))
    USER32.keybd_event(0x12, 0, 2, 0)
    pump(app, 0.5)
    out["occluder_foreground"] = USER32.GetForegroundWindow() == _hwnd_of(occluder)
    ref = qt.find_widget(object_name=field)["widgets"][0]["ref"]
    qt.call("keys", ref=ref, keys="Ctrl+A")
    pump(app, 0.3)
    out["target_foreground"] = USER32.GetForegroundWindow() == hwnd

    return out


if __name__ == "__main__":
    print(json.dumps(main(sys.argv[1], sys.argv[2])))
    sys.stdout.flush()
    os._exit(0)
