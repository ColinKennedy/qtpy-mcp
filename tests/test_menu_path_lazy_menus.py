"""Menus that fill themselves from ``aboutToShow`` (Maya builds every menu this way)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from qtpy_mcp.probe._qt import QtGui, QtWidgets
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.widget_actions import WidgetActions


@pytest.fixture
def lazy_window(qapp: QtWidgets.QApplication) -> Iterator[QtWidgets.QMainWindow]:
    """Show a window whose menus are filled only when opened."""
    window = QtWidgets.QMainWindow()
    window.setObjectName("LazyWindow")
    window.triggered_names = []  # type: ignore[attr-defined]
    edit = window.menuBar().addMenu("Edit")

    def fill() -> None:
        edit.clear()
        # Parented, so C++ owns the action and PySide2 does not delete it with the wrapper.
        select_all = QtGui.QAction("Select All", edit)
        edit.addAction(select_all)
        select_all.triggered.connect(
            lambda: window.triggered_names.append("select all")  # type: ignore[attr-defined]
        )

    edit.aboutToShow.connect(fill)
    window.show()
    qapp.processEvents()
    assert edit.actions() == []

    yield window
    window.close()


def test_menu_path_triggers_an_item_of_a_menu_that_was_never_opened(
    registry: RefRegistry, lazy_window: QtWidgets.QMainWindow
) -> None:
    """``menu_path`` fills a lazy menu before triggering its item."""
    WidgetActions(registry).menu_path("Edit > Select All")

    assert lazy_window.triggered_names == ["select all"]  # type: ignore[attr-defined]


def test_menu_path_lists_a_menu_that_was_never_opened(
    registry: RefRegistry, lazy_window: QtWidgets.QMainWindow
) -> None:
    """Listing a lazy menu fills it first."""
    listing = WidgetActions(registry).menu_path("Edit", action="list")

    assert [item["text"] for item in listing["items"]] == ["Select All"]
