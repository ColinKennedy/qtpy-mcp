"""Widget reference registry: maps string refs (w1, w2, i1, ...) to live QObject instances."""

from __future__ import annotations

import builtins
from collections.abc import Iterator
from itertools import count


class RefRegistry:
    """Ephemeral ref<->object mapping, rebuilt on each snapshot."""

    def __init__(self, sequence: Iterator[int] | None = None) -> None:
        self._sequence = sequence if sequence is not None else count(1)
        self._generation = 0
        self._refs: dict[str, object] = {}
        self._reverse: dict[int, str] = {}
        self._held: dict[int, object] = {}

    def hold(self, *objects: object) -> None:
        """Keep valid Python wrappers alive until the next :meth:`clear`.

        PySide ties wrappers of related Qt objects together: letting a temporary wrapper (for
        example the ancestors or the window an item walk touched) be garbage collected can turn
        the wrapper of a registered item into "C++ object already deleted" (seen in Houdini's
        PySide2 5.15). Holding the temporaries for as long as refs live avoids that.
        """
        for obj in objects:
            self._held[builtins.id(obj)] = obj

    def release_invalid_holds(self) -> None:
        """Release holds for invalid wrappers while preserving registered ref diagnostics."""
        from qtpy_mcp.probe._qt import QT_BINDING, is_valid_wrapper

        if QT_BINDING not in ("PySide2", "PySide6"):
            return
        invalid = [key for key, obj in self._held.items() if not is_valid_wrapper(obj)]
        for key in invalid:
            del self._held[key]

    @property
    def generation(self) -> int:
        return self._generation

    def clear(self) -> None:
        # The counter keeps counting: restarting at 1 made a ref taken before a snapshot
        # (``w5``) silently name a different widget afterwards instead of reporting it expired.
        self._generation += 1
        self._refs.clear()
        self._reverse.clear()
        self._held.clear()

    def register(self, obj: object, prefix: str = "w") -> str:
        obj_id = builtins.id(obj)
        existing = self._reverse.get(obj_id)
        if existing is not None:
            return existing
        ref = f"{prefix}{next(self._sequence)}"
        self._refs[ref] = obj
        self._reverse[obj_id] = ref
        return ref

    def resolve(self, ref: str) -> object | None:
        return self._refs.get(ref)

    def resolve_or_raise(self, ref: str) -> object:
        obj = self._refs.get(ref)
        if obj is None:
            raise ValueError(
                f"Ref {ref} not found — it may have expired. "
                f"Call qt_snapshot to get fresh refs (current generation: {self._generation})"
            )
        # Imported here: _quick imports this module.
        from qtpy_mcp.probe import _quick
        from qtpy_mcp.probe._qt import QtCore

        if isinstance(obj, QtCore.QObject) and not _quick.is_alive(obj):
            raise ValueError(
                f"Ref {ref} points at an object that no longer exists (QML or the app destroyed "
                f"it: a Loader swap, a recycled delegate, a closed popup or window). "
                f"Find it again with qt_find_widget or qt_snapshot."
            )
        return obj

    def __len__(self) -> int:
        return len(self._refs)
