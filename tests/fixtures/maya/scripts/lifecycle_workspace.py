"""Build a floating ``workspaceControl`` holding a few ``cmds`` controls; runs inside Maya.

Expects ``NAME`` (the control name) to be set by the caller.
"""

import maya.cmds as cmds

if cmds.workspaceControl(NAME, exists=True):  # noqa: F821
    cmds.deleteUI(NAME, control=True)  # noqa: F821

cmds.workspaceControl(
    NAME,  # noqa: F821
    label=NAME + " label",  # noqa: F821
    floating=True,
    retain=False,
    initialWidth=300,
    initialHeight=200,
)
cmds.setParent(NAME)  # noqa: F821
cmds.columnLayout(NAME + "Col", adjustableColumn=True)  # noqa: F821
cmds.button(NAME + "Button", label="Workspace Button")  # noqa: F821
cmds.textField(NAME + "Field", text="inside")  # noqa: F821
