"""A QQuickWidget under several nested top-level windows is found once (Houdini nests them)."""

from __future__ import annotations

import os

import pytest

from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._qt import QtCore, QtWidgets, scoped
from tests.qml_core_support import has_quick, load_quick_widget, pump

REQUIRED = os.environ.get("QTPY_MCP_REQUIRE_QUICK") == "1"

pytestmark = [
    pytest.mark.qt,
    pytest.mark.skipif(
        not has_quick() and not REQUIRED, reason="binding has no QtQuick/QtQml/QtQuickWidgets"
    ),
]


def test_quick_widget_in_nested_top_levels_is_listed_once(qapp: QtWidgets.QApplication) -> None:
    """Quick widget in nested top levels is listed once."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    outer = QtWidgets.QWidget()
    # A window that is also a child of ``outer``: both are top-level widgets, and ``quick`` is
    # a descendant of each.
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    inner = QtWidgets.QWidget(outer, scoped(QtCore.Qt).WindowType.Window)
    quick = load_quick_widget()
    quick.setParent(inner)
    outer.show()
    inner.show()
    quick.show()
    pump(30)

    try:
        found = _quick.quick_widgets()

        assert 1 == found.count(quick)
    finally:
        outer.close()
        outer.deleteLater()
        pump(20)
