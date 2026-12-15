r"""Run inside Maya (through ``qt_host`` and MEL ``python``): open the QML demo.

The test sets ``QML_FILE``, ``QML_IMPORTS`` and ``HOSTING`` before running this file.
``QML_IMPORTS`` is an extra QML import folder ("" for none: Maya ships its own ``qml`` folder)
and ``HOSTING`` says how the QML lives in Maya:

* ``"workspace"``: a ``QQuickWidget`` inside a ``workspaceControl`` (floating, ``retain=False``).
* ``"widget"``: a ``QQuickWidget`` in a floating window parented to Maya's main window.
* ``"view"``: a ``QQuickView`` window.

The Python objects are kept on ``__main__`` so they stay alive while the window is open.
"""

import maya.cmds as cmds
import maya.OpenMayaUI as omui
from PySide6 import QtCore, QtGui, QtQuick, QtQuickWidgets, QtWidgets
from shiboken6 import wrapInstance

import __main__

CUBE = "qmlCube"
CAMERAS = ("persp", "top", "front", "side", "back", "bottom", "left")
WORKSPACE = "qmlDemoWorkspace"


def _ensure_cube():
    if not cmds.objExists(CUBE):
        cmds.polyCube(name=CUBE)
    return CUBE


class Bridge(QtCore.QObject):
    """The Python side of the QML app: it links the QML controls to the Maya scene."""

    hostValueChanged = QtCore.Signal()
    nodeNamesChanged = QtCore.Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        _ensure_cube()
        self._host_value = 0.0
        self._node_names = []
        self.drops = []
        timer = QtCore.QTimer(self)
        timer.timeout.connect(self._poll)
        timer.start(100)

    def _get_value(self):
        return self._host_value

    hostValue = QtCore.Property(float, _get_value, notify=hostValueChanged)

    def _get_names(self):
        return self._node_names

    nodeNames = QtCore.Property("QVariantList", _get_names, notify=nodeNamesChanged)

    def _poll(self):
        value = cmds.getAttr(CUBE + ".translateX")
        if abs(value - self._host_value) > 1e-6:
            self._host_value = value
            self.hostValueChanged.emit()
        names = sorted(n for n in cmds.ls(assemblies=True) if n not in CAMERAS)
        if names != self._node_names:
            self._node_names = names
            self.nodeNamesChanged.emit()

    @QtCore.Slot(float)
    def setAmount(self, value):
        if abs(cmds.getAttr(CUBE + ".translateX") - value) > 1e-6:
            cmds.setAttr(CUBE + ".translateX", value)

    @QtCore.Slot(str, str)
    def createNode(self, name, kind):
        cmds.createNode("transform", name=name)

    @QtCore.Slot(str)
    def noteDrop(self, name):
        self.drops.append(name)


def _quick_widget(qml_file, imports, bridge):
    widget = QtQuickWidgets.QQuickWidget()
    if imports:
        widget.engine().addImportPath(imports)
    widget.setResizeMode(QtQuickWidgets.QQuickWidget.ResizeMode.SizeRootObjectToView)
    widget.rootContext().setContextProperty("bridge", bridge)
    widget.setSource(QtCore.QUrl.fromLocalFile(qml_file))
    widget.setMinimumSize(420, 620)
    return widget


def _maya_main_window():
    return wrapInstance(int(omui.MQtUtil.mainWindow()), QtWidgets.QWidget)


def _build_workspace():
    """Called by Maya as the ``uiScript`` of the workspace control (also on restore)."""
    state = __main__.qtpy_mcp_test_state
    state["calls"] = state.get("calls", 0) + 1
    try:
        holder = wrapInstance(int(omui.MQtUtil.findControl(WORKSPACE)), QtWidgets.QWidget)
        widget = _quick_widget(state["file"], state["imports"], state["bridge"])
        widget.setObjectName("qmlDemo_workspace")
        holder.layout().addWidget(widget)
        state["widget"] = widget
    except Exception:  # a uiScript error is otherwise invisible; the test reads it back
        import traceback

        state["error"] = traceback.format_exc()
        raise


def _close_leftovers():
    """Close every demo window a run that never cleaned up left behind."""
    for window in QtGui.QGuiApplication.allWindows():
        if window.objectName().startswith("qmlDemo_"):
            window.close()
            window.deleteLater()
    for widget in QtWidgets.QApplication.topLevelWidgets():
        if widget.objectName().startswith("qmlDemo_"):
            widget.close()
            widget.deleteLater()
    if cmds.workspaceControl(WORKSPACE, exists=True):
        cmds.deleteUI(WORKSPACE, control=True)
    __main__.qtpy_mcp_test_windows = {}


def open_demo(qml_file, imports, hosting):
    _close_leftovers()
    bridge = Bridge()
    kept = getattr(__main__, "qtpy_mcp_test_windows", {})
    if hosting == "workspace":
        __main__.qtpy_mcp_test_state = {"file": qml_file, "imports": imports, "bridge": bridge}
        __main__.qtpy_mcp_build_workspace = _build_workspace
        if cmds.workspaceControl(WORKSPACE, exists=True):
            cmds.deleteUI(WORKSPACE, control=True)
        # Maya remembers a control's name after it is deleted and then never calls the
        # uiScript of a new control with that name: drop the saved state first.
        if cmds.workspaceControlState(WORKSPACE, exists=True):
            cmds.workspaceControlState(WORKSPACE, remove=True)
        cmds.workspaceControl(
            WORKSPACE,
            label="QML Demo",
            retain=False,
            floating=True,
            initialWidth=430,
            initialHeight=640,
            # Called from Python, ``cmds`` runs the string as Python (a MEL ``python(...)``
            # wrapper is silently never run).
            uiScript=("import __main__; __main__.qtpy_mcp_build_workspace()"),
        )
        kept[hosting] = (__main__.qtpy_mcp_test_state, bridge)
    elif hosting == "widget":
        window = QtWidgets.QWidget(_maya_main_window(), QtCore.Qt.WindowType.Window)
        window.setWindowTitle("qmlDemo_widget")
        window.setObjectName("qmlDemo_widget")
        layout = QtWidgets.QVBoxLayout(window)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(_quick_widget(qml_file, imports, bridge))
        window.resize(420, 620)
        window.show()
        kept[hosting] = (window, bridge)
    else:
        window = QtQuick.QQuickView()
        if imports:
            window.engine().addImportPath(imports)
        window.setResizeMode(QtQuick.QQuickView.ResizeMode.SizeRootObjectToView)
        window.rootContext().setContextProperty("bridge", bridge)
        window.setSource(QtCore.QUrl.fromLocalFile(qml_file))
        window.setTitle("qmlDemo_view")
        window.setObjectName("qmlDemo_view")
        window.resize(420, 620)
        window.show()
        kept[hosting] = (window, bridge)
    __main__.qtpy_mcp_test_windows = kept


open_demo(QML_FILE, QML_IMPORTS, HOSTING)  # noqa: F821  (set by the test before this file runs)
