"""Run inside Houdini: open a modal Qt message box a moment from now, and return at once.

The box runs its own nested event loop, as a Python Panel's dialog would. Which button was
pressed is stored in the application property ``dialogAnswer``.
"""

from PySide2 import QtCore, QtWidgets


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


QtWidgets.QApplication.instance().setProperty("dialogAnswer", 0)
QtCore.QTimer.singleShot(300, _open)
