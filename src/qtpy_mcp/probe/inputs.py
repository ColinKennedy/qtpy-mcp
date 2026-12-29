"""Input tools in one place: the probe dispatches mouse, scroll, drag, keys and focus here."""

from __future__ import annotations

from collections.abc import Callable

from qtpy_mcp.probe.dragdrop import DragDrop
from qtpy_mcp.probe.keyboard import KeyboardInput
from qtpy_mcp.probe.mouse import MouseInput
from qtpy_mcp.probe.ref_registry import RefRegistry


class InputController:
    """Owns the mouse, drag and keyboard helpers and maps RPC method names to them."""

    def __init__(self, registry: RefRegistry) -> None:
        """Create the mouse, drag and keyboard helpers."""
        self.mouse = MouseInput(registry)
        self.drag = DragDrop(registry)
        self.keyboard = KeyboardInput(registry)
        self.methods: dict[str, Callable[..., object]] = {
            "mouse": self.mouse.mouse,
            "scroll": self.mouse.scroll,
            "drag": self.drag.drag,
            "drop": self.drag.drop,
            "keys": self.keyboard.keys,
            "focus": self.keyboard.focus,
        }
