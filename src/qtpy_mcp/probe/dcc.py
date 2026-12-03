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

import importlib
import sys
from typing import Any

_HOST_MODULES = {"houdini": "hou", "blender": "bpy", "maya": "maya.cmds", "nuke": "nuke"}


def _module(name: str) -> Any:
    """The host module if the process is that host, else None (never imports it cold)."""
    if name.split(".")[0] not in sys.modules:
        return None
    try:
        return importlib.import_module(name)
    except ImportError:
        return None


def detect_host() -> str | None:
    for host, module in _HOST_MODULES.items():
        if _module(module) is not None:
            return host
    return None


def _resolve(host: str | None) -> str:
    chosen = host or detect_host()
    if chosen is None:
        raise ValueError("No supported host found (houdini, blender, maya, nuke)")
    if chosen not in _HOST_MODULES:
        raise ValueError(f"Unknown host {chosen!r}; use one of {sorted(_HOST_MODULES)}")
    if _module(_HOST_MODULES[chosen]) is None:
        raise ValueError(f"Host {chosen!r} is not running in this process")
    return chosen


def host_info() -> dict[str, Any]:
    return {"host": detect_host()}


def run_command(
    command: str, host: str | None = None, kwargs: dict[str, Any] | None = None
) -> dict[str, Any]:
    chosen = _resolve(host)
    if chosen == "houdini":
        out, err = _module("hou").hscript(command)
        return {"host": chosen, "output": out, "error": err}
    if chosen == "maya":
        return {"host": chosen, "output": str(_module("maya.mel").eval(command))}
    if chosen == "nuke":
        return {"host": chosen, "output": str(_module("nuke").tcl(command))}
    op: Any = _module("bpy").ops
    for part in command.split("."):
        op = getattr(op, part)
    return {"host": chosen, "output": sorted(op(**(kwargs or {})))}


def read_selection(host: str | None = None) -> dict[str, Any]:
    chosen = _resolve(host)
    if chosen == "houdini":
        items = [n.path() for n in _module("hou").selectedNodes()]
    elif chosen == "maya":
        items = list(_module("maya.cmds").ls(selection=True) or [])
    elif chosen == "nuke":
        items = [n.name() for n in _module("nuke").selectedNodes()]
    else:
        items = [o.name for o in _module("bpy").context.selected_objects]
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
        hou = _module("hou")
        tab_type = getattr(hou.paneTabType, name, None)
        if tab_type is None:
            raise ValueError(f"Unknown hou.paneTabType {name!r}")
        hou.ui.curDesktop().createFloatingPaneTab(tab_type)
    elif chosen == "maya":
        cmds = _module("maya.cmds")
        if cmds.workspaceControl(name, exists=True):
            cmds.workspaceControl(name, edit=True, restore=True)
        else:
            _module("maya.mel").eval(name)
    elif chosen == "nuke":
        item = _module("nuke").menu("Pane").findItem(name)
        if item is None:
            raise ValueError(f"No Pane menu item {name!r}")
        item.invoke()
    else:
        areas = _module("bpy").context.screen.areas
        if not areas:
            raise ValueError("Blender has no areas to change")
        areas[0].ui_type = name
    return {"host": chosen, "opened": name}
