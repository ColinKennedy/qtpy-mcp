"""Run inside Nuke (through ``qt_host`` and Nuke's Tcl ``python -exec``): open the QML demo.

The test sets ``QML_FILE``, ``QML_IMPORTS`` and ``HOSTING`` before running this file.
``QML_IMPORTS`` is a QML import folder (an untouched Nuke ships none) and ``HOSTING`` says how
the QML lives in Nuke:

* ``"widget"``: a ``QQuickWidget`` as its own top-level window.
* ``"view"``: a ``QQuickView`` window.

Nothing here is specific to one Nuke version: the Qt binding is whichever the Nuke ships.
The Python objects are kept on ``__main__`` so they stay alive while the window is open.
"""

import time

import __main__
import nuke

try:
    from PySide6 import QtCore, QtQuick, QtQuickWidgets
except ImportError:
    from PySide2 import QtCore, QtQuick, QtQuickWidgets

NODE = "qml_demo"


class Bridge(QtCore.QObject):
    """The Python side of the QML app: it links the QML controls to the Nuke script."""

    hostValueChanged = QtCore.Signal()
    nodeNamesChanged = QtCore.Signal()

    def __init__(self, parent=None):
        """Create the demo node and start mirroring it into QML."""
        super().__init__(parent)
        self._node = _demo_node()
        self._host_value = 0.0
        self._node_names = []
        self.drops = []
        self.changes = []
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
        value = self._node["amount"].value()

        if abs(value - self._host_value) > 1e-6:
            self._host_value = value
            self.hostValueChanged.emit()

        names = sorted(n.name() for n in nuke.allNodes(group=nuke.root()))

        if not names and self._node_names:
            # Nuke answers an empty list now and then while it is busy; the demo scene always
            # has nodes, so an empty answer is never a real change (and would rebuild the list).
            return

        if names != self._node_names:
            self.changes.append((round(time.time() % 1000, 2), names))
            self._node_names = names
            self.nodeNamesChanged.emit()

    @QtCore.Slot(float)
    def setAmount(self, value):
        """Write the slider value to the node's knob."""
        knob = self._node["amount"]

        if abs(knob.value() - value) > 1e-6:
            knob.setValue(value)

    @QtCore.Slot(str, str)
    def createNode(self, name, kind):
        """Create a NoOp node with the given name."""
        with nuke.root():
            nuke.nodes.NoOp().setName(name)

    @QtCore.Slot(str)
    def noteDrop(self, name):
        """Record the name dropped onto the drop area."""
        self.drops.append(name)


def _demo_node():
    """The ``qml_demo`` node, created once (a NoOp with an ``amount`` knob), in the root.

    Nuke's current group differs inside a Qt callback (a timer, a slot): ``nuke.toNode`` finds
    nothing there. So the node is created inside ``with nuke.root()`` and the object is kept.
    """
    with nuke.root():
        node = nuke.toNode(NODE)

        if node is None:
            node = nuke.nodes.NoOp()
            node.setName(NODE)  # a ``name=`` keyword does not register the name for toNode
            knob = nuke.Double_Knob("amount", "amount")
            knob.setRange(0, 100)
            node.addKnob(knob)

    return node


def open_demo(qml_file, imports, hosting):
    """Host the demo QML in the requested kind of window."""
    _demo_node()
    bridge = Bridge()
    url = QtCore.QUrl.fromLocalFile(qml_file)

    if hosting == "widget":
        # NOTE: test fixture widget; a tooltip would change what the tools under test see.
        window = QtQuickWidgets.QQuickWidget()
        window.engine().addImportPath(imports)
        window.setResizeMode(QtQuickWidgets.QQuickWidget.ResizeMode.SizeRootObjectToView)
        window.rootContext().setContextProperty("bridge", bridge)
        window.setSource(url)
        window.resize(420, 620)
    else:
        window = QtQuick.QQuickView()
        window.engine().addImportPath(imports)
        window.setResizeMode(QtQuick.QQuickView.ResizeMode.SizeRootObjectToView)
        window.rootContext().setContextProperty("bridge", bridge)
        window.setSource(url)
        window.resize(420, 620)

    window.setObjectName("qmlDemo_" + hosting)
    window.show()
    kept = getattr(__main__, "qtpy_mcp_test_windows", {})
    kept[hosting] = (window, bridge)
    __main__.qtpy_mcp_test_windows = kept


# Uses, or must run after, a definition above it, so it cannot move up.
open_demo(QML_FILE, QML_IMPORTS, HOSTING)  # noqa: F821  (set by the test before this file runs)  # colint: ignore[STY-004]
