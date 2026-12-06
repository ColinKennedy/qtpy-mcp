"""Run inside Houdini: open the QML demo as a floating Python Panel window."""

import hou

tab = hou.ui.curDesktop().createFloatingPaneTab(
    hou.paneTabType.PythonPanel, position=(300, 200), size=(420, 620)
)
tab.setActiveInterface(hou.pypanel.interfaceByName("qml_demo"))
