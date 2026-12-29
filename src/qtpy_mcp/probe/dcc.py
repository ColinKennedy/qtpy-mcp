"""Host helpers for Houdini, Blender, Maya and Nuke.

Verified against Houdini Apprentice 20.5 by the opt-in suite in ``tests/houdini``; NOT YET
VERIFIED AGAINST MAYA OR NUKE (docs/VERIFIED.md), which are exercised only against fake
modules (``tests/test_dcc.py``). Host modules are
looked up lazily and only when already loaded, so this file imports fine anywhere.

Meaning of ``command`` per host:
    houdini  an hscript command (``hou.hscript``)
    maya     a MEL command (``maya.mel.eval``)
    nuke     a Tcl command (``nuke.tcl``)
    blender  a ``bpy.ops`` operator such as ``mesh.primitive_cube_add`` (``kwargs`` allowed)
"""

from __future__ import annotations

import sys

from qtpy_mcp.json_types import JsonObject
from qtpy_mcp.reply_types import (
    HostCommandReply,
    HostInfoReply,
    HostOpenPanelReply,
    HostSelectionReply,
)
from qtpy_mcp.untyped import BlenderObject

_HOST_MODULES = {"houdini": "hou", "blender": "bpy", "maya": "maya.cmds", "nuke": "nuke"}


def _detect_host() -> str | None:
    for host, module in _HOST_MODULES.items():
        if module.split(".")[0] in sys.modules:
            return host

    return None


def _require_host(chosen: str | None) -> str:
    """Reject a host that is unknown or not running."""
    # An empty string is a value of its own here, not the same as None.
    if chosen is None:  # colint: ignore[API-006]
        raise ValueError("No supported host found (houdini, blender, maya, nuke)")

    if chosen not in _HOST_MODULES:
        raise ValueError(f"Unknown host {chosen!r}; use one of {sorted(_HOST_MODULES)}")

    if _HOST_MODULES[chosen].split(".")[0] not in sys.modules:
        raise ValueError(f"Host {chosen!r} is not running in this process")

    return chosen


def _resolve(host: str | None) -> str:
    chosen = host or _detect_host()

    return _require_host(chosen)


def _host_info() -> HostInfoReply:
    return {"host": _detect_host()}


def _run_hscript(chosen: str, command: str) -> HostCommandReply:
    """Run an HScript command in Houdini."""
    # NOTE: this module only exists inside the host application.
    import hou

    out, err = hou.hscript(command)

    return {"host": chosen, "output": out, "error": err}


def _blender_operator(command: str) -> BlenderObject:
    """Look up a dotted Blender operator name."""
    # NOTE: this module only exists inside the host application.
    import bpy  # type: ignore[import-not-found]

    op: BlenderObject = bpy.ops

    for part in command.split("."):
        if not hasattr(op, part):
            raise ValueError(f"Blender has no operator {command!r} (missing {part!r})")

        op = getattr(op, part)

    return op


def _run_command(
    command: str, host: str | None = None, kwargs: JsonObject | None = None
) -> HostCommandReply:
    chosen = _resolve(host)

    if chosen == "houdini":
        return _run_hscript(chosen, command)

    if chosen == "maya":
        # NOTE: this module only exists inside the host application.
        import maya.mel as mel  # type: ignore[import-not-found]

        return {"host": chosen, "output": str(mel.eval(command))}

    if chosen == "nuke":
        # NOTE: this module only exists inside the host application.
        import nuke  # type: ignore[import-not-found]

        return {"host": chosen, "output": str(nuke.tcl(command))}

    op = _blender_operator(command)

    return {"host": chosen, "output": sorted(op(**(kwargs or {})))}


def _read_selection(host: str | None = None) -> HostSelectionReply:
    chosen = _resolve(host)

    if chosen == "houdini":
        # NOTE: this module only exists inside the host application.
        import hou

        items = [n.path() for n in hou.selectedNodes()]
    elif chosen == "maya":
        # NOTE: this module only exists inside the host application.
        import maya.cmds as cmds  # type: ignore[import-not-found]

        items = list(cmds.ls(selection=True) or [])
    elif chosen == "nuke":
        # NOTE: this module only exists inside the host application.
        import nuke

        items = [n.name() for n in nuke.selectedNodes()]
    else:
        # NOTE: this module only exists inside the host application.
        import bpy

        items = [o.name for o in bpy.context.selected_objects]

    return {"host": chosen, "selection": items}


def _open_houdini_panel(name: str) -> None:
    """Open a floating Houdini pane of the named type."""
    # NOTE: this module only exists inside the host application.
    import hou

    if not hasattr(hou.paneTabType, name):
        raise ValueError(f"Unknown hou.paneTabType {name!r}")

    tab_type = getattr(hou.paneTabType, name)
    hou.ui.curDesktop().createFloatingPaneTab(tab_type)


def _open_maya_panel(name: str) -> None:
    """Restore a Maya workspace control, or run the MEL command."""
    # NOTE: this module only exists inside the host application.
    import maya.cmds as cmds
    import maya.mel as mel

    if cmds.workspaceControl(name, exists=True):
        cmds.workspaceControl(name, edit=True, restore=True)
    else:
        mel.eval(name)


def _require_menu_item(name: str, nuke: BlenderObject) -> BlenderObject:
    """Return a Nuke Pane menu item."""
    item: BlenderObject = nuke.menu("Pane").findItem(name)

    if item is None:
        raise ValueError(f"No Pane menu item {name!r}")

    return item


def _open_nuke_panel(name: str) -> None:
    """Invoke a Nuke Pane menu item."""
    # NOTE: this module only exists inside the host application.
    import nuke

    item = _require_menu_item(name, nuke)

    item.invoke()


def _require_areas(bpy: BlenderObject) -> BlenderObject:
    """Return the screen's areas, rejecting an empty screen."""
    areas: BlenderObject = bpy.context.screen.areas

    if not len(areas):
        raise ValueError("Blender has no areas to change")

    return areas


def _blender_areas() -> BlenderObject:
    """Return the areas of the current Blender screen."""
    # NOTE: this module only exists inside the host application.
    import bpy

    return _require_areas(bpy)


def _open_panel(name: str, host: str | None = None) -> HostOpenPanelReply:
    """Open or show a panel by name.

    houdini: a ``hou.paneTabType`` member (``NetworkEditor``) in a floating pane.
    maya: an existing workspace control name, else a MEL command (``NodeEditorWindow``).
    nuke: an item of the Pane menu (``Node Graph``, ``Properties``).
    blender: an editor ``ui_type`` (``ShaderNodeTree``) applied to the first window area.
    """
    chosen = _resolve(host)

    if chosen == "houdini":
        _open_houdini_panel(name)
    elif chosen == "maya":
        _open_maya_panel(name)
    elif chosen == "nuke":
        _open_nuke_panel(name)
    else:
        areas = _blender_areas()

        areas[0].ui_type = name

    return {"host": chosen, "opened": name}
