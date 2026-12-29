"""QML focus reports the visible host window, not the QQuickWidget's internal surface."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._qt import QT_BINDING, QtCore, QtWidgets, native
from qtpy_mcp.probe._quick import quick_module
from qtpy_mcp.probe._quick_input import QuickInput
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.reply_types import InputReply
from tests.qml_core_support import LoadedQuickWidget

os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

FIXTURES = Path(__file__).parent / "fixtures" / "qml"

pytestmark = [
    pytest.mark.skipif(quick_module() is None, reason=f"{QT_BINDING}.QtQuick is not installed"),
    pytest.mark.skipif(QT_BINDING == "PySide2", reason="PySide2 offscreen Quick aborts"),
]


def _pump(qapp: QtWidgets.QApplication, ms: int = 50) -> None:
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec() if hasattr(loop, "exec") else loop.exec_()
    qapp.processEvents()


@pytest.fixture
def host(
    qapp: QtWidgets.QApplication,
) -> Iterator[tuple[QtWidgets.QWidget, LoadedQuickWidget]]:
    """The window hosting the QML scene under test."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    window = QtWidgets.QWidget()
    window.setWindowTitle("Host Panel Title")
    layout = QtWidgets.QVBoxLayout(window)
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    qw = native("QtQuickWidgets").QQuickWidget()
    qw.setSource(QtCore.QUrl.fromLocalFile(str(FIXTURES / "focus_host.qml")))
    layout.addWidget(qw)
    window.show()
    _pump(qapp, 150)
    assert qw.rootObject() is not None, "focus_host.qml failed to load"

    yield window, qw
    window.close()
    window.deleteLater()
    _pump(qapp)


def _expect_host_window_reply(reply: InputReply, window: QtWidgets.QWidget) -> None:
    """Expect host window reply."""
    assert "Host Panel Title" == reply["active_window"]
    assert "Offscreen" == reply["render_surface"]
    assert {"title": "Host Panel Title", "handle": int(window.winId())} == reply["host_window"]


def test_focus_reports_host_window_not_offscreen(
    host: tuple[QtWidgets.QWidget, LoadedQuickWidget],
) -> None:
    """Focus reports host window not offscreen."""
    window, qw = host
    registry = RefRegistry()
    root = qw.rootObject()
    assert root is not None
    edit = _quick.as_qobject(root).findChild(QtCore.QObject, "focusEdit")
    assert edit is not None
    ref = registry.register(edit, "q")
    reply = QuickInput(registry).focus("set", ref, 1)
    _expect_host_window_reply(reply, window)
    focus = reply["focus"]
    assert focus is not None and focus["object_name"] == "focusEdit"
    assert reply["focus_confirmed"] is True
