"""Run inside Maya (through ``qt_host``): close the QML demo(s) opened by ``qml_host.py``.

``HOSTING`` (set by the test) names the one to close; every open one when it is ``"all"``.
"""

import maya.cmds as cmds

import __main__

_kept = getattr(__main__, "qtpy_mcp_test_windows", {})
for _key in list(_kept):
    if HOSTING in ("all", _key):  # noqa: F821  (set by the test before this file runs)
        _holder, _bridge = _kept.pop(_key)
        if _key == "workspace":
            if cmds.workspaceControl("qmlDemoWorkspace", exists=True):
                cmds.deleteUI("qmlDemoWorkspace", control=True)
            _holder.clear()
        else:
            _holder.close()
            _holder.deleteLater()
        _bridge.deleteLater()
