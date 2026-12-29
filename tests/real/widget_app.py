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
from typing import Any

from Qt import QtCore, QtGui, QtWidgets

from qtpy_mcp.probe import install
from qtpy_mcp.probe._qt import scoped

TITLE = "Real App - Inventory"


class RealWindow(QtWidgets.QMainWindow):
    """Main window holding one of each widget the tools act on."""

    def __init__(self, block_seconds: float) -> None:
        """Build the window and start its tick timer."""
        super().__init__()
        self.setObjectName("mainWindow")
        self.setWindowTitle(TITLE)
        self._block_seconds = block_seconds
        self._count = 0
        self._ticks = 0
        self._qt = scoped(QtCore.Qt)

        central = QtWidgets.QWidget()
        central.setObjectName("central")
        self.setCentralWidget(central)
        grid = QtWidgets.QGridLayout(central)

        self.name_edit = QtWidgets.QLineEdit()
        self.name_edit.setObjectName("nameEdit")
        self.name_edit.setPlaceholderText("Item name")
        self.secret_edit = QtWidgets.QLineEdit()
        self.secret_edit.setObjectName("secretEdit")
        self.secret_edit.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)
        self.counter = QtWidgets.QLabel("Count: 0")
        self.counter.setObjectName("counterLabel")
        self.increment = QtWidgets.QPushButton("Increment")
        self.increment.setObjectName("incrementButton")
        self.increment.clicked.connect(self._bump)
        self.agree = QtWidgets.QCheckBox("I agree")
        self.agree.setObjectName("agreeCheck")
        self.combo = QtWidgets.QComboBox()
        self.combo.setObjectName("colorCombo")
        self.combo.addItems(["red", "green", "blue"])
        self.spin = QtWidgets.QSpinBox()
        self.spin.setObjectName("qtySpin")
        self.spin.setRange(0, 100)
        self.slider = QtWidgets.QSlider(self._qt.Orientation.Horizontal)
        self.slider.setObjectName("levelSlider")
        self.slider.setRange(0, 10)
        self.status = QtWidgets.QLabel("idle")
        self.status.setObjectName("statusLabel")
        self.tick_label = QtWidgets.QLabel("tick 0")
        self.tick_label.setObjectName("tickLabel")

        self.items = QtWidgets.QListWidget()
        self.items.setObjectName("itemList")
        self.items.addItems(["alpha", "beta", "gamma"])
        self.table = QtWidgets.QTableWidget(3, 2)
        self.table.setObjectName("dataTable")
        self.table.setHorizontalHeaderLabels(["Part", "Qty"])

        for row, (part, qty) in enumerate([("bolt", "10"), ("nut", "20"), ("washer", "30")]):
            self.table.setItem(row, 0, QtWidgets.QTableWidgetItem(part))
            self.table.setItem(row, 1, QtWidgets.QTableWidgetItem(qty))

        self.tree = QtWidgets.QTreeWidget()
        self.tree.setObjectName("partTree")
        self.tree.setHeaderLabels(["Group"])
        top = QtWidgets.QTreeWidgetItem(self.tree, ["Hardware"])
        QtWidgets.QTreeWidgetItem(top, ["Fasteners"])
        self.tree.expandAll()
        self.notes = QtWidgets.QTextEdit()
        self.notes.setObjectName("notesEdit")
        self.tabs = QtWidgets.QTabWidget()
        self.tabs.setObjectName("mainTabs")
        self.tabs.addTab(self.notes, "Notes")
        self.tabs.addTab(QtWidgets.QLabel("Help text"), "Help")

        scene = QtWidgets.QGraphicsScene(self)
        scene.addRect(0, 0, 80, 40)
        scene.addEllipse(100, 0, 40, 40)
        self.view = QtWidgets.QGraphicsView(scene)
        self.view.setObjectName("sceneView")
        self.view.setFixedHeight(90)

        self.dialog_button = QtWidgets.QPushButton("Open modal dialog")
        self.dialog_button.setObjectName("modalButton")
        self.dialog_button.clicked.connect(self._open_modal)
        self.block_button = QtWidgets.QPushButton("Block GUI thread")
        self.block_button.setObjectName("blockButton")
        self.block_button.clicked.connect(self._block)
        self.die_button = QtWidgets.QPushButton("Exit abruptly")
        self.die_button.setObjectName("dieButton")
        self.die_button.clicked.connect(self._die)
        self.open_button = QtWidgets.QPushButton("Open file...")
        self.open_button.setObjectName("openFileButton")
        self.open_button.clicked.connect(self._open_file)

        widgets: list[Any] = [
            self.name_edit,
            self.secret_edit,
            self.counter,
            self.increment,
            self.agree,
            self.combo,
            self.spin,
            self.slider,
            self.status,
            self.tick_label,
            self.items,
            self.table,
            self.tree,
            self.tabs,
            self.view,
            self.dialog_button,
            self.block_button,
            self.die_button,
            self.open_button,
        ]

        for i, w in enumerate(widgets):
            grid.addWidget(w, i // 2, i % 2)

        file_menu = self.menuBar().addMenu("&File")
        self.reset_action = file_menu.addAction("Reset counter")
        self.reset_action.setObjectName("resetAction")
        self.reset_action.triggered.connect(self.reset_counter)
        self.menuBar().addMenu("&Edit").addAction("Clear name").triggered.connect(
            self.name_edit.clear
        )

        toolbar = self.addToolBar("Main")
        toolbar.setObjectName("mainToolbar")
        toolbar.addAction("Bump").triggered.connect(self._bump)

        dock = QtWidgets.QDockWidget("Inspector", self)
        dock.setObjectName("inspectorDock")
        dock.setWidget(QtWidgets.QLabel("dock body"))
        self.addDockWidget(self._qt.DockWidgetArea.RightDockWidgetArea, dock)

        timer = QtCore.QTimer(self)
        timer.timeout.connect(self._tick)
        timer.start(100)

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
        box = QtWidgets.QMessageBox(self)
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
        result = box.exec() if hasattr(box, "exec") else box.exec_()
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


def main() -> int:
    """Run the widget app and record its pid."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--pid-file", required=True)
    parser.add_argument("--name", default="realapp")
    parser.add_argument("--block-seconds", type=float, default=4.0)
    args = parser.parse_args()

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
