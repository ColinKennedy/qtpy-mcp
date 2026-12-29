"""Run inside Houdini: open Houdini's own message box a moment from now, and return at once.

The box is drawn by Houdini (not a Qt widget), so it blocks its own caller; a timer opens it
after this script returns. The pressed button's index is written to the file named by
``$QTPY_OUT``: Return picks the default (0, "Yes"), Escape the close choice (1, "No").
"""

import hou
from PySide2 import QtCore

answer_file = hou.getenv("QTPY_OUT")


def _open():
    answer = hou.ui.displayMessage(
        "Create the node?",
        buttons=("Yes", "No"),
        default_choice=0,
        close_choice=1,
        title="Houdini's own box",
    )

    with open(answer_file, "w", encoding="utf-8") as out:
        out.write(str(answer))


# Uses, or must run after, a definition above it, so it cannot move up.
QtCore.QTimer.singleShot(300, _open)  # colint: ignore[STY-004]
