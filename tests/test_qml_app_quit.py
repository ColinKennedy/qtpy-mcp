"""``qt_close`` must count Qt Quick windows, not only widgets, in the reply."""

import pytest

from qtpy_mcp.probe._qt import QT_BINDING, QtCore, QtWidgets
from qtpy_mcp.probe.app_control import AppControl
from qtpy_mcp.probe.ref_registry import RefRegistry
from tests.qml_core_support import has_quick, load_view

pytestmark = [
    pytest.mark.qt,
    pytest.mark.skipif(not has_quick() or QT_BINDING == "PySide2", reason="requires Qt Quick"),
]


def test_app_quit_counts_a_visible_quick_window(
    qapp: QtWidgets.QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """App quit counts a visible quick window."""
    # A real quit() would leave the shared QApplication quitting for later tests.
    monkeypatch.setattr(QtWidgets.QApplication, "quit", staticmethod(lambda: None))
    view = load_view("basic.qml")
    assert view.isVisible()
    reply = AppControl(RefRegistry()).app_quit()
    assert reply["quitting"] is True
    assert reply["windows"] >= 1
    QtCore.QCoreApplication.processEvents()
    assert not view.isVisible()
