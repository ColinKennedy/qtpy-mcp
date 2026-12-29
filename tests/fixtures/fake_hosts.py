"""Fake ``hou`` / ``bpy`` / ``maya`` / ``nuke`` modules for testing qtpy_mcp.probe.dcc.

They mimic only the calls the helpers make, as documented by each vendor. They prove the
wiring, not that the real DCC behaves the same.
"""

from __future__ import annotations

import sys
import types
from typing import Any

CALLS: list[tuple[Any, ...]] = []


def _mod(name: str, **attrs: Any) -> types.ModuleType:
    module = types.ModuleType(name)
    module.__dict__.update(attrs)
    sys.modules[name] = module

    return module


class _Node:
    def __init__(self, name: str) -> None:
        self._name = name

    def path(self) -> str:
        return f"/obj/{self._name}"

    def name(self) -> str:
        return self._name


class _Ops:
    """bpy.ops: attribute chains ending in a callable."""

    def __getattr__(self, name: str) -> Any:
        if name == "mesh":

            def primitive_cube_add(**kw: Any) -> set[str]:
                CALLS.append(("cube", kw))

                return {"FINISHED"}

            return types.SimpleNamespace(primitive_cube_add=primitive_cube_add)

        raise AttributeError(name)


def install(host: str) -> list[str]:
    """Register the fake modules for ``host``; returns the module names added."""
    CALLS.clear()

    if host == "houdini":
        tabs = types.SimpleNamespace(NetworkEditor="NE")
        desktop = types.SimpleNamespace(createFloatingPaneTab=lambda t: CALLS.append(("pane", t)))
        _mod(
            "hou",
            hscript=lambda c: (f"ran {c}\n", ""),
            selectedNodes=lambda: [_Node("geo1"), _Node("geo2")],
            paneTabType=tabs,
            ui=types.SimpleNamespace(curDesktop=lambda: desktop),
        )

        return ["hou"]

    if host == "blender":
        areas = [types.SimpleNamespace(ui_type="VIEW_3D")]
        _mod(
            "bpy",
            ops=_Ops(),
            context=types.SimpleNamespace(
                selected_objects=[types.SimpleNamespace(name="Cube")],
                screen=types.SimpleNamespace(areas=areas),
            ),
        )

        return ["bpy"]

    if host == "maya":
        controls = {"outlinerPanel"}

        def workspace_control(name: str, **kw: Any) -> bool:
            if kw.get("exists"):
                return name in controls

            CALLS.append(("workspace", name, kw))

            return True

        maya = _mod("maya")
        cmds = _mod(
            "maya.cmds", ls=lambda selection=False: ["pCube1"], workspaceControl=workspace_control
        )

        def mel_eval(c: str) -> str:
            CALLS.append(("mel", c))

            return f"mel:{c}"

        mel = _mod("maya.mel", eval=mel_eval)
        maya.cmds = cmds  # type: ignore[attr-defined]
        maya.mel = mel  # type: ignore[attr-defined]

        return ["maya", "maya.cmds", "maya.mel"]

    if host == "nuke":
        item = types.SimpleNamespace(invoke=lambda: CALLS.append(("pane-item",)))
        menu = types.SimpleNamespace(findItem=lambda n: item if n == "Node Graph" else None)
        _mod(
            "nuke",
            tcl=lambda c: f"tcl:{c}",
            selectedNodes=lambda: [_Node("Grade1")],
            menu=lambda n: menu,
        )

        return ["nuke"]

    raise ValueError(host)


def uninstall(names: list[str]) -> None:
    """Remove the named fake modules from ``sys.modules``."""
    for name in names:
        sys.modules.pop(name, None)
