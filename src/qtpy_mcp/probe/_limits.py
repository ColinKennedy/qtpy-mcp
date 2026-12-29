"""Shared argument limits: one place that decides how large a count or size may be."""

from __future__ import annotations

import time

#: Most intermediate moves of a drag or focus steps in one call. Each step is a real Qt event
#: round trip, so ``steps=10**9`` would freeze the host for days.
MAX_STEPS = 1000


#: Wall-clock budget of one whole-scene walk (snapshot, find, relations, annotated screenshot,
#: layout check). A 70k-item scene took 4 to 17 s per call and froze the host's UI; past the
#: budget the walk stops and the reply says ``truncated``. Tests lower it to force the cut.
_SCAN_BUDGET_SECONDS = 8.0

#: Most issues one ``layout_check`` reports. A scene of 70k clipped items made a 15 MB reply.
MAX_ISSUES = 500


class Budget:
    """A deadline for one walk. ``spent()`` turns true once and stays true (``truncated``)."""

    def __init__(self, seconds: float | None = None) -> None:
        wait = _SCAN_BUDGET_SECONDS if seconds is None else seconds
        self._deadline = time.monotonic() + wait
        self.truncated = False

    def spent(self) -> bool:
        """Whether the time is up. Marks the walk as cut the first time it is."""
        if not self.truncated and time.monotonic() > self._deadline:
            self.truncated = True

        return self.truncated


def check_steps(steps: int, name: str = "steps") -> int:
    """``steps`` when it is 1 to :data:`MAX_STEPS`; otherwise a ``ValueError`` naming it."""
    if not 1 <= steps <= MAX_STEPS:
        raise ValueError(f"{name} must be between 1 and {MAX_STEPS}, got {steps}")

    return steps
