"""Minimal Qt.py app for testing: representative widget hierarchy."""

from __future__ import annotations

import sys

from qtpy_mcp.probe._qt import QtCore as _QtCore
from qtpy_mcp.probe._qt import scoped

Qt = scoped(_QtCore.Qt)
QThread = _QtCore.QThread
from qtpy_mcp.probe._qt import QtWidgets as _QtWidgets

QApplication = _QtWidgets.QApplication
QFrame = _QtWidgets.QFrame
QGraphicsEllipseItem = _QtWidgets.QGraphicsEllipseItem
QGraphicsRectItem = _QtWidgets.QGraphicsRectItem
QGraphicsScene = _QtWidgets.QGraphicsScene
QGraphicsTextItem = _QtWidgets.QGraphicsTextItem
QGraphicsView = _QtWidgets.QGraphicsView
QHBoxLayout = _QtWidgets.QHBoxLayout
QLabel = _QtWidgets.QLabel
QLineEdit = _QtWidgets.QLineEdit
QMainWindow = _QtWidgets.QMainWindow
QPushButton = _QtWidgets.QPushButton
QSplitter = _QtWidgets.QSplitter
QTabWidget = _QtWidgets.QTabWidget
QTextEdit = _QtWidgets.QTextEdit
QTreeWidget = _QtWidgets.QTreeWidget
QTreeWidgetItem = _QtWidgets.QTreeWidgetItem
QVBoxLayout = _QtWidgets.QVBoxLayout
QWidget = _QtWidgets.QWidget

OFFSCREEN_ARGS = ["-platform", "offscreen"]


def _project_tree() -> QTreeWidget:
    """Build the project explorer tree."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    tree = QTreeWidget()
    tree.setObjectName("ProjectExplorer")
    tree.setHeaderLabels(["Name"])
    wells = QTreeWidgetItem(tree, ["Wells"])
    QTreeWidgetItem(wells, ["SGS-1"])
    QTreeWidgetItem(wells, ["SGS-3"])
    volumes = QTreeWidgetItem(tree, ["Volumes"])
    QTreeWidgetItem(volumes, ["Seismic-A"])
    tree.expandAll()

    return tree


def _graphics_view() -> QGraphicsView:
    """Build a graphics view with three items."""
    gview = QGraphicsView()
    gview.setObjectName("TestGraphicsView")
    scene = QGraphicsScene(gview)  # parent to gview to prevent GC
    scene.setObjectName("TestScene")
    scene.addItem(QGraphicsRectItem(0, 0, 100, 50))
    scene.addItem(QGraphicsEllipseItem(120, 0, 80, 80))
    text_item = QGraphicsTextItem("Hello")
    text_item.setPos(0, 60)
    scene.addItem(text_item)
    gview.setScene(scene)

    return gview


def _no_layout_container() -> QWidget:
    """Build a layout-less widget with two overlapping labels."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    no_layout_container = QWidget()
    no_layout_container.setObjectName("NoLayoutContainer")
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    child_a = QLabel("ChildA", no_layout_container)
    child_a.setObjectName("ChildA")
    child_a.setGeometry(0, 0, 50, 20)
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    child_b = QLabel("ChildB", no_layout_container)
    child_b.setObjectName("ChildB")
    child_b.setGeometry(0, 0, 50, 20)  # overlaps with ChildA

    return no_layout_container


def _move_last_to_front(layout: QVBoxLayout) -> None:
    """Move the layout's last widget to the first position."""
    taken = layout.takeAt(layout.count() - 1)
    moved_widget = taken.widget() if taken is not None else None

    if moved_widget is not None:
        layout.insertWidget(0, moved_widget)


def _left_panel() -> QFrame:
    """Build the left panel holding the project tree."""
    left = QFrame()
    left.setObjectName("LeftPanel")
    left_layout = QVBoxLayout()
    left.setLayout(left_layout)

    tree = _project_tree()
    left_layout.addWidget(tree)

    return left


def build_sample_app(app: QApplication, rearranged: bool = False) -> QMainWindow:
    """Build a representative widget hierarchy for testing.

    ``rearranged=True`` builds the same widgets (same objectNames, same text) in a different
    arrangement: the panels swap sides and the right panel is built in a different order and
    nested one level deeper. Used to prove locators survive a UI change that moves widgets.
    """
    win = QMainWindow()
    win.setObjectName("MainWindow")
    win.resize(800, 600)

    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    central = QWidget()
    central.setObjectName("CentralWidget")
    win.setCentralWidget(central)

    root_layout = QHBoxLayout()
    central.setLayout(root_layout)

    # --- Left panel: tree widget ---
    left = _left_panel()

    # --- Right panel: form + graphics view ---
    right = QFrame()
    right.setObjectName("RightPanel")
    right_layout = QVBoxLayout()
    right.setLayout(right_layout)

    right_layout.addWidget(QLabel("Property Inspector"))

    edit = QLineEdit()
    edit.setObjectName("SearchField")
    edit.setPlaceholderText("Search...")
    right_layout.addWidget(edit)

    # Counter label (updated by button click)
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    counter_label = QLabel("Count: 0")
    counter_label.setObjectName("CounterLabel")
    right_layout.addWidget(counter_label)

    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    btn = QPushButton("Increment")
    btn.setObjectName("IncrementButton")
    # Connect: clicking button increments the counter label
    _counter = {"value": 0}

    def _on_click() -> None:
        _counter["value"] += 1
        counter_label.setText(f"Count: {_counter['value']}")

    btn.clicked.connect(_on_click)
    right_layout.addWidget(btn)

    # Tab widget
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    tabs = QTabWidget()
    tabs.setObjectName("TestTabWidget")
    tabs.addTab(QTextEdit("Editor content"), "Editor")
    tabs.addTab(QTextEdit("Console output"), "Console")
    tabs.addTab(QLabel("Help text"), "Help")
    tabs.setCurrentIndex(0)
    right_layout.addWidget(tabs)

    # Graphics view with scene
    gview = _graphics_view()
    right_layout.addWidget(gview)

    # Layout-less container (for layout inspector testing)
    no_layout_container = _no_layout_container()
    right_layout.addWidget(no_layout_container)

    # QThread worker (for thread inspector testing)
    worker_thread = QThread(win)
    worker_thread.setObjectName("WorkerThread")

    # Splitter
    splitter = QSplitter(Qt.Orientation.Horizontal)
    splitter.setObjectName("MainSplitter")

    if rearranged:
        wrapper = QFrame()
        wrapper.setObjectName("RightWrapper")
        wrapper_layout = QVBoxLayout()
        wrapper.setLayout(wrapper_layout)
        wrapper_layout.addWidget(QLabel("Moved"))
        wrapper_layout.addWidget(right)
        _move_last_to_front(right_layout)

        splitter.addWidget(wrapper)
        splitter.addWidget(left)
    else:
        splitter.addWidget(left)
        splitter.addWidget(right)

    root_layout.addWidget(splitter)

    return win


def create_app(rearranged: bool = False) -> tuple[QApplication, QMainWindow]:
    """Create app + sample window. Caller must call app.processEvents()."""
    args = sys.argv[:] + OFFSCREEN_ARGS
    app = QApplication(args)
    win = build_sample_app(app, rearranged=rearranged)
    win.show()
    app.processEvents()

    return app, win


if __name__ == "__main__":
    # ``--serve`` keeps the window open so a probe can drive it (tests/test_codegen_replay.py);
    # ``--rearranged`` builds the moved-widgets variant.
    serve = "--serve" in sys.argv
    moved = "--rearranged" in sys.argv
    sys.argv = [a for a in sys.argv if a not in ("--serve", "--rearranged")]
    app, win = create_app(rearranged=moved)
    print("Sample app created. Window visible:", win.isVisible())

    if serve:
        win.setWindowTitle("qtpy-mcp sample app")
        sys.exit(int(app.exec() if hasattr(app, "exec") else app.exec_()))

    sys.exit(0)
