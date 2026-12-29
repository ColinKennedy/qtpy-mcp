"""A plain Qt app for the launch tests.

A plain Qt app with NO qtpy-mcp import and no call to install() — used by
tests/test_client.py and tests/test_pytest_plugin.py to prove ``qtpy_mcp.client`` and the
``qtpy_mcp_launch`` pytest fixture can launch and drive a real, separate process that needs
no code change at all: only ``QTPY_MCP_PROBE=1`` (set by
``qtpy_mcp.client.launcher.launch_and_wait``) plus the ``qtpy_mcp_probe.pth`` file a normal
``pip install qtpy-mcp`` places in site-packages (see ``qtpy_mcp.probe._auto_hook``).
"""

from __future__ import annotations

import sys

from Qt import QtWidgets


def main() -> int:
    """Show the client test window and run the event loop."""
    app = QtWidgets.QApplication([*sys.argv[:1], "-platform", "offscreen"])
    win = QtWidgets.QMainWindow()
    win.setWindowTitle("client-test-app")
    win.resize(400, 300)

    central = QtWidgets.QWidget()
    win.setCentralWidget(central)
    layout = QtWidgets.QVBoxLayout(central)

    label = QtWidgets.QLabel("Count: 0")
    label.setObjectName("CounterLabel")
    layout.addWidget(label)

    counter = {"value": 0}

    def on_click() -> None:
        counter["value"] += 1
        label.setText(f"Count: {counter['value']}")

    button = QtWidgets.QPushButton("Increment")
    button.setObjectName("IncrementButton")
    button.clicked.connect(on_click)
    layout.addWidget(button)

    edit = QtWidgets.QLineEdit()
    edit.setObjectName("NameEdit")
    layout.addWidget(edit)

    win.show()

    return int(app.exec() if hasattr(app, "exec") else app.exec_())


if __name__ == "__main__":
    sys.exit(main())
