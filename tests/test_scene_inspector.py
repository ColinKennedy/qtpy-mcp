"""Tests for the SceneInspector module."""

import pytest

from qtpy_mcp.probe.introspector import Introspector
from qtpy_mcp.probe.scene_inspector import SceneInspector
from qtpy_mcp.reply_types import SceneItemSummary, WidgetDetailsReply


def _snapshot_and_find_ref(introspector, name):
    tree = introspector.snapshot()["tree"]

    for line in tree.split("\n"):
        if name in line and "[ref=" in line:
            start = line.index("[ref=") + 5
            end = line.index("]", start)

            return line[start:end]

    raise ValueError(f"Widget '{name}' not found in snapshot")


def _snapshot_scene_items(
    introspector: Introspector, scene_inspector: SceneInspector
) -> list[SceneItemSummary]:
    """Snapshot scene items."""
    ref = _snapshot_and_find_ref(introspector, "TestGraphicsView")
    result = scene_inspector.scene_snapshot(ref)

    return result["items"]


def _expect_shape_classes(classes: list[object]) -> None:
    """Expect shape classes."""
    assert "QGraphicsRectItem" in classes
    assert "QGraphicsEllipseItem" in classes
    assert "QGraphicsTextItem" in classes


def test_scene_snapshot(qapp, sample_window, introspector, scene_inspector):
    """Scene snapshot."""
    items = _snapshot_scene_items(introspector, scene_inspector)
    # We added 3 items: rect, ellipse, text
    assert len(items) == 3

    classes = [i["class"] for i in items]
    _expect_shape_classes(classes)


def _snapshot_text_items(
    introspector: Introspector, scene_inspector: SceneInspector
) -> list[object]:
    """Snapshot text items."""
    ref = _snapshot_and_find_ref(introspector, "TestGraphicsView")
    result = scene_inspector.scene_snapshot(ref)

    return [i for i in result["items"] if "text" in i]


def test_scene_item_has_text(qapp, sample_window, introspector, scene_inspector):
    """Scene item has text."""
    text_items = _snapshot_text_items(introspector, scene_inspector)
    assert len(text_items) == 1
    assert text_items[0]["text"] == "Hello"


def _expect_item_details(details: WidgetDetailsReply) -> None:
    """Expect item details."""
    assert "class" in details
    assert "pos" in details
    assert "bounds" in details


def test_scene_item_details(qapp, sample_window, introspector, scene_inspector):
    """Scene item details."""
    ref = _snapshot_and_find_ref(introspector, "TestGraphicsView")
    scene_inspector.scene_snapshot(ref)
    # Get details of first item
    details = scene_inspector.scene_item_details(ref, 0)
    _expect_item_details(details)


def test_scene_snapshot_not_graphics_view(qapp, sample_window, introspector, scene_inspector):
    """Scene snapshot not graphics view."""
    ref = _snapshot_and_find_ref(introspector, "SearchField")

    with pytest.raises(ValueError, match="not a QGraphicsView"):
        scene_inspector.scene_snapshot(ref)
