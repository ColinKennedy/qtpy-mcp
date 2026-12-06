"""Widget reference registry: maps string refs (w1, w2, i1, ...) to live QObject instances."""

from __future__ import annotations

import builtins
from typing import Any


class RefRegistry:
    """Ephemeral ref<->object mapping, rebuilt on each snapshot."""

    def __init__(self) -> None:
        self._counter = 0
        self._generation = 0
        self._refs: dict[str, Any] = {}
        self._reverse: dict[int, str] = {}
        self._held: list[Any] = []

    def hold(self, *objects: Any) -> None:
        """Keep Python wrappers alive until the next :meth:`clear`.

        PySide ties wrappers of related Qt objects together: letting a temporary wrapper (for
        example the ancestors or the window an item walk touched) be garbage collected can turn
        the wrapper of a registered item into "C++ object already deleted" (seen in Houdini's
        PySide2 5.15). Holding the temporaries for as long as refs live avoids that.
        """
        self._held.extend(objects)

    @property
    def generation(self) -> int:
        return self._generation

    def clear(self) -> None:
        self._counter = 0
        self._generation += 1
        self._refs.clear()
        self._reverse.clear()
        self._held.clear()

    def register(self, obj: object, prefix: str = "w") -> str:
        obj_id = builtins.id(obj)
        existing = self._reverse.get(obj_id)
        if existing is not None:
            return existing
        self._counter += 1
        ref = f"{prefix}{self._counter}"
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
        return obj

    def __len__(self) -> int:
        return len(self._refs)
