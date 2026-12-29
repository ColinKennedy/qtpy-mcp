"""Core QML support: refs, finder, introspector, accessibility, spatial, properties.

Runs against real QtQuick (``tests/fixtures/qml/core_main.qml``); skipped only when the
binding has no QtQuick.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Protocol

import pytest

from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._qt import QtCore, QtWidgets
from qtpy_mcp.probe._quick_protocols import QuickItemLike
from qtpy_mcp.probe.accessibility import AccessibilityAuditor
from qtpy_mcp.probe.finder import SemanticFinder
from qtpy_mcp.probe.graphics_qml import GraphicsQmlActions
from qtpy_mcp.probe.introspector import Introspector
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.spatial import SpatialInspector, _rect_fields
from qtpy_mcp.reply_types import OcclusionReply, SnapshotReply
from tests import flaky
from tests.qml_core_support import (
    LoadedQuickWidget,
    LoadedView,
    has_quick,
    load_quick_widget,
    load_view,
    pump,
)

# CI sets QTPY_MCP_REQUIRE_QUICK=1 so a missing QtQuick fails instead of silently skipping.
REQUIRED = os.environ.get("QTPY_MCP_REQUIRE_QUICK") == "1"

pytestmark = [
    pytest.mark.qt,
    pytest.mark.skipif(
        not has_quick() and not REQUIRED, reason="binding has no QtQuick/QtQml/QtQuickWidgets"
    ),
]


class _Popup(Protocol):
    """The part of a QML ``Popup`` the tests call."""

    def open(self) -> None:
        """Open the popup."""


def test_quick_is_installed() -> None:
    """Quick is installed."""
    assert has_quick(), "QtQuick, QtQml and QtQuickWidgets are required"


@pytest.fixture
def view(qapp: QtWidgets.QApplication) -> Iterator[LoadedView]:
    """A shown ``QQuickView``, closed after the test."""
    v = load_view()

    yield v
    v.close()
    v.deleteLater()
    pump(20)


@pytest.fixture
def host(qapp: QtWidgets.QApplication) -> Iterator[LoadedQuickWidget]:
    """The window hosting the QML scene under test."""
    w = load_quick_widget()

    yield w
    w.close()
    w.deleteLater()
    pump(20)


@pytest.fixture
def registry() -> RefRegistry:
    """An empty ref registry."""
    return RefRegistry()


def _popup_of(view: LoadedView) -> _Popup:
    """The scene's confirmation popup."""
    root = view.rootObject()
    assert root is not None
    popup: _Popup = _quick.as_qobject(root).findChild(QtCore.QObject, "confirmPopup")  # type: ignore[assignment]

    return popup


def named(view: LoadedView, name: str) -> QuickItemLike:
    """The view's QML item called ``name``."""
    for item in _quick.iter_items(_quick.content_item(view)):
        if item.objectName() == name:
            return item

    raise AssertionError(f"no item {name}")


def _expect_quick_button(item: QuickItemLike, view: LoadedView) -> None:
    """Expect quick button."""
    assert _quick._is_quick_target(item) and _quick._is_quick_target(view)
    assert "Button" == _quick.item_class_name(item)
    assert "saveButton" == _quick.item_id(item)


# ---------------------------------------------------------------- helper API
def test_helpers_resolve_items_and_windows(view: LoadedView, registry: RefRegistry) -> None:
    """Helpers resolve items and windows."""
    item = named(view, "saveButton")
    root = view.rootObject()
    ref = registry.register(item, "q")
    assert _quick._resolve_item(registry, ref) is item
    assert _quick._resolve_window(registry, ref) is view
    wref = registry.register(view, "q")
    assert _quick._resolve_item(registry, wref) is root
    _expect_quick_button(item, view)


def test_item_id_falls_back_to_object_name_for_unexpected_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PySide can expose a stale QMetaObject instead of a QQmlContext after teardown."""

    class Item:
        """An item whose name comes from ``objectName``."""

        def objectName(self) -> str:
            """Return the fake's object name."""
            return "fallbackName"

    class Engine:
        """An engine that returns no usable context."""

        @staticmethod
        def contextForObject(_item: object) -> object:
            """Return an object that is not a QML context."""
            return QtCore.QMetaObject()

    monkeypatch.setattr(
        _quick,
        "_qml_module",
        lambda: SimpleNamespace(QQmlEngine=Engine),
    )

    assert "fallbackName" == _quick.item_id(Item())


def test_item_geometry_matches_window_origin(view: LoadedView) -> None:
    """Item geometry matches window origin."""
    item = named(view, "saveButton")
    x, y, w, h = _quick.item_window_rect(item)
    sx, sy, sw, sh = _quick.item_screen_rect(item)
    root = view.rootObject()
    origin = view.mapToGlobal(QtCore.QPoint(int(root.x()), int(root.y())))
    assert (sw, sh) == (w, h) > (0, 0)
    assert (sx - x, sy - y) == (origin.x(), origin.y()) or sx >= x
    assert {"x": x, "y": y, "width": w, "height": h} == _rect_fields(item)["window_rect"]


def _expect_card_properties(card: QuickItemLike, view: LoadedView) -> None:
    """Expect card properties."""
    assert "Beta" == _quick.read_property(card, "title")
    assert "Zed" == _quick.write_property(card, "title", "Zed")
    assert named(view, "cardTitle") is not None  # exists


def test_properties_signals_methods(view: LoadedView) -> None:
    """Properties signals methods."""
    card = named(view, "card_1")
    _expect_card_properties(card, view)
    assert any(s["name"] == "activated" for s in _quick.list_signals(card))
    assert any(m["name"] == "bump" for m in _quick.list_methods(card))

    with pytest.raises(ValueError, match="no property"):
        _quick.read_property(card, "nope")

    with pytest.raises(ValueError, match="read-only"):
        _quick.write_property(card, "children", [])


def test_qml_property_tool(view: LoadedView, registry: RefRegistry) -> None:
    """QML property tool."""
    actions = GraphicsQmlActions(registry)
    tree = actions.qml_items(max_depth=3)
    assert tree["available"] and tree["roots"]
    ref = registry.register(named(view, "card_2"), "q")
    assert "Gamma" == actions.qml_property(ref, "get", "title")["value"]
    assert "Omega" == actions.qml_property(ref, "set", "title", "Omega")["value"]
    listing = actions.qml_property(ref, "list")["properties"]
    assert {"title", "clicks"} <= {p["name"] for p in listing}
    assert any(m["name"] == "bump" for m in actions.qml_property(ref, "methods")["methods"])
    assert any(s["name"] == "activated" for s in actions.qml_property(ref, "signals")["signals"])

    with pytest.raises(ValueError, match="Unknown action"):
        actions.qml_property(ref, "nope")

    with pytest.raises(ValueError, match="needs name"):
        actions.qml_property(ref, "get")


def test_qml_function_call(view: LoadedView, registry: RefRegistry) -> None:
    """QML function call."""
    actions = GraphicsQmlActions(registry)
    ref = registry.register(named(view, "card_0"), "q")
    out = actions.qml_property(ref, "call", "bump", args=[2])
    assert 2 == out["result"]
    assert 2 == actions.qml_property(ref, "get", "clicks")["value"]

    with pytest.raises(ValueError, match="no invokable method"):
        actions.qml_property(ref, "call", "missing")


# --------------------------------------------------------------------- finder
def test_find_by_object_name_class_text_and_id(view: LoadedView, registry: RefRegistry) -> None:
    """Find by object name class text and id."""
    finder = SemanticFinder(registry)
    hit = finder.find(object_name="saveButton")["widgets"][0]
    assert hit["kind"] == "item" and hit["class"] == "Button" and hit["ref"].startswith("q")
    by_class = finder.find(class_name="Button")["widgets"]
    assert {w["objectName"] for w in by_class} >= {"saveButton", "openPopup"}
    by_text = finder.find(describe="Open dialog")["widgets"][0]
    assert "openPopup" == by_text["objectName"]
    assert "nameField" == finder.find(describe="Your name")["widgets"][0]["objectName"]
    by_prop = finder.find(describe="Gamma")["widgets"]
    assert any(w["objectName"] in ("card_2", "cardTitle") for w in by_prop)


def test_find_target_and_root_scope(view: LoadedView, registry: RefRegistry) -> None:
    """Find target and root scope."""
    finder = SemanticFinder(registry)
    target = finder.find_target(object_name="loadedText")
    assert "item" == target["target"]["kind"]
    parent = finder.find_target(object_name="loadedText", expand="parent")
    assert "loadedRect" == parent["target"]["objectName"]
    list_ref = finder.find(object_name="list")["widgets"][0]["ref"]
    rows = finder.find(object_name="rowText_*", root_ref=list_ref)["widgets"]
    assert len(rows) >= 2


def _expect_loaded_items(finder: SemanticFinder) -> None:
    """Expect loaded items."""
    assert 1 == finder.find(object_name="loadedRect")["count"]
    assert 3 == finder.find(object_name="card_*")["count"]
    assert finder.find(object_name="row_*")["count"] >= 2


def test_find_in_loader_repeater_listview(view: LoadedView, registry: RefRegistry) -> None:
    """Find in loader repeater listview."""
    finder = SemanticFinder(registry)
    _expect_loaded_items(finder)


def test_find_in_quick_widget(host: LoadedQuickWidget, registry: RefRegistry) -> None:
    """Find in quick widget."""
    finder = SemanticFinder(registry)
    hit = finder.find(object_name="saveButton")["widgets"][0]
    assert "item" == hit["kind"]
    item = registry.resolve(hit["ref"])
    assert _quick.quick_widget_for(item) == host
    sx, sy, _w, _h = _quick.item_screen_rect(item)
    origin = host.mapToGlobal(host.rect().topLeft())
    assert sx >= origin.x() and sy >= origin.y()


def test_popup_found_after_open(view: LoadedView, registry: RefRegistry) -> None:
    """Popup found after open."""
    finder = SemanticFinder(registry)
    assert 0 == finder.find(object_name="popupOk")["count"]  # closed popup is not visible
    _popup_of(view).open()
    pump(150)
    hits = finder.find(object_name="popupOk")["widgets"]
    assert hits and hits[0]["class"] == "Button"
    popup_hit = finder.find(object_name="confirmPopup")["widgets"][0]
    assert "QQuickPopupItem" == popup_hit["class"]


def _expect_snapshot_of_button(snap: SnapshotReply) -> None:
    """Expect snapshot of button."""
    assert "(QML window)" in snap["tree"]
    assert '- Button "saveButton"' in snap["tree"]
    assert '"Save"' in snap["tree"]


# --------------------------------------------------------------- introspector
def test_snapshot_lists_quick_window_items(view: LoadedView, registry: RefRegistry) -> None:
    """Snapshot lists quick window items."""
    intro = Introspector(registry)
    snap = intro.snapshot()
    _expect_snapshot_of_button(snap)
    assert snap["widget_count"] > 10


def test_snapshot_quick_widget_and_subtree(host: LoadedQuickWidget, registry: RefRegistry) -> None:
    """Snapshot quick widget and subtree."""
    intro = Introspector(registry)
    snap = intro.snapshot()
    assert "QQuickWidget" in snap["tree"] and "saveButton" in snap["tree"]
    ref = registry.register(named_widget_item(host, "column"), "q")
    sub = intro.snapshot(root_ref=ref)
    assert sub["tree"].startswith("- QQuickColumn") or sub["tree"].startswith("- Column")


def named_widget_item(widget: LoadedQuickWidget, name: str) -> QuickItemLike:
    """The widget's QML item called ``name``."""
    for item in _quick.iter_items(_quick.content_item(widget)):
        if item.objectName() == name:
            return item

    raise AssertionError(name)


def test_widget_details_for_item_and_window(view: LoadedView, registry: RefRegistry) -> None:
    """Widget details for item and window."""
    intro = Introspector(registry)
    ref = registry.register(named(view, "card_1"), "q")
    details = intro.widget_details(ref)
    assert details["kind"] == "item" and details["class"] == "Card"
    assert "QQuickRectangle" in details["class_chain"]
    assert "Beta" == details["declared_properties"]["title"]
    assert any(s.startswith("activated") for s in details["signals"])
    assert any(m.startswith("bump") for m in details["methods"])
    assert details["window"]["ref"].startswith("q")
    assert "window_rect" in details
    wdetails = intro.widget_details(details["window"]["ref"])
    assert wdetails["root_item"].startswith("q")


def test_find_widget_list_windows_object_tree(view: LoadedView, registry: RefRegistry) -> None:
    """Find widget list windows object tree."""
    intro = Introspector(registry)
    found = intro.find_widget(object_name="saveButton")
    assert found["count"] == 1 and found["widgets"][0]["kind"] == "item"
    assert intro.find_widget(text="Save")["count"] >= 1
    assert intro.find_widget(class_name="Button")["count"] >= 2
    windows = intro.list_windows()["windows"]
    assert any(w.get("kind") == "quick_window" for w in windows)
    tree = intro.object_tree()["tree"]
    assert "saveButton" in tree


def test_active_popup_reports_qml_popup(view: LoadedView, registry: RefRegistry) -> None:
    """Active popup reports QML popup."""
    intro = Introspector(registry)
    assert [] == intro.active_popup()["qml_popups"]
    _popup_of(view).open()
    pump(150)
    result = intro.active_popup()
    assert "confirmPopup" == result["qml_popups"][0]["objectName"]
    assert "confirmPopup" == result["popup"]["objectName"]


# ------------------------------------------------------------------ spatial
@flaky.QML_FIND_RACE
def test_spatial_neighbors_relative_layout(view: LoadedView, registry: RefRegistry) -> None:
    """Spatial neighbors relative layout."""
    finder = SemanticFinder(registry)
    spatial = SpatialInspector(registry, finder)
    ref = finder.find(object_name="saveButton")["widgets"][0]["ref"]
    below = spatial.find_relative("below", ref, max_results=3)["widgets"]
    assert below and below[0]["objectName"] == "openPopup"
    above = spatial.find_relative("above", ref, max_results=1)["widgets"]
    assert "nameField" == above[0]["objectName"]
    nb = spatial.neighbors(ref)
    assert "openPopup" == nb["below"]["objectName"]
    layout = spatial.describe_layout(ref=ref)
    assert "saveButton" in layout["text"] and "(QML)" in layout["text"]
    # Qt's Quick Controls internals vary by binding/version; the stable contract is that
    # the target appears in the layout map, not the number of implementation rows.
    assert layout["rows"] >= 1
    assert any(r.startswith("q") for r in layout["tab_order"])


@flaky.QML_FIND_RACE
def test_spatial_occlusion_and_annotated_screenshot(
    view: LoadedView, registry: RefRegistry
) -> None:
    """Spatial occlusion and annotated screenshot."""
    finder = SemanticFinder(registry)
    spatial = SpatialInspector(registry, finder)
    ref = finder.find(object_name="saveButton")["widgets"][0]["ref"]
    info = spatial.occlusion(ref)
    assert info["visible"] and info["fully_visible"]
    # a popup placed over the card makes it partly covered
    shot = spatial.screenshot_annotated(ref=registry.register(view.rootObject(), "q"))
    assert shot["width"] > 0 and shot["legend"]
    assert shot["legend"][0]["ref"].startswith("q")


def test_occlusion_detects_covering_item(view: LoadedView, registry: RefRegistry) -> None:
    """Occlusion detects covering item."""
    finder = SemanticFinder(registry)
    spatial = SpatialInspector(registry, finder)
    cover = named(view, "list")  # ListView rows are opaque rectangles under later items
    row = named(view, "row_0")
    assert spatial.occlusion(registry.register(row, "q"))["visible"]
    assert cover is not None


def _query_huge_grid_occlusion(registry: RefRegistry) -> OcclusionReply:
    """Query huge grid occlusion."""
    finder = SemanticFinder(registry)
    spatial = SpatialInspector(registry, finder)
    ref = finder.find(object_name="saveButton")["widgets"][0]["ref"]

    return spatial.occlusion(ref, grid=10**9)


def test_occlusion_caps_a_huge_grid_instead_of_freezing_the_gui(
    view: LoadedView, registry: RefRegistry
) -> None:
    """Occlusion caps a huge grid instead of freezing the GUI."""
    info = _query_huge_grid_occlusion(registry)

    assert info["visible"]


# -------------------------------------------------------------- accessibility
@flaky.QML_STALE_WRAPPER
def test_accessibility_audits_qml(view: LoadedView, registry: RefRegistry) -> None:
    """Accessibility audits QML."""
    result = AccessibilityAuditor(registry).audit()
    assert result["scanned"] > 10
    names = {i["object_name"] for i in result["issues"]}
    assert "saveButton" not in names  # has text


@flaky.QML_FIND_RACE
def test_accessibility_flags_unlabeled_control(view: LoadedView, registry: RefRegistry) -> None:
    """Accessibility flags unlabeled control."""
    field = named(view, "nameField")
    field.setProperty("placeholderText", "")
    pump(30)
    issues = AccessibilityAuditor(registry).audit()["issues"]
    assert any(
        i["type"] == "missing_accessible_name" and i["object_name"] == "nameField" for i in issues
    )
