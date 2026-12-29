"""Run inside Houdini: open a modal Qt message box a moment from now, and return at once.

The box runs its own nested event loop, as a Python Panel's dialog would. Which button was
pressed is stored in the application property ``dialogAnswer``.
"""

from PySide2 import QtCore, QtWidgets

QtWidgets.QApplication.instance().setProperty("dialogAnswer", 0)


def _open():
    box = QtWidgets.QMessageBox(
        QtWidgets.QMessageBox.Question,
        "Qt dialog in Houdini",
        "Create the node?",
        QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
    )
    box.setObjectName("houdiniQtDialog")
    answer = box.exec_()
    QtWidgets.QApplication.instance().setProperty("dialogAnswer", int(answer))


# Uses, or must run after, a definition above it, so it cannot move up.
QtCore.QTimer.singleShot(300, _open)  # colint: ignore[STY-004]
