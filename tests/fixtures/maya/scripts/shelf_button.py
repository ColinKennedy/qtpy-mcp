"""Add a shelf button that creates a sphere. Run through ``MayaApp.run_script``.

The button lives on the current shelf; ``qtmcpShelfBtn`` is replaced on every run.
"""

import maya.cmds as cmds
import maya.mel as mel

top = mel.eval("$qtmcpTop = $gShelfTopLevel")
current = cmds.tabLayout(top, query=True, selectTab=True)
if cmds.shelfButton("qtmcpShelfBtn", exists=True):
    cmds.deleteUI("qtmcpShelfBtn")
if cmds.objExists("qtmcpShelfSphere"):
    cmds.delete("qtmcpShelfSphere")
cmds.shelfButton(
    "qtmcpShelfBtn",
    parent=top + "|" + current,
    label="qtmcp",
    annotation="qtmcp shelf sphere",
    image="polySphere.png",
    sourceType="python",
    command="import maya.cmds as c; c.polySphere(name='qtmcpShelfSphere')",
)
