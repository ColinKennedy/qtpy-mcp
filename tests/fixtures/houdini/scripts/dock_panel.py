"""Run inside Houdini (hscript ``python <this file>``): scene setup and dock the QML panel."""

import hou

if hou.node("/obj/qml_demo") is None:
    hou.node("/obj").createNode("geo", "qml_demo")

desktop = hou.ui.curDesktop()
pane = desktop.panes()[0]
# Split an existing pane so the QML app is docked into Houdini's own layout, not floating.
new_pane = pane.splitVertically()
tab = new_pane.createTab(hou.paneTabType.PythonPanel)
tab.setActiveInterface(hou.pypanel.interfaceByName("qml_demo"))
tab.setName("qml_demo_tab")
