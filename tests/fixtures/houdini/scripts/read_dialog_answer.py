"""Run inside Houdini: write the stored dialog answer to the file named by $QTPY_OUT."""

import hou
from PySide2 import QtWidgets

answer = QtWidgets.QApplication.instance().property("dialogAnswer")

with open(hou.getenv("QTPY_OUT"), "w", encoding="utf-8") as out:
    out.write(str(answer))
