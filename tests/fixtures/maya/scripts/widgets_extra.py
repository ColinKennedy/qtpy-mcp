"""Second test window: more ``maya.cmds`` fields plus plain PySide6 widgets in Maya's process.

Run through ``MayaApp.run_script`` after ``ui_window.py``. Effects are written to
``__main__.qtmcp_extra`` (a dict) so tests read them back by value.
"""

import maya.cmds as cmds
import maya.OpenMayaUI as omui
from PySide6 import QtCore, QtGui, QtWidgets
from shiboken6 import wrapInstance

import __main__

NAME = "qtmcpExtra"
extra = {
    "int": None,
    "float": None,
    "symbol": None,
    "icon_check": None,
    "spin": None,
    "dspin": None,
    "action": 0,
    "slot": [],
    "qt_clicks": 0,
    "dial": None,
}
__main__.qtmcp_extra = extra

if cmds.window(NAME, exists=True):
    cmds.deleteUI(NAME)


def _set(key):
    return lambda value, *_a: extra.__setitem__(key, value)


cmds.window(NAME, title="qtmcp extra", widthHeight=(420, 400))
cmds.columnLayout("qtmcpExtraColumn", adjustableColumn=True)
cmds.intField("qtmcpIntField", value=1, changeCommand=_set("int"))
cmds.floatField("qtmcpFloatField", value=1.0, precision=3, changeCommand=_set("float"))
cmds.symbolCheckBox(
    "qtmcpSymbol", image="polyCube.png", value=False, changeCommand=_set("symbol"),
    annotation="symbol check",
)  # fmt: skip
cmds.iconTextCheckBox(
    "qtmcpIconCheck", label="Icon Check", value=False, changeCommand=_set("icon_check")
)
cmds.formLayout("qtmcpForm")
cmds.setParent("..")
cmds.setParent("..")
cmds.showWindow(NAME)


class Receiver(QtCore.QObject):
    """A QObject with slots and a signal, as an add-on tool would have."""

    shout = QtCore.Signal(str)

    @QtCore.Slot(int)
    def remember(self, value):
        extra["slot"].append(value)

    @QtCore.Slot(str, int)
    def pair(self, text, number):
        extra["slot"].append((text, number))

    @QtCore.Slot(result=int)
    def answer(self):
        return 42


def _build_qt_window():
    old = __main__.__dict__.get("qtmcp_qt_window")
    if old is not None:
        old.close()
        old.deleteLater()
    parent = wrapInstance(int(omui.MQtUtil.mainWindow()), QtWidgets.QWidget)
    win = QtWidgets.QWidget(parent, QtCore.Qt.WindowType.Window)
    win.setObjectName("qtmcpQtWindow")
    win.setWindowTitle("qtmcp qt window")
    layout = QtWidgets.QVBoxLayout(win)
    button = QtWidgets.QPushButton("Qt Button")
    button.setObjectName("qtmcpQtButton")
    button.setToolTip("plain qt button")
    button.setStatusTip("status of qt button")
    button.clicked.connect(lambda: extra.__setitem__("qt_clicks", extra["qt_clicks"] + 1))
    spin = QtWidgets.QSpinBox()
    spin.setObjectName("qtmcpSpin")
    spin.setRange(0, 100)
    spin.valueChanged.connect(_set("spin"))
    dspin = QtWidgets.QDoubleSpinBox()
    dspin.setObjectName("qtmcpDSpin")
    dspin.setRange(-5.0, 5.0)
    dspin.valueChanged.connect(_set("dspin"))
    dial = QtWidgets.QDial()
    dial.setObjectName("qtmcpDial")
    dial.setRange(0, 50)
    dial.valueChanged.connect(_set("dial"))
    receiver = Receiver(win)
    receiver.setObjectName("qtmcpReceiver")
    receiver.shout.connect(lambda text: extra["slot"].append(text))
    tool = QtWidgets.QToolButton()
    tool.setObjectName("qtmcpTool")
    menu = QtWidgets.QMenu(tool)
    menu.setObjectName("qtmcpToolMenu")
    act = QtGui.QAction("Do Thing", menu)
    act.setObjectName("qtmcpAction")
    act.triggered.connect(lambda: extra.__setitem__("action", extra["action"] + 1))
    menu.addAction(act)
    other = QtGui.QAction("Other Thing", menu)
    other.triggered.connect(lambda: extra.__setitem__("action", extra["action"] + 100))
    menu.addAction(other)
    tool.setMenu(menu)
    tool.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
    tool.setText("Tool")
    unlabeled = QtWidgets.QPushButton()
    unlabeled.setObjectName("qtmcpNoLabel")
    for widget in (button, spin, dspin, dial, tool, unlabeled):
        layout.addWidget(widget)
    win.resize(300, 300)
    win.show()
    __main__.qtmcp_qt_window = win
    __main__.qtmcp_receiver = receiver


_build_qt_window()
