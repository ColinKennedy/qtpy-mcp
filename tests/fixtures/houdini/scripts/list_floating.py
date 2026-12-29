"""Run inside Houdini: write the names of the floating panels to the file in $QTPY_OUT."""

import hou

names = [panel.name() for panel in hou.ui.floatingPanels()]

with open(hou.getenv("QTPY_OUT"), "w", encoding="utf-8") as out:
    out.write("\n".join(names))
