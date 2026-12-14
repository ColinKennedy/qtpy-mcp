"""Shared argument limits: one place that decides how large a count or size may be."""

from __future__ import annotations

#: Most intermediate moves of a drag or focus steps in one call. Each step is a real Qt event
#: round trip, so ``steps=10**9`` would freeze the host for days.
MAX_STEPS = 1000


def check_steps(steps: int, name: str = "steps") -> int:
    """``steps`` when it is 1 to :data:`MAX_STEPS`; otherwise a ``ValueError`` naming it."""
    if not 1 <= steps <= MAX_STEPS:
        raise ValueError(f"{name} must be between 1 and {MAX_STEPS}, got {steps}")
    return steps
