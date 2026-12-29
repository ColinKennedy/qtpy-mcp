"""A Qt app that ignores quit requests, and prints a line.

Used to prove ``qt_close`` leaves a stuck app alone and ``force=True`` terminates it.
No qtpy-mcp import: only ``QTPY_MCP_PROBE=1`` and the ``.pth`` hook are needed.
"""

from __future__ import annotations

import sys

from Qt import QtWidgets


def main() -> int:
    # Ignore QApplication.quit(), like an app stuck in a prompt that never lets go.
    """Run an app that ignores requests to quit."""
    QtWidgets.QApplication.quit = staticmethod(lambda: None)  # type: ignore[method-assign]
    app = QtWidgets.QApplication([*sys.argv[:1], "-platform", "offscreen"])
    app.setQuitOnLastWindowClosed(False)
    win = QtWidgets.QMainWindow()
    win.setWindowTitle("stubborn-app")
    win.show()
    print("stubborn-app ready", flush=True)

    return int(app.exec() if hasattr(app, "exec") else app.exec_())


if __name__ == "__main__":
    sys.exit(main())
