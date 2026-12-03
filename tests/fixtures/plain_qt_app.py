"""A plain Qt app with NO qtpy-mcp import and no call to install() — proves qt_launch needs
no code change in the target: only QTPY_MCP_PROBE=1 (set by the launcher) plus the
``qtpy_mcp_probe.pth`` file that a normal ``pip install qtpy-mcp`` places in site-packages.
"""

from __future__ import annotations

import sys

from Qt import QtWidgets


def main() -> int:
    app = QtWidgets.QApplication([*sys.argv[:1], "-platform", "offscreen"])
    win = QtWidgets.QMainWindow()
    win.setWindowTitle("plain-qt-app")
    win.show()
    return int(app.exec() if hasattr(app, "exec") else app.exec_())


if __name__ == "__main__":
    sys.exit(main())
