"""``quick_widget_for`` must not list every widget of the application.

``item_screen_rect`` asks for the hosting ``QQuickWidget`` once per item, so a lookup that wraps
all widgets (``QApplication.allWidgets()``) made ``qt_neighbors`` and ``qt_find_widget relation=``
take seconds in a host with thousands of widgets: 12 s on Maya 2027, where every call spent 0.1 s
there. The lookup now walks only the top-level widgets' ``QQuickWidget`` children.
"""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest

from qtpy_mcp.probe import _qt, _quick
from qtpy_mcp.probe._qt import QtWidgets
from qtpy_mcp.probe._quick_protocols import QuickWidgetLike
from tests.qml_core_support import (
    FIXTURES,
    LoadedQuickWidget,
    LoadedView,
    has_quick,
    load_quick_widget,
    pump,
)

REQUIRED = os.environ.get("QTPY_MCP_REQUIRE_QUICK") == "1"

pytestmark = [
    pytest.mark.qt,
    pytest.mark.skipif(
        not has_quick() and not REQUIRED, reason="binding has no QtQuick/QtQml/QtQuickWidgets"
    ),
]


@pytest.fixture
def host(qapp: QtWidgets.QApplication) -> Iterator[LoadedQuickWidget]:
    """The window hosting the QML scene under test."""
    widget = load_quick_widget("hosted_widget.qml")

    yield widget
    widget.close()
    widget.deleteLater()
    pump(20)


@pytest.fixture
def no_all_widgets(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail the test if every application widget is listed."""

    def refuse(_app: object) -> list[object]:
        """Fail if the expensive or leaking call is made."""
        raise AssertionError("quick_widget_for listed every widget of the application")

    monkeypatch.setattr(_qt, "all_widgets", refuse)
    monkeypatch.setattr(_quick, "all_widgets", refuse, raising=False)


def test_host_of_an_item_is_found_without_listing_every_widget(
    host: LoadedQuickWidget, no_all_widgets: None
) -> None:
    """Host of an item is found without listing every widget."""
    item = _quick.content_item(host)

    assert _quick.quick_widget_for(item) is host


def test_screen_rect_of_an_item_does_not_list_every_widget(
    host: LoadedQuickWidget, no_all_widgets: None
) -> None:
    """Screen rect of an item does not list every widget."""
    item = _quick.content_item(host)

    x, y, width, height = _quick.item_screen_rect(item)

    origin = host.mapToGlobal(host.rect().topLeft())
    assert (x, y) == (origin.x(), origin.y())
    assert width > 0 and height > 0


def test_a_found_host_is_remembered_between_items(
    host: LoadedQuickWidget, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A found host is remembered between items."""
    searches: list[int] = []
    real = _quick.quick_widgets

    def counting() -> list[QuickWidgetLike]:
        """Count the call, then run the real function."""
        searches.append(1)

        return real()

    monkeypatch.setattr(_quick, "quick_widgets", counting)
    items = list(_quick.iter_items(_quick.content_item(host)))

    for item in items:
        assert _quick.quick_widget_for(item) is host

    assert len(items) > 3
    assert len(searches) == 1


def _build_hosted_quick_view() -> LoadedView:
    """Build hosted quick view."""
    from qtpy_mcp.probe._qt import QtCore, native

    quick = native("QtQuick")
    view: LoadedView = quick.QQuickView()
    view.setSource(QtCore.QUrl.fromLocalFile(str(FIXTURES / "hosted_widget.qml")))

    return view


def test_a_standalone_window_needs_no_search_for_a_host(
    qapp: QtWidgets.QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A standalone window needs no search for a host."""
    view = _build_hosted_quick_view()
    view.show()
    pump(100)

    def refuse() -> list[QuickWidgetLike]:
        """Fail if the expensive or leaking call is made."""
        raise AssertionError("searched the widgets for the host of a standalone window")

    monkeypatch.setattr(_quick, "quick_widgets", refuse)

    try:
        assert _quick.quick_widget_for(view.rootObject()) is None
    finally:
        view.close()
        view.deleteLater()
        pump(20)
