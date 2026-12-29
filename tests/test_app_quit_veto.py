"""Regression for QTMCP-011: one vetoed close must end the shutdown request.

A window that refuses to close (an unsaved-changes prompt) used to get further close
attempts from the widget loop, the QWindow loop and ``QApplication.quit()``, so a host
showed repeated save prompts for a single ``qt_close``.
"""

from __future__ import annotations

import pytest

from qtpy_mcp.probe._qt import QtCore, QtGui, QtWidgets
from qtpy_mcp.probe.app_control import AppControl, _close_window
from qtpy_mcp.probe.ref_registry import RefRegistry

pytestmark = pytest.mark.qt


class _Widget(QtWidgets.QWidget):
    def __init__(self, accept: bool) -> None:
        super().__init__()
        self.accept_close = accept
        self.close_events = 0

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        self.close_events += 1
        event.setAccepted(self.accept_close)


class _Window(QtGui.QWindow):
    def __init__(self, accept: bool) -> None:
        super().__init__()
        self.accept_close = accept
        self.close_events = 0

    def event(self, event: QtCore.QEvent) -> bool:
        if event.type() == QtCore.QEvent.Type.Close:
            self.close_events += 1

            if not self.accept_close:
                event.ignore()

                return True

        return super().event(event)


def _run_quit(qapp: QtWidgets.QApplication, monkeypatch: pytest.MonkeyPatch) -> None:
    assert qapp is not None
    # A real quit() would leave the shared QApplication in a quitting state for later tests.
    monkeypatch.setattr(QtWidgets.QApplication, "quit", staticmethod(lambda: None))
    AppControl(RefRegistry()).app_quit()
    QtCore.QCoreApplication.processEvents()
    QtCore.QCoreApplication.processEvents()


def test_vetoing_widget_gets_one_close_event_and_stays_open(
    qapp: QtWidgets.QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Vetoing widget gets one close event and stays open."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    widget = _Widget(accept=False)
    widget.show()
    _run_quit(qapp, monkeypatch)
    assert 1 == widget.close_events
    assert widget.isVisible()
    widget.accept_close = True
    widget.close()


def test_vetoing_qwindow_gets_one_close_event_and_stays_open(
    qapp: QtWidgets.QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Vetoing QWindow gets one close event and stays open."""
    window = _Window(accept=False)
    window.show()
    _run_quit(qapp, monkeypatch)
    assert 1 == window.close_events
    assert window.isVisible()
    window.accept_close = True
    window.close()


def test_accepting_widget_is_closed_once(
    qapp: QtWidgets.QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Accepting widget is closed once."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    widget = _Widget(accept=True)
    widget.show()
    _run_quit(qapp, monkeypatch)
    assert 1 == widget.close_events
    assert not widget.isVisible()


def test_accepting_qwindow_is_closed_once(
    qapp: QtWidgets.QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Accepting QWindow is closed once."""
    window = _Window(accept=True)
    window.show()
    _run_quit(qapp, monkeypatch)
    assert 1 == window.close_events
    assert not window.isVisible()


def test_close_window_reports_a_veto(qapp: QtWidgets.QApplication) -> None:
    """Close window reports a veto."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    widget = _Widget(accept=False)
    widget.show()
    assert _close_window(widget) is False
    widget.accept_close = True
    assert _close_window(widget) is True
