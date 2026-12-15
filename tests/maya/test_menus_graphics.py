"""``qt_scene_snapshot``, ``qt_graphics`` and the VTK tools on Maya."""

from __future__ import annotations

import re
import time

import pytest

from tests.maya.conftest import MayaApp
from tests.real.conftest import text_of

SCENE_SCRIPT = """
from PySide6 import QtCore, QtGui, QtWidgets
import __main__
for old in QtWidgets.QApplication.topLevelWidgets():
    if old.objectName() == 'qtmcpGfx':
        old.close()
        old.deleteLater()
main = [w for w in QtWidgets.QApplication.topLevelWidgets() if w.objectName() == 'MayaWindow'][0]
scene = QtWidgets.QGraphicsScene(0, 0, 400, 300)
__main__.qtmcp_gfx_hits = []
class Box(QtWidgets.QGraphicsRectItem):
    def mousePressEvent(self, event):
        __main__.qtmcp_gfx_hits.append(self.data(0))
        super().mousePressEvent(event)
rect = Box(20, 20, 100, 60)
rect.setData(0, 'rect')
rect.setBrush(QtGui.QBrush(QtGui.QColor('red')))
scene.addItem(rect)
# QTMCP-002: nothing keeps the QGraphicsTextItem wrapper alive.
scene.addText('Unretained label').setPos(200, 150)
view = QtWidgets.QGraphicsView(scene, QtWidgets.QWidget(main, QtCore.Qt.WindowType.Window))
holder = view.parentWidget()
holder.setObjectName('qtmcpGfx')
lay = QtWidgets.QVBoxLayout(holder)
lay.addWidget(view)
view.setObjectName('qtmcpGfxView')
holder.resize(440, 340)
holder.show()
__main__.qtmcp_scene = scene
"""


@pytest.fixture
def scene_view(maya: MayaApp) -> str:
    maya.py_exec(SCENE_SCRIPT)
    return maya.ref(object_name="qtmcpGfxView")


def test_scene_snapshot_lists_items_of_a_built_scene(maya: MayaApp, scene_view: str) -> None:
    out = maya.text("qt_scene_snapshot", ref=scene_view)

    assert "Unretained label" in out
    assert "Box" in out and "QGraphicsTextItem" in out


def test_unretained_add_text_item_is_found_by_text(maya: MayaApp, scene_view: str) -> None:
    """QTMCP-002: the text item's wrapper is not held by anyone."""
    maya.text("qt_graphics", ref=scene_view, action="click", text="Unretained label")


def test_graphics_click_by_index_reaches_the_item(maya: MayaApp, scene_view: str) -> None:
    snapshot = maya.text("qt_scene_snapshot", ref=scene_view)
    index = next(
        int(line.split("]")[0].strip(" -#[")) for line in snapshot.splitlines() if "Box" in line
    )

    maya.text("qt_graphics", ref=scene_view, action="click", item=index)

    assert maya.py("__import__('__main__').qtmcp_gfx_hits") == "['rect']"


def _node_editor_view(maya: MayaApp) -> str:
    maya.mel("NodeEditorWindow")
    maya.py_exec(
        "import maya.cmds as cmds\n"
        "ed = 'nodeEditorPanel1NodeEditorEd'\n"
        "cmds.nodeEditor(ed, e=True, addNode='boxA')\n"
        "cmds.nodeEditor(ed, e=True, addNode='boxB')\n"
        "cmds.nodeEditor(ed, e=True, frameAll=True)\n"
    )
    time.sleep(2)
    listing = maya.text("qt_find_widget", class_name="QGraphicsView", visible_only=True)
    for line in listing.splitlines():
        match = re.search(r"\[ref=([^\]]+)\]", line)
        if match and "qtmcpGfxView" not in line:
            return match.group(1)
    raise AssertionError(f"no Node Editor view: {listing}")


def test_node_editor_snapshot_names_the_nodes_and_click_selects_one(maya: MayaApp) -> None:
    maya.mel("file -f -new")
    maya.mel("polyCube -n boxA; polyCube -n boxB; select -cl")
    view = _node_editor_view(maya)

    snapshot = maya.text("qt_scene_snapshot", ref=view)
    first_label = next(line for line in snapshot.splitlines() if "QGraphicsSimpleTextItem" in line)
    label_index = int(re.search(r"\[(\d+)\]", first_label).group(1))
    name = re.search(r'"([^"]+)"', first_label).group(1)
    maya.text("qt_graphics", ref=view, action="click", item=label_index - 1)  # the node, its parent
    selected = maya.py("__import__('maya.cmds').cmds.ls(sl=True)")
    found = maya.text("qt_graphics", ref=view, action="click", text=name)

    assert selected == f"['{name}']"
    assert "QGraphicsSimpleTextItem" in found  # the label is found by its text (QTMCP fix)


def test_vtk_scene_info_refuses_a_non_vtk_widget_clearly(maya: MayaApp) -> None:
    result = maya.call("qt_vtk_scene_info", ref=maya.visible_ref(class_name="QMenuBar"))

    assert result.is_error
    assert "VTK" in text_of(result) or "vtk" in text_of(result)


def test_vtk_screenshot_of_a_non_vtk_widget_grabs_it_or_refuses_clearly(maya: MayaApp) -> None:
    result = maya.call("qt_vtk_screenshot", ref=maya.visible_ref(class_name="QMenuBar"))

    if result.is_error:
        assert "VTK" in text_of(result) or "vtk" in text_of(result)
    else:
        assert any(block.type == "image" for block in result.content)
