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


def _counting_button(label: QtWidgets.QLabel) -> QtWidgets.QPushButton:
    """Make a button that shows its click count in the label."""
    counter = {"value": 0}

    def on_click() -> None:
        counter["value"] += 1
        label.setText(f"Count: {counter['value']}")

    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    button = QtWidgets.QPushButton("Increment")
    button.setObjectName("IncrementButton")
    button.clicked.connect(on_click)

    return button


def _counter_column(central: QtWidgets.QWidget) -> QtWidgets.QVBoxLayout:
    """Give the central widget a column with the label and button."""
    layout = QtWidgets.QVBoxLayout(central)

    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    label = QtWidgets.QLabel("Count: 0")
    label.setObjectName("CounterLabel")
    layout.addWidget(label)

    button = _counting_button(label)
    layout.addWidget(button)

    return layout


def _fill_window(central: QtWidgets.QWidget) -> None:
    """Stack the counter label, button and name field."""
    layout = _counter_column(central)

    edit = QtWidgets.QLineEdit()
    edit.setObjectName("NameEdit")
    layout.addWidget(edit)


def _build_window() -> QtWidgets.QMainWindow:
    """Build the counter label, button and name field window."""
    win = QtWidgets.QMainWindow()
    win.setWindowTitle("client-test-app")
    win.resize(400, 300)

    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    central = QtWidgets.QWidget()
    win.setCentralWidget(central)
    _fill_window(central)

    return win


def main() -> int:
    """Show the client test window and run the event loop."""
    app = QtWidgets.QApplication([*sys.argv[:1], "-platform", "offscreen"])
    win = _build_window()

    win.show()

    return int(app.exec() if hasattr(app, "exec") else app.exec_())


if __name__ == "__main__":
    sys.exit(main())
