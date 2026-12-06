"""Run inside Houdini: open the visible QML demo (QQuickView host) as a floating panel."""

import hou

if hou.node("/obj/qml_demo") is None:
    hou.node("/obj").createNode("geo", "qml_demo")

tab = hou.ui.curDesktop().createFloatingPaneTab(
    hou.paneTabType.PythonPanel, position=(300, 200), size=(420, 620)
)
tab.setActiveInterface(hou.pypanel.interfaceByName("qml_demo_view"))
