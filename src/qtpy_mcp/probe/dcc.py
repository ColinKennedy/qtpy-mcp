"""Host helpers for Houdini, Blender, Maya and Nuke.

UNTESTED AGAINST REAL DCCs. These were written from each host's documented Python API
and exercised only against fake modules (``tests/test_dcc.py``). Host modules are
looked up lazily and only when already loaded, so this file imports fine anywhere.

Meaning of ``command`` per host:
    houdini  an hscript command (``hou.hscript``)
    maya     a MEL command (``maya.mel.eval``)
    nuke     a Tcl command (``nuke.tcl``)
    blender  a ``bpy.ops`` operator such as ``mesh.primitive_cube_add`` (``kwargs`` allowed)
"""

from __future__ import annotations

import sys
from typing import Any

_HOST_MODULES = {"houdini": "hou", "blender": "bpy", "maya": "maya.cmds", "nuke": "nuke"}


def detect_host() -> str | None:
    for host, module in _HOST_MODULES.items():
        if module.split(".")[0] in sys.modules:
            return host
    return None


def _resolve(host: str | None) -> str:
    chosen = host or detect_host()
    if chosen is None:
        raise ValueError("No supported host found (houdini, blender, maya, nuke)")
    if chosen not in _HOST_MODULES:
        raise ValueError(f"Unknown host {chosen!r}; use one of {sorted(_HOST_MODULES)}")
    if _HOST_MODULES[chosen].split(".")[0] not in sys.modules:
        raise ValueError(f"Host {chosen!r} is not running in this process")
    return chosen


def host_info() -> dict[str, Any]:
    return {"host": detect_host()}


def run_command(
    command: str, host: str | None = None, kwargs: dict[str, Any] | None = None
) -> dict[str, Any]:
    chosen = _resolve(host)
    if chosen == "houdini":
        import hou  # type: ignore[import-not-found]

        out, err = hou.hscript(command)
        return {"host": chosen, "output": out, "error": err}
    if chosen == "maya":
        import maya.mel as mel  # type: ignore[import-not-found]

        return {"host": chosen, "output": str(mel.eval(command))}
    if chosen == "nuke":
        import nuke  # type: ignore[import-not-found]

        return {"host": chosen, "output": str(nuke.tcl(command))}
    import bpy  # type: ignore[import-not-found]

    op: Any = bpy.ops
    for part in command.split("."):
        op = getattr(op, part)
    return {"host": chosen, "output": sorted(op(**(kwargs or {})))}


def read_selection(host: str | None = None) -> dict[str, Any]:
    chosen = _resolve(host)
    if chosen == "houdini":
        import hou  # type: ignore[import-not-found]

        items = [n.path() for n in hou.selectedNodes()]
    elif chosen == "maya":
        import maya.cmds as cmds  # type: ignore[import-not-found]

        items = list(cmds.ls(selection=True) or [])
    elif chosen == "nuke":
        import nuke  # type: ignore[import-not-found]

        items = [n.name() for n in nuke.selectedNodes()]
    else:
        import bpy  # type: ignore[import-not-found]

        items = [o.name for o in bpy.context.selected_objects]
    return {"host": chosen, "selection": items}


def open_panel(name: str, host: str | None = None) -> dict[str, Any]:
    """Open or show a panel by name.

    houdini: a ``hou.paneTabType`` member (``NetworkEditor``) in a floating pane.
    maya: an existing workspace control name, else a MEL command (``NodeEditorWindow``).
    nuke: an item of the Pane menu (``Node Graph``, ``Properties``).
    blender: an editor ``ui_type`` (``ShaderNodeTree``) applied to the first window area.
    """
    chosen = _resolve(host)
    if chosen == "houdini":
        import hou  # type: ignore[import-not-found]

        tab_type = getattr(hou.paneTabType, name, None)
        if tab_type is None:
            raise ValueError(f"Unknown hou.paneTabType {name!r}")
        hou.ui.curDesktop().createFloatingPaneTab(tab_type)
    elif chosen == "maya":
        import maya.cmds as cmds  # type: ignore[import-not-found]
        import maya.mel as mel  # type: ignore[import-not-found]

        if cmds.workspaceControl(name, exists=True):
            cmds.workspaceControl(name, edit=True, restore=True)
        else:
            mel.eval(name)
    elif chosen == "nuke":
        import nuke  # type: ignore[import-not-found]

        item = nuke.menu("Pane").findItem(name)
        if item is None:
            raise ValueError(f"No Pane menu item {name!r}")
        item.invoke()
    else:
        import bpy  # type: ignore[import-not-found]

        areas = bpy.context.screen.areas
        if not areas:
            raise ValueError("Blender has no areas to change")
        areas[0].ui_type = name
    return {"host": chosen, "opened": name}
