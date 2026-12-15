"""Build (or rebuild) a small ``cmds.window`` for lifecycle tests; runs inside Maya.

Expects ``NAME`` (the window name) to be set by the caller.
"""

import maya.cmds as cmds

import __main__

if cmds.window(NAME, exists=True):  # noqa: F821
    cmds.deleteUI(NAME)  # noqa: F821
__main__.lc_state = {"clicks": 0}


def _click(*_args):
    __main__.lc_state["clicks"] += 1


cmds.window(NAME, title=NAME + " title", widthHeight=(300, 160))  # noqa: F821
cmds.columnLayout(NAME + "Col", adjustableColumn=True)  # noqa: F821
cmds.button(NAME + "Button", label="Lifecycle Button", command=_click)  # noqa: F821
cmds.textField(NAME + "Field", text="hello")  # noqa: F821
cmds.showWindow(NAME)  # noqa: F821
