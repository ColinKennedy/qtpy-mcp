"""Run inside Houdini (hscript ``python <this file>``): make sure a node exists and select it."""

import hou

node = hou.node("/obj/qml_demo") or hou.node("/obj").createNode("geo", "qml_demo")
hou.clearAllSelected()
node.setSelected(True)
