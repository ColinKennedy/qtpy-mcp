"""Build a PySide6 window of event-recording widgets inside Maya (run via ``run_script``).

Everything the widgets receive lands in ``__main__.qtmcp_in`` so a test checks effects by value.
"""

import maya.OpenMayaUI as omui
from PySide6 import QtCore, QtGui, QtWidgets
from shiboken6 import wrapInstance

import __main__

state = {
    "events": [],
    "drops": [],
    "shortcut": 0,
    "slider": 0,
    "enter": 0,
    "list_order": [],
    "wheel": 0,
    "ime": [],
}
__main__.qtmcp_in = state

for old in QtWidgets.QApplication.topLevelWidgets():
    if old.objectName() == "qtmcpInputWin":
        old.close()
        old.deleteLater()


class Recorder(QtWidgets.QPushButton):
    def __init__(self):
        super().__init__("recorder")
        self.setObjectName("qtmcpRecorder")
        self.setMouseTracking(True)
        self.setFixedSize(200, 60)
        self.setToolTip("recorder tooltip")

    def _log(self, kind, e):
        state["events"].append(
            (
                kind,
                e.button().name if hasattr(e.button(), "name") else str(e.button()),
                int(e.modifiers().value) if hasattr(e.modifiers(), "value") else int(e.modifiers()),
                e.position().toPoint().x(),
                e.position().toPoint().y(),
            )
        )

    def mousePressEvent(self, e):
        self._log("press", e)

    def mouseReleaseEvent(self, e):
        self._log("release", e)

    def mouseDoubleClickEvent(self, e):
        self._log("double", e)

    def mouseMoveEvent(self, e):
        self._log("move", e)

    def enterEvent(self, e):
        state["events"].append(("enter",))

    def contextMenuEvent(self, e):
        state["events"].append(("context",))
        menu = QtWidgets.QMenu(self)
        menu.setObjectName("qtmcpRecorderMenu")
        act = menu.addAction("Alpha action")
        act.triggered.connect(lambda: state["events"].append(("menu", "alpha")))
        menu.popup(e.globalPos())


class DropBox(QtWidgets.QLabel):
    def __init__(self):
        super().__init__("drop here")
        self.setObjectName("qtmcpDrop")
        self.setAcceptDrops(True)
        self.setFixedSize(200, 60)
        self.setFrameShape(QtWidgets.QFrame.Box)

    def dragEnterEvent(self, e):
        e.acceptProposedAction()

    def dragMoveEvent(self, e):
        e.acceptProposedAction()

    def dropEvent(self, e):
        md = e.mimeData()
        state["drops"].append(
            {
                "urls": [u.toLocalFile() for u in md.urls()],
                "text": md.text() if md.hasText() else "",
            }
        )
        e.acceptProposedAction()


class Win(QtWidgets.QWidget):
    pass


parent = wrapInstance(int(omui.MQtUtil.mainWindow()), QtWidgets.QWidget)
win = Win(parent)
win.setObjectName("qtmcpInputWin")
win.setWindowFlag(QtCore.Qt.Window, True)
win.setWindowFlag(QtCore.Qt.WindowStaysOnTopHint, True)
win.setWindowTitle("qtmcp input")
lay = QtWidgets.QVBoxLayout(win)

rec = Recorder()
lay.addWidget(rec)

slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
slider.setObjectName("qtmcpHSlider")
slider.setRange(0, 100)
slider.setFixedWidth(300)
slider.valueChanged.connect(lambda v: state.__setitem__("slider", v))
lay.addWidget(slider)

lst = QtWidgets.QListWidget()
lst.setObjectName("qtmcpReorder")
lst.addItems(["one", "two", "three", "four"])
lst.setDragDropMode(QtWidgets.QAbstractItemView.InternalMove)
lst.setFixedHeight(110)
lay.addWidget(lst)
state["list_items"] = lambda: [lst.item(i).text() for i in range(lst.count())]

lay.addWidget(DropBox())

line = QtWidgets.QLineEdit()
line.setObjectName("qtmcpLine")
line.returnPressed.connect(lambda: state.__setitem__("enter", state["enter"] + 1))
lay.addWidget(line)
state["line"] = lambda: line.text()

scroll = QtWidgets.QScrollArea()
scroll.setObjectName("qtmcpScroll")
scroll.setFixedHeight(100)
inner = QtWidgets.QWidget()
il = QtWidgets.QVBoxLayout(inner)
for i in range(40):
    il.addWidget(QtWidgets.QLabel(f"row {i}"))
scroll.setWidget(inner)
lay.addWidget(scroll)
state["scroll"] = lambda: scroll.verticalScrollBar().value()
state["scroll_max"] = lambda: scroll.verticalScrollBar().maximum()

sc = QtGui.QShortcut(QtGui.QKeySequence("Ctrl+Shift+K"), win)
sc.setContext(QtCore.Qt.WindowShortcut)
sc.activated.connect(lambda: state.__setitem__("shortcut", state["shortcut"] + 1))

state["geom"] = lambda: (
    rec.mapToGlobal(rec.rect().center()).x(),
    rec.mapToGlobal(rec.rect().center()).y(),
    win.geometry().getRect(),
    rec.devicePixelRatioF(),
)
state["win"] = win
state["line_codes"] = lambda: [ord(c) for c in line.text()]
state["slider_value"] = lambda: slider.value()
state["slider_reset"] = lambda: slider.setValue(0)
state["handle_x"] = lambda: 8 + int((slider.width() - 16) * slider.value() / 100)
state["list_reset"] = lambda: (lst.clear(), lst.addItems(["one", "two", "three", "four"]))
win.show()
win.move(200, 200)
win.raise_()
win.activateWindow()
