"""TEST FIXTURE ONLY. Never copy this into a real Houdini setup or commit it to a project.

The supported way to drive Houdini is ``qt_attach`` on a running Houdini: it injects the probe
in memory and leaves nothing behind. This script exists only to test the "start-up script"
route (tests/houdini/test_launch_paths.py).

Houdini start-up script: turn the probe on without installing qtpy-mcp into Houdini.

``QTPY_MCP_SRC`` names the folder that holds the ``qtpy_mcp`` package (a checkout's ``src``).
The probe needs a running ``QApplication``, which may not exist yet when this runs, so the
install is retried from Houdini's event loop until it succeeds.
"""

import os
import sys

import hou

_source = os.environ["QTPY_MCP_SRC"]

if _source not in sys.path:
    sys.path.insert(0, _source)


def _install_probe():

    # NOTE: Qt is optional; this module must load without it.
    from qtpy_mcp.probe import install

    if install(name="houdini-startup") is not None:
        hou.ui.removeEventLoopCallback(_install_probe)


# Uses, or must run after, a definition above it, so it cannot move up.
hou.ui.addEventLoopCallback(_install_probe)  # colint: ignore[STY-004]
