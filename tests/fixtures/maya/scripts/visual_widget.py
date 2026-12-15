"""Build a top-level Qt widget made of solid colour blocks inside Maya, plus a cmds window.

Run through ``MayaApp.run_script``. Layout (200x120): red left half, green top-right,
blue bottom-right. ``qtmcpSwatch`` is the window; ``qtmcpRed`` / ``qtmcpGreen`` / ``qtmcpBlue``
are its children. ``__main__.qtmcp_swatch`` keeps it alive.
"""

import maya.cmds as cmds
from PySide6 import QtCore, QtWidgets

import __main__

old = getattr(__main__, "qtmcp_swatch", None)
if old is not None:
    old.close()
    old.deleteLater()

swatch = QtWidgets.QWidget()
swatch.setObjectName("qtmcpSwatch")
swatch.setWindowTitle("qtmcp swatch")
swatch.setAttribute(QtCore.Qt.WA_StyledBackground, True)
swatch.setStyleSheet("#qtmcpSwatch { background: #ffffff; }")
swatch.setGeometry(150, 150, 200, 120)
for name, colour, rect in (
    ("qtmcpRed", "#ff0000", (0, 0, 100, 120)),
    ("qtmcpGreen", "#00ff00", (100, 0, 100, 60)),
    ("qtmcpBlue", "#0000ff", (100, 60, 100, 60)),
):
    block = QtWidgets.QWidget(swatch)
    block.setObjectName(name)
    block.setAttribute(QtCore.Qt.WA_StyledBackground, True)
    block.setStyleSheet(f"#{name} {{ background: {colour}; }}")
    block.setGeometry(*rect)
swatch.show()
swatch.raise_()
__main__.qtmcp_swatch = swatch

if cmds.window("qtmcpShot", exists=True):
    cmds.deleteUI("qtmcpShot")
cmds.window("qtmcpShot", title="qtmcp shot window", widthHeight=(300, 200))
cmds.columnLayout(adjustableColumn=True)
__main__.qtmcp_shot = {"clicks": 0, "text": "", "check": False}


def _count(*_args):
    __main__.qtmcp_shot["clicks"] += 1


def _set_text(value):
    __main__.qtmcp_shot["text"] = value


cmds.button("qtmcpShotButton", label="Shot Button", command=_count)
cmds.textField("qtmcpShotText", text="", changeCommand=_set_text, enterCommand=_set_text)
cmds.checkBox("qtmcpShotCheck", label="Shot Check", value=False)
cmds.showWindow("qtmcpShot")

# A slow animation on a spare child, so qt_animations has something to list and advance.
from PySide6 import QtCore as _QtCore

anim_box = QtWidgets.QWidget(swatch)
anim_box.setObjectName("qtmcpAnimBox")
anim_box.setGeometry(0, 100, 10, 10)
anim = _QtCore.QPropertyAnimation(anim_box, b"maximumWidth", swatch)
anim.setStartValue(10)
anim.setEndValue(110)
anim.setDuration(20000)
__main__.qtmcp_anim = anim
