"""A small but real widget application, run as its own process by ``tests/real``.

It is deliberately ordinary Qt code (menus, item views, dialogs, settings, a timer, a
blocking handler, a handler that kills the process) and knows nothing about MCP except for
one ``install()`` call. Run with ``--pid-file`` so the harness learns the real pid.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

from Qt import QtCore, QtGui, QtWidgets

from qtpy_mcp.probe import install
from qtpy_mcp.probe._qt import scoped

TITLE = "Real App - Inventory"


class RealWindow(QtWidgets.QMainWindow):
    """Main window holding one of each widget the tools act on."""

    dialog_button: QtWidgets.QPushButton
    block_button: QtWidgets.QPushButton
    die_button: QtWidgets.QPushButton
    open_button: QtWidgets.QPushButton
    items: QtWidgets.QListWidget
    table: QtWidgets.QTableWidget
    tree: QtWidgets.QTreeWidget
    notes: QtWidgets.QTextEdit
    tabs: QtWidgets.QTabWidget
    view: QtWidgets.QGraphicsView
    name_edit: QtWidgets.QLineEdit
    secret_edit: QtWidgets.QLineEdit
    counter: QtWidgets.QLabel
    increment: QtWidgets.QPushButton
    agree: QtWidgets.QCheckBox
    combo: QtWidgets.QComboBox
    spin: QtWidgets.QSpinBox
    slider: QtWidgets.QSlider
    status: QtWidgets.QLabel
    tick_label: QtWidgets.QLabel
    reset_action: QtGui.QAction

    def __init__(self, block_seconds: float) -> None:
        """Build the window and start its tick timer."""
        super().__init__()
        self.setObjectName("mainWindow")
        self.setWindowTitle(TITLE)
        self._block_seconds = block_seconds
        self._count = 0
        self._ticks = 0
        self._qt = scoped(QtCore.Qt)

        # NOTE: test fixture widget; a tooltip would change what the tools under test see.
        central = QtWidgets.QWidget()
        central.setObjectName("central")
        self.setCentralWidget(central)
        grid = QtWidgets.QGridLayout(central)

        _build_inputs(self)

        _build_views(self)

        _build_buttons(self)

        _fill_grid(self, grid)

        _build_menus(self)

        _build_chrome(self)

    def reset_counter(self) -> None:
        """Set the click counter back to zero."""
        self._count = 0
        self.counter.setText("Count: 0")

    def _bump(self) -> None:
        self._count += 1
        self.counter.setText(f"Count: {self._count}")

    def _tick(self) -> None:
        self._ticks += 1
        self.tick_label.setText(f"tick {self._ticks}")

    def _open_modal(self) -> None:
        result = _ask_confirmation(self)
        ok = result == QtWidgets.QMessageBox.StandardButton.Ok
        self.status.setText("confirmed" if ok else "cancelled")

    def _block(self) -> None:
        self.status.setText("blocking")
        time.sleep(self._block_seconds)  # a hung GUI thread, as a slow handler would cause
        self.status.setText("unblocked")

    def _die(self) -> None:
        os._exit(7)  # no cleanup, no unregister: a crash

    def _open_file(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Open")
        self.status.setText(f"opened {Path(path).name}" if path else "no file")


def _fill_grid(window: RealWindow, grid: QtWidgets.QGridLayout) -> None:
    """Lay the window's controls out in two columns."""
    widgets: list[QtWidgets.QWidget] = [
        window.name_edit,
        window.secret_edit,
        window.counter,
        window.increment,
        window.agree,
        window.combo,
        window.spin,
        window.slider,
        window.status,
        window.tick_label,
        window.items,
        window.table,
        window.tree,
        window.tabs,
        window.view,
        window.dialog_button,
        window.block_button,
        window.die_button,
        window.open_button,
    ]

    for i, w in enumerate(widgets):
        grid.addWidget(w, i // 2, i % 2)


def _ask_confirmation(parent: QtWidgets.QWidget) -> object:
    """Show the modal confirm box and return the button that closed it."""
    box = QtWidgets.QMessageBox(parent)
    box.setObjectName("confirmBox")
    # macOS shows QMessageBox as a native alert, which the probe cannot see or drive
    # (it is not a Qt widget). Ask for the widget dialog so this test is about the
    # probe, and list the native case as a known limit in docs/VERIFIED.md.
    box.setOption(QtWidgets.QMessageBox.Option.DontUseNativeDialog, True)
    box.setWindowTitle("Confirm")
    box.setText("Really do it?")
    box.setStandardButtons(
        QtWidgets.QMessageBox.StandardButton.Ok | QtWidgets.QMessageBox.StandardButton.Cancel
    )

    return box.exec() if hasattr(box, "exec") else box.exec_()


def _build_buttons(window: RealWindow) -> None:
    """Create the dialog, block, exit and open-file buttons."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    window.dialog_button = QtWidgets.QPushButton("Open modal dialog")
    window.dialog_button.setObjectName("modalButton")
    window.dialog_button.clicked.connect(window._open_modal)
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    window.block_button = QtWidgets.QPushButton("Block GUI thread")
    window.block_button.setObjectName("blockButton")
    window.block_button.clicked.connect(window._block)
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    window.die_button = QtWidgets.QPushButton("Exit abruptly")
    window.die_button.setObjectName("dieButton")
    window.die_button.clicked.connect(window._die)
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    window.open_button = QtWidgets.QPushButton("Open file...")
    window.open_button.setObjectName("openFileButton")
    window.open_button.clicked.connect(window._open_file)


def _build_views(window: RealWindow) -> None:
    """Create the list, table, tree, tabs and graphics view."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    window.items = QtWidgets.QListWidget()
    window.items.setObjectName("itemList")
    window.items.addItems(["alpha", "beta", "gamma"])
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    window.table = QtWidgets.QTableWidget(3, 2)
    window.table.setObjectName("dataTable")
    window.table.setHorizontalHeaderLabels(["Part", "Qty"])

    for row, (part, qty) in enumerate([("bolt", "10"), ("nut", "20"), ("washer", "30")]):
        window.table.setItem(row, 0, QtWidgets.QTableWidgetItem(part))
        window.table.setItem(row, 1, QtWidgets.QTableWidgetItem(qty))

    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    window.tree = QtWidgets.QTreeWidget()
    window.tree.setObjectName("partTree")
    window.tree.setHeaderLabels(["Group"])
    top = QtWidgets.QTreeWidgetItem(window.tree, ["Hardware"])
    QtWidgets.QTreeWidgetItem(top, ["Fasteners"])
    window.tree.expandAll()
    window.notes = QtWidgets.QTextEdit()
    window.notes.setObjectName("notesEdit")
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    window.tabs = QtWidgets.QTabWidget()
    window.tabs.setObjectName("mainTabs")
    window.tabs.addTab(window.notes, "Notes")
    window.tabs.addTab(QtWidgets.QLabel("Help text"), "Help")

    scene = QtWidgets.QGraphicsScene(window)
    scene.addRect(0, 0, 80, 40)
    scene.addEllipse(100, 0, 40, 40)
    window.view = QtWidgets.QGraphicsView(scene)
    window.view.setObjectName("sceneView")
    window.view.setFixedHeight(90)


def _build_inputs(window: RealWindow) -> None:
    """Create the input controls and status labels."""
    window.name_edit = QtWidgets.QLineEdit()
    window.name_edit.setObjectName("nameEdit")
    window.name_edit.setPlaceholderText("Item name")
    window.secret_edit = QtWidgets.QLineEdit()
    window.secret_edit.setObjectName("secretEdit")
    window.secret_edit.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    window.counter = QtWidgets.QLabel("Count: 0")
    window.counter.setObjectName("counterLabel")
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    window.increment = QtWidgets.QPushButton("Increment")
    window.increment.setObjectName("incrementButton")
    window.increment.clicked.connect(window._bump)
    window.agree = QtWidgets.QCheckBox("I agree")
    window.agree.setObjectName("agreeCheck")
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    window.combo = QtWidgets.QComboBox()
    window.combo.setObjectName("colorCombo")
    window.combo.addItems(["red", "green", "blue"])
    window.spin = QtWidgets.QSpinBox()
    window.spin.setObjectName("qtySpin")
    window.spin.setRange(0, 100)
    window.slider = QtWidgets.QSlider(window._qt.Orientation.Horizontal)
    window.slider.setObjectName("levelSlider")
    window.slider.setRange(0, 10)
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    window.status = QtWidgets.QLabel("idle")
    window.status.setObjectName("statusLabel")
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    window.tick_label = QtWidgets.QLabel("tick 0")
    window.tick_label.setObjectName("tickLabel")


def _build_chrome(window: RealWindow) -> None:
    """Create the toolbar, inspector dock and tick timer."""
    toolbar = window.addToolBar("Main")
    toolbar.setObjectName("mainToolbar")
    toolbar.addAction("Bump").triggered.connect(window._bump)

    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    dock = QtWidgets.QDockWidget("Inspector", window)
    dock.setObjectName("inspectorDock")
    dock.setWidget(QtWidgets.QLabel("dock body"))
    window.addDockWidget(window._qt.DockWidgetArea.RightDockWidgetArea, dock)

    timer = QtCore.QTimer(window)
    timer.timeout.connect(window._tick)
    timer.start(100)


def _build_menus(window: RealWindow) -> None:
    """Create the File and Edit menus."""
    file_menu = window.menuBar().addMenu("&File")
    window.reset_action = file_menu.addAction("Reset counter")
    window.reset_action.setObjectName("resetAction")
    window.reset_action.triggered.connect(window.reset_counter)
    window.menuBar().addMenu("&Edit").addAction("Clear name").triggered.connect(
        window.name_edit.clear
    )


def _parse_args() -> argparse.Namespace:
    """Read the app's command line."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--pid-file", required=True)
    parser.add_argument("--name", default="realapp")
    parser.add_argument("--block-seconds", type=float, default=4.0)

    return parser.parse_args()


def main() -> int:
    """Run the widget app and record its pid."""
    args = _parse_args()

    app = QtWidgets.QApplication(sys.argv[:1])
    app.setApplicationName("qtpy-mcp-real-app")
    app.setOrganizationName("qtpy-mcp-real")
    QtGui.QGuiApplication.setApplicationDisplayName(TITLE)
    window = RealWindow(args.block_seconds)
    window.resize(900, 700)
    window.show()
    Path(args.pid_file).write_text(str(os.getpid()), encoding="utf-8")
    install(name=args.name)

    return int(app.exec() if hasattr(app, "exec") else app.exec_())


if __name__ == "__main__":
    raise SystemExit(main())
