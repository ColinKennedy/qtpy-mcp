"""``QGraphicsSimpleTextItem`` labels (Maya's Node Editor node names) in the scene tools."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from qtpy_mcp.probe._qt import QtWidgets
from qtpy_mcp.probe.graphics_qml import GraphicsQmlActions
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.scene_inspector import SceneInspector


@pytest.fixture
def labelled_view(qapp: QtWidgets.QApplication) -> Iterator[QtWidgets.QGraphicsView]:
    """A graphics view with labelled nodes."""
    scene = QtWidgets.QGraphicsScene(0, 0, 400, 300)
    node = scene.addRect(0, 0, 120, 40)
    node.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
    node.setPos(100, 100)
    label = QtWidgets.QGraphicsSimpleTextItem("pCube1", node)
    label.setPos(10, 10)
    view = QtWidgets.QGraphicsView(scene)
    view.resize(420, 320)
    view.show()
    qapp.processEvents()

    yield view
    view.close()


def test_scene_snapshot_reports_simple_text_item_text(
    registry: RefRegistry, labelled_view: QtWidgets.QGraphicsView
) -> None:
    """Scene snapshot reports simple text item text."""
    items = SceneInspector(registry).scene_snapshot(registry.register(labelled_view))["items"]

    assert (["pCube1"]) == [
        item.get("text") for item in items if item["class"] == "QGraphicsSimpleTextItem"
    ]


def test_graphics_click_finds_a_simple_text_item_by_text_and_selects_its_node(
    registry: RefRegistry, labelled_view: QtWidgets.QGraphicsView
) -> None:
    """Graphics click finds a simple text item by text and selects its node."""
    reply = GraphicsQmlActions(registry).graphics(
        registry.register(labelled_view), "click", text="pCube1"
    )

    assert "QGraphicsSimpleTextItem" == reply["class"]
    selected = labelled_view.scene().selectedItems()
    assert ["QGraphicsRectItem"] == [type(item).__name__ for item in selected]
