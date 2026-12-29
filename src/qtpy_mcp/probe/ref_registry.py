"""Widget reference registry: maps string refs (w1, w2, i1, ...) to live QObject instances."""

from __future__ import annotations

import builtins
from collections.abc import Iterator
from itertools import count

#: Registered refs that trigger the first sweep for destroyed objects. Each sweep sets the next
#: trigger to twice the surviving size, so the cost stays amortised linear.
_PRUNE_FLOOR = 2048
#: Most refs kept between clears. Past this the oldest are evicted: a ``find_widget`` loop that
#: never takes a snapshot would otherwise pin every item it ever touched.
_MAX_REFS = 200_000
#: Most held wrappers kept between clears; past it the oldest holds are released.
_MAX_HELD = 50_000


class RefRegistry:
    """Ephemeral ref<->object mapping, rebuilt on each snapshot."""

    def __init__(self, sequence: Iterator[int] | None = None) -> None:
        """Start with no refs."""
        self._sequence = sequence if sequence is not None else count(1)
        self._generation = 0
        self._refs: dict[str, object] = {}
        self._reverse: dict[int, str] = {}
        self._held: dict[int, object] = {}
        self._prune_at = _PRUNE_FLOOR

    def hold(self, *objects: object) -> None:
        """Keep valid Python wrappers alive until the next :meth:`clear`.

        PySide ties wrappers of related Qt objects together: letting a temporary wrapper (for
        example the ancestors or the window an item walk touched) be garbage collected can turn
        the wrapper of a registered item into "C++ object already deleted" (seen in Houdini's
        PySide2 5.15). Holding the temporaries for as long as refs live avoids that.
        """
        for obj in objects:
            key = builtins.id(obj)
            # Re-insert so a wrapper that is touched again counts as recent for eviction.
            self._held.pop(key, None)
            self._held[key] = obj

        if len(self._held) > _MAX_HELD:
            self.release_invalid_holds()

        if len(self._held) > _MAX_HELD:
            for key in list(self._held)[: len(self._held) - _MAX_HELD + _MAX_HELD // 10]:
                del self._held[key]

    def release_invalid_holds(self) -> None:
        """Release holds for invalid wrappers while preserving registered ref diagnostics."""
        # NOTE: a module-level import would be circular.
        from qtpy_mcp.probe._qt import QT_BINDING, is_valid_wrapper

        if QT_BINDING not in ("PySide2", "PySide6"):
            return

        invalid = [key for key, obj in self._held.items() if not is_valid_wrapper(obj)]

        for key in invalid:
            del self._held[key]

    @property
    def generation(self) -> int:
        """Return the number of times the registry has been cleared."""
        return self._generation

    def clear(self) -> None:
        # The counter keeps counting: restarting at 1 made a ref taken before a snapshot
        # (``w5``) silently name a different widget afterwards instead of reporting it expired.
        """Drop every ref and start a new generation."""
        self._generation += 1
        self._refs.clear()
        self._reverse.clear()
        self._held.clear()
        self._prune_at = _PRUNE_FLOOR

    def register(self, obj: object, prefix: str = "w") -> str:
        """Return the object's ref, creating one if needed."""
        obj_id = builtins.id(obj)
        existing = self._reverse.get(obj_id)

        if existing is not None:
            return existing

        ref = f"{prefix}{next(self._sequence)}"
        self._refs[ref] = obj
        self._reverse[obj_id] = ref

        if len(self._refs) >= self._prune_at:
            self._shrink()

        return ref

    def _shrink(self) -> None:
        """Bound growth between clears: drop refs to destroyed objects, then the oldest."""
        # NOTE: a module-level import would be circular.
        from qtpy_mcp.probe._qt import QT_BINDING, QtCore, is_valid_wrapper

        if QT_BINDING in ("PySide2", "PySide6"):
            dead = [
                ref
                for ref, obj in self._refs.items()
                if isinstance(obj, QtCore.QObject) and not is_valid_wrapper(obj)
            ]

            for ref in dead:
                self._forget(ref)

        if len(self._refs) > _MAX_REFS:
            for ref in list(self._refs)[: len(self._refs) - _MAX_REFS + _MAX_REFS // 10]:
                self._forget(ref)

        self._prune_at = max(_PRUNE_FLOOR, 2 * len(self._refs))

    def _forget(self, ref: str) -> None:
        obj = self._refs.pop(ref)
        self._reverse.pop(builtins.id(obj), None)
        self._held.pop(builtins.id(obj), None)

    def resolve(self, ref: str) -> object | None:
        """Return the object behind a ref, or None."""
        return self._refs.get(ref)

    def _require_live_object(self, ref: str) -> object:
        """Return the object behind a ref, rejecting an expired one."""
        obj = self._refs.get(ref)

        if obj is None:
            raise ValueError(
                f"Ref {ref} not found — it may have expired or been evicted. "
                f"Call qt_snapshot to get fresh refs (current generation: {self._generation})"
            )

        return obj

    def resolve_or_raise(self, ref: str) -> object:
        """Return the object behind a ref, raising if it is gone."""
        obj = self._require_live_object(ref)

        # Imported here: _quick imports this module.
        # NOTE: a module-level import would be circular.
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
        """Return the number of refs held."""
        return len(self._refs)
