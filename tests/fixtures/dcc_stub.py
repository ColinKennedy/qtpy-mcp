"""A stand-in for a DCC: its own process, QApplication, titled window and docked widget.

Run as a script by ``tests/test_multiprocess.py``. Needs a Qt binding (Qt.py), nothing
else. The dock's background colour identifies which process a screenshot came from, and a
timer keeps changing it so that GIF recordings have distinct frames.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from Qt import QtCore, QtWidgets

from qtpy_mcp.probe import install
from qtpy_mcp.probe._qt import scoped
from tests.fixtures import fake_hosts


def _parse_args() -> argparse.Namespace:
    """Read the stub's command line."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", required=True)
    parser.add_argument("--title", required=True)
    parser.add_argument("--dock", default="Foo bar")
    parser.add_argument("--color", required=True, help="dock background, #rrggbb")
    parser.add_argument("--alt-color", required=True)
    parser.add_argument("--pid-file", required=True, help="written with this process's real pid")
    parser.add_argument("--fake-host", help="register fake hou/bpy/maya/nuke modules")

    return parser.parse_args()


def _show_window(args: argparse.Namespace) -> tuple[QtWidgets.QMainWindow, QtWidgets.QLabel]:
    """Show the stub window and return it with its dock body."""
    window = QtWidgets.QMainWindow()
    window.setWindowTitle(args.title)
    window.resize(480, 320)
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    central = QtWidgets.QLabel("central")
    window.setCentralWidget(central)

    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    dock = QtWidgets.QDockWidget(args.dock, window)
    dock.setObjectName("fooDock")
    body = QtWidgets.QLabel("")
    body.setMinimumSize(160, 100)
    body.setToolTip(f"Panel owned by {args.name}")
    dock.setWidget(body)
    window.addDockWidget(scoped(QtCore.Qt).DockWidgetArea.RightDockWidgetArea, dock)
    window.show()

    return window, body


def main() -> int:
    """Run a stand-in DCC window that registers a probe."""
    args = _parse_args()

    if args.fake_host:
        fake_hosts.install(args.fake_host)

    app = QtWidgets.QApplication([*sys.argv[:1], "-platform", "offscreen"])
    app.setApplicationName(args.name)

    _window, body = _show_window(args)

    state = {"tick": 0}

    def paint() -> None:
        # Alternate in an irregular pattern so a recorder sampling at a fixed rate cannot
        # stay in step with it and see one colour only.
        state["tick"] += 1
        flip = bin(state["tick"]).count("1") % 2 == 1
        colour = args.alt_color if flip else args.color
        body.setStyleSheet(f"background-color: {colour};")

    paint()
    timer = QtCore.QTimer()
    timer.timeout.connect(paint)
    timer.start(40)

    # On Windows a venv python.exe is a launcher, so the parent's Popen.pid is not ours.
    Path(args.pid_file).write_text(str(os.getpid()), encoding="utf-8")
    install(name=args.name)

    return int(app.exec() if hasattr(app, "exec") else app.exec_())


if __name__ == "__main__":
    raise SystemExit(main())
