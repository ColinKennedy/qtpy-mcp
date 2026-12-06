"""Run inside Houdini: close every floating panel so one test cannot leave focus elsewhere."""

import hou

for panel in hou.ui.floatingPanels():
    panel.close()
