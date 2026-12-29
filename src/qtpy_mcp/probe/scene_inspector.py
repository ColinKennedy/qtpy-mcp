"""QGraphicsScene inspection: item enumeration and detail extraction."""

from __future__ import annotations

import logging

from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._qt import QtWidgets, optional
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.reply_types import SceneItemDetails, SceneItemSummary, SceneSnapshotReply

_QGraphicsView = QtWidgets.QGraphicsView
_QGraphicsSimpleTextItem = QtWidgets.QGraphicsSimpleTextItem

logger = logging.getLogger(__name__)


def item_text(item: QtWidgets.QGraphicsItem) -> str | None:
    """The text of a scene text item, or ``None`` for an item without text.

    Covers ``QGraphicsTextItem`` (``toPlainText``) and ``QGraphicsSimpleTextItem`` (``text``),
    which is what Maya's Node Editor uses for its node labels.
    """
    if isinstance(item, _QGraphicsSimpleTextItem):
        return item.text()

    if not hasattr(item, "toPlainText"):
        return None

    try:
        return str(item.toPlainText())
    except (RuntimeError, TypeError):
        logger.debug("toPlainText failed on %s", type(item).__name__, exc_info=True)

        return ""


class SceneInspector:
    """Inspects QGraphicsView scenes and their items."""

    def __init__(self, registry: RefRegistry) -> None:
        """Resolve refs through the given registry."""
        self._registry = registry

    def scene_snapshot(self, ref: str) -> SceneSnapshotReply:
        """Get all items in a QGraphicsScene."""
        obj = self._registry.resolve_or_raise(ref)
        _quick.reject_quick(
            obj, ref, "a QGraphicsView", "Inspect Quick items with qt_qml or qt_snapshot."
        )

        if not isinstance(obj, _QGraphicsView):
            raise ValueError(f"Ref {ref} is not a QGraphicsView")

        # The stubs say scene() is never None; a view without a scene returns None.
        scene = optional(obj.scene())

        if scene is None:
            return {"items": []}

        items: list[SceneItemSummary] = []

        for item in scene.items():
            info: SceneItemSummary = {
                "class": type(item).__name__,
                "pos": [item.pos().x(), item.pos().y()],
                "bounds": [item.boundingRect().width(), item.boundingRect().height()],
                "z": item.zValue(),
                "visible": item.isVisible(),
            }
            # Try to get text for text items
            text = item_text(item)

            if text is not None:
                info["text"] = text

            # Custom data
            data = item.data(0)

            if data is not None:
                info["data"] = repr(data)

            items.append(info)

        return {"items": items}

    def scene_item_details(self, ref: str, item_index: int) -> SceneItemDetails:
        """Get details of a specific scene item by index."""
        obj = self._registry.resolve_or_raise(ref)

        if not isinstance(obj, _QGraphicsView):
            raise ValueError(f"Ref {ref} is not a QGraphicsView")

        scene = obj.scene()

        if scene is None:
            raise ValueError("No scene attached to view")

        all_items = scene.items()

        if item_index < 0 or item_index >= len(all_items):
            raise ValueError(f"Item index {item_index} out of range (0..{len(all_items) - 1})")

        item = all_items[item_index]
        bounds = item.boundingRect()
        position = item.pos()
        scene_bounds = item.sceneBoundingRect()

        result: SceneItemDetails = {
            "class": type(item).__name__,
            "pos": [position.x(), position.y()],
            "bounds": [bounds.width(), bounds.height()],
            "scene_bounds": [
                scene_bounds.x(),
                scene_bounds.y(),
                scene_bounds.width(),
                scene_bounds.height(),
            ],
            "z": item.zValue(),
            "visible": item.isVisible(),
            "enabled": item.isEnabled(),
            "flags": item.flags().value if hasattr(item.flags(), "value") else 0,
            "child_count": len(item.childItems()),
        }

        text = item_text(item)

        if text is not None:
            result["text"] = text

        if hasattr(item, "pen"):
            try:
                pen = item.pen()
                result["pen_color"] = pen.color().name()
                result["pen_width"] = pen.widthF()
            except (RuntimeError, TypeError):
                result["pen_color"] = None

        if hasattr(item, "brush"):
            try:
                brush = item.brush()
                result["brush_color"] = brush.color().name()
            except (RuntimeError, TypeError):
                result["brush_color"] = None

        return result
