"""Input, drags and popups in a QQuickWidget whose window is never active (a DCC host).

The scene never receives a real focus-in, so keys must be delivered to the item itself, pointer
moves with a button held must reach the item that took the press, and popups (which sit beside
the root item) must be found.
"""

from __future__ import annotations

import gc
import os
from collections.abc import Iterator, Sequence

import pytest

from qtpy_mcp.probe import _quick_input
from qtpy_mcp.probe._qt import QtCore, QtWidgets, invalidate_wrapper, is_valid_wrapper
from qtpy_mcp.probe._quick_protocols import QuickItemLike
from qtpy_mcp.probe.introspector import Introspector
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.reply_types import FindWidgetReply
from tests.qml_core_support import LoadedQuickWidget, has_quick, load_quick_widget, pump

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
    QtCore.QCoreApplication.sendPostedEvents(None, int(QtCore.QEvent.Type.DeferredDelete))
    qapp.processEvents()
    # A wrapper of a destroyed item that outlives the test is handed back for a new item that
    # reuses its address; that item then reads as deleted and drops out of the next test's walk.
    del widget
    gc.collect()


@pytest.fixture
def registry() -> RefRegistry:
    """An empty ref registry."""
    return RefRegistry()


def _scene_children(root: QuickItemLike) -> Sequence[QuickItemLike]:
    """Refresh stale PySide wrappers before looking up any control by name."""
    children = root.childItems()
    # All targets are direct children in hosted_widget.qml. PySide can reuse a stale
    # QMetaObject wrapper for a new item at the same address (as in test_qml_input).
    stale = [
        child
        for child in children
        if not isinstance(child, QtCore.QObject) or not is_valid_wrapper(child)
    ]

    if stale:
        for child in stale:
            invalidate_wrapper(child)

        return root.childItems()

    return children


@pytest.fixture
def items(host: LoadedQuickWidget, registry: RefRegistry) -> dict[str, QuickItemLike]:
    """Keep the input targets and their Qt parents alive without walking control internals."""
    window = host.quickWindow()
    root = host.rootObject()
    assert root is not None
    registry.hold(window, window.contentItem(), root)

    return {item.objectName(): item for item in _scene_children(root) if item.objectName()}


def _ref_of(registry: RefRegistry, items: dict[str, QuickItemLike], name: str) -> str:
    """Register the named object and return its ref."""
    return registry.register(items[name], "q")


def test_typed_text_reaches_a_field_in_a_background_host(
    registry: RefRegistry, items: dict[str, QuickItemLike]
) -> None:
    """Typed text reaches a field in a background host."""
    quick = _quick_input.QuickInput(registry)

    quick.keys(_ref_of(registry, items, "field"), None, "press", "abc", "type", False, 0)

    assert "abc" == items["field"].property("text")


def test_arrow_key_moves_a_slider_in_a_background_host(
    registry: RefRegistry, items: dict[str, QuickItemLike]
) -> None:
    """Arrow key moves a slider in a background host."""
    quick = _quick_input.QuickInput(registry)

    quick.keys(_ref_of(registry, items, "slider"), "Right", "press", None, "type", False, 0)

    assert 11 == items["slider"].property("value")


def test_drag_onto_a_drop_area_drops_the_source(
    registry: RefRegistry, items: dict[str, QuickItemLike], host: LoadedQuickWidget
) -> None:
    """Drag onto a drop area drops the source."""
    quick = _quick_input.QuickInput(registry)

    quick.drag(
        {"ref": _ref_of(registry, items, "row")},
        {"ref": _ref_of(registry, items, "zone")},
        None,
        "left",
        None,
        10,
        0,
    )
    pump(50)

    assert "row" == host.rootObject().property("dropped")


def test_manual_press_move_release_drags_the_item(
    registry: RefRegistry, items: dict[str, QuickItemLike]
) -> None:
    """Manual press move release drags the item."""
    quick = _quick_input.QuickInput(registry)
    row, zone = _ref_of(registry, items, "row"), _ref_of(registry, items, "zone")
    start_x = items["row"].x()

    quick.mouse(row, "press")
    # Qt Quick starts a drag on the first move past the drag distance and follows on the next;
    # events are processed between moves, as ``qt_drag`` does.
    quick.mouse(row, "move", position=(75, 15))
    pump(20)
    quick.mouse(zone, "move")
    pump(20)
    moved_x = items["row"].x()
    quick.mouse(zone, "release", force=True)

    assert moved_x > start_x


def test_finder_sees_inside_an_open_popup_of_a_hosted_scene(
    registry: RefRegistry, items: dict[str, QuickItemLike]
) -> None:
    """Finder sees inside an open popup of a hosted scene."""
    quick = _quick_input.QuickInput(registry)
    quick.mouse(_ref_of(registry, items, "openButton"), "click")
    pump(150)

    found = Introspector(registry).find_widget(object_name="verboseCheck", visible_only=False)

    assert ["verboseCheck"] == [w["objectName"] for w in found["widgets"]]


def _find_after_collections(registry: RefRegistry) -> FindWidgetReply:
    """Find a popup item after repeated garbage collections."""
    finder = Introspector(registry)

    for _ in range(5):
        finder.find_widget(object_name="openButton", visible_only=False)
        gc.collect()

    return finder.find_widget(object_name="verboseCheck", visible_only=False)


def test_popup_content_survives_garbage_collection_between_finds(
    registry: RefRegistry, items: dict[str, QuickItemLike]
) -> None:
    """A find must not leave wrappers for the cyclic collector to free in arbitrary order.

    The walk used to leave a reference cycle holding every wrapper it touched. Collected later,
    a parent wrapper could go before its children's and PySide then deleted the real QML items.
    """
    quick = _quick_input.QuickInput(registry)
    quick.mouse(_ref_of(registry, items, "openButton"), "click")
    pump(150)
    found = _find_after_collections(registry)
    assert ["verboseCheck"] == [w["objectName"] for w in found["widgets"]]
