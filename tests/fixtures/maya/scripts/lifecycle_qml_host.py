"""Open and close a ``QQuickWidget`` inside a ``workspaceControl``; runs inside Maya.

Defines ``__main__.lc_open_qml(path)`` and ``__main__.lc_close_qml()``. The Python objects stay on
``__main__`` while the control is open and are dropped on close, as a Maya tool would.
"""

import maya.cmds as cmds
import maya.OpenMayaUI as omui
from PySide6 import QtCore, QtQuickWidgets, QtWidgets
from shiboken6 import wrapInstance

import __main__

CONTROL = "lcQmlWC"


def lc_open_qml(path):
    if cmds.workspaceControl(CONTROL, exists=True):
        cmds.deleteUI(CONTROL, control=True)
    cmds.workspaceControl(
        CONTROL, label="lcQml", floating=True, retain=False, initialWidth=300, initialHeight=200
    )
    holder = wrapInstance(int(omui.MQtUtil.findControl(CONTROL)), QtWidgets.QWidget)
    widget = QtQuickWidgets.QQuickWidget()
    widget.setResizeMode(QtQuickWidgets.QQuickWidget.ResizeMode.SizeRootObjectToView)
    widget.setSource(QtCore.QUrl.fromLocalFile(path))
    widget.setObjectName("lcQmlWidget")
    if holder.layout() is None:
        holder.setLayout(QtWidgets.QVBoxLayout())
    holder.layout().addWidget(widget)
    __main__.lc_qml_widget = widget
    errors = [e.toString() for e in widget.errors()]
    return "; ".join(errors)


def lc_close_qml():
    __main__.lc_qml_widget = None
    if cmds.workspaceControl(CONTROL, exists=True):
        cmds.deleteUI(CONTROL, control=True)


__main__.lc_open_qml = lc_open_qml
__main__.lc_close_qml = lc_close_qml
