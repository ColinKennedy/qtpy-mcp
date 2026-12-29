"""Regression for QTMCP-006: shutdown must skip a top-level widget that is already deleted.

Closing one top-level widget can delete another whose wrapper is still in a captured
``topLevelWidgets()`` list; closing it must not raise ``RuntimeError``.
"""

from __future__ import annotations

import logging

import pytest

from qtpy_mcp.probe._qt import QtCore, QtWidgets
from qtpy_mcp.probe.app_control import _close_window

pytestmark = pytest.mark.qt


def test_close_window_skips_a_widget_that_is_already_deleted(
    qapp: QtWidgets.QApplication, caplog: pytest.LogCaptureFixture
) -> None:
    """Close window skips a widget that is already deleted."""
    menu = QtWidgets.QMenu()
    menu.deleteLater()
    qapp.sendPostedEvents(None, int(QtCore.QEvent.Type.DeferredDelete))

    with caplog.at_level(logging.DEBUG, logger="qtpy_mcp.probe.app_control"):
        _close_window(menu)

    assert any("already deleted" in rec.getMessage() for rec in caplog.records)


def test_close_window_closes_a_live_widget(qapp: QtWidgets.QApplication) -> None:
    """Close window closes a live widget."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    widget = QtWidgets.QWidget()
    widget.show()
    _close_window(widget)
    assert not widget.isVisible()
