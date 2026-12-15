"""A window whose button opens a modal ``cmds.confirmDialog``; runs inside Maya.

The answer lands in ``__main__.lc_modal`` (``{"answer": ...}``) once the dialog closes.
"""

import maya.cmds as cmds

import __main__

if cmds.window("lcModalWin", exists=True):
    cmds.deleteUI("lcModalWin")
__main__.lc_modal = {"answer": None, "opened": 0}


def _open(*_args):
    __main__.lc_modal["opened"] += 1
    __main__.lc_modal["answer"] = cmds.confirmDialog(
        title="lcConfirm", message="Proceed?", button=["Yes", "No"], defaultButton="Yes",
        cancelButton="No", dismissString="No",
    )  # fmt: skip


cmds.window("lcModalWin", title="lcModalWin title", widthHeight=(240, 80))
cmds.columnLayout(adjustableColumn=True)
cmds.button("lcModalButton", label="Open Dialog", command=_open)
cmds.showWindow("lcModalWin")
