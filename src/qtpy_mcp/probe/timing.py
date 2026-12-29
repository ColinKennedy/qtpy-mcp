"""Best-effort paint and event-loop timing diagnostics.

These are wall-clock measurements taken from Python around Qt event-loop round trips —
subject to OS scheduling, the GIL, and whatever else is running on the machine. Treat
them as directional (did this get much slower?), not as a precise profiler.
"""

from __future__ import annotations

import contextlib
import statistics
import time
from collections.abc import Iterator

from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._qt import QtCore, QtWidgets, running_app, scoped
from qtpy_mcp.probe._quick_protocols import QtObjectLike, SignalLike
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.reply_types import (
    PaintTimeReply,
    StatsReply,
)
from qtpy_mcp.untyped import AnyCallable

_QEvent = scoped(QtCore.QEvent)
_QObject = QtCore.QObject
_QTimer = QtCore.QTimer
_QApplication = QtWidgets.QApplication
_QWidget = QtWidgets.QWidget

__all__ = ["DEFAULT_ITERATIONS", "DEFAULT_TIMEOUT_MS", "MAX_SAMPLES", "TimingProbe"]

DEFAULT_ITERATIONS = 5
DEFAULT_TIMEOUT_MS = 1000
#: Most samples one call may take; each runs on the GUI thread, so an unbounded count freezes it.
MAX_SAMPLES = 1000


@contextlib.contextmanager
def _connected(signal: SignalLike, slot: AnyCallable) -> Iterator[None]:
    """Keep ``slot`` connected to ``signal`` for the duration of the block."""
    signal.connect(slot)

    try:
        yield
    finally:
        signal.disconnect(slot)


def _frame_swapped(window: object, name: str = "frameSwapped") -> SignalLike:
    """A frame signal (``frameSwapped``, or ``afterRendering``) of a ``QQuickWindow``."""
    signal = getattr(window, name) if hasattr(window, name) else None

    if not isinstance(signal, SignalLike):
        raise ValueError(f"{type(window).__name__} has no {name} signal")

    return signal


class _SwapWatcher(_QObject):
    """Records when a Quick window swaps a rendered frame (its equivalent of a paint)."""

    def __init__(self) -> None:
        super().__init__()
        self.swapped = False

    def on_swap(self) -> None:
        self.swapped = True


class _PaintWatcher(_QObject):
    """Event filter: records when a ``QEvent.Paint`` reaches the watched widget."""

    def __init__(self) -> None:
        super().__init__()
        self.painted = False

    def eventFilter(self, watched: QtCore.QObject, event: QtCore.QEvent) -> bool:
        if event.type() == _QEvent.Type.Paint:
            self.painted = True

        return False


class TimingProbe:
    """Best-effort paint time and event-loop latency measurements."""

    def __init__(self, registry: RefRegistry) -> None:
        """Time actions on refs from the given registry."""
        self._registry = registry

    def event_loop_latency(
        self, iterations: int = DEFAULT_ITERATIONS, timeout_ms: int = DEFAULT_TIMEOUT_MS
    ) -> StatsReply:
        """Time how long a zero-delay ``QTimer`` takes to fire — a proxy for event-loop lag."""
        app = running_app()

        if app is None:
            raise ValueError("No QApplication running")

        if not 1 <= iterations <= MAX_SAMPLES:
            raise ValueError(f"iterations must be between 1 and {MAX_SAMPLES}")

        samples_ms: list[float] = []

        for _ in range(iterations):
            fired = {"value": False}

            def _mark(_fired: dict[str, bool] = fired) -> None:
                _fired["value"] = True

            start = time.perf_counter()
            _QTimer.singleShot(0, _mark)
            deadline = start + timeout_ms / 1000.0

            while not fired["value"] and time.perf_counter() < deadline:
                app.processEvents()

            if fired["value"]:
                samples_ms.append((time.perf_counter() - start) * 1000.0)

        if not samples_ms:
            raise TimeoutError(
                f"Event loop did not respond within {timeout_ms}ms in any of "
                f"{iterations} attempt(s) — it may be blocked."
            )

        return _stats(samples_ms)

    def paint_time(
        self,
        ref: str,
        repaints: int = 3,
        timeout_ms: int = DEFAULT_TIMEOUT_MS,
    ) -> PaintTimeReply:
        """Best-effort time from requesting a repaint to the widget's ``QEvent.Paint``."""
        app = running_app()

        if app is None:
            raise ValueError("No QApplication running")

        widget = self._registry.resolve_or_raise(ref)

        if not 1 <= repaints <= MAX_SAMPLES:
            raise ValueError(f"repaints must be between 1 and {MAX_SAMPLES}")

        if _quick.is_quick(widget):
            return self._quick_paint_time(ref, _quick.as_qobject(widget), repaints, timeout_ms)

        if not isinstance(widget, _QWidget):
            raise ValueError(f"Ref {ref} is not a QWidget")

        samples_ms: list[float] = []

        for _ in range(repaints):
            watcher = _PaintWatcher()
            widget.installEventFilter(watcher)

            try:
                start = time.perf_counter()
                widget.update()
                deadline = start + timeout_ms / 1000.0

                while not watcher.painted and time.perf_counter() < deadline:
                    app.processEvents()

                if watcher.painted:
                    samples_ms.append((time.perf_counter() - start) * 1000.0)
            finally:
                widget.removeEventFilter(watcher)

        if not samples_ms:
            return {
                "ref": ref,
                "samples_ms": [],
                "note": (
                    "No paint event observed — the widget may be hidden, offscreen, or "
                    "already fully painted with nothing to repaint."
                ),
            }

        return _paint_reply(ref, samples_ms, qml=False)

    def _quick_paint_time(
        self, ref: str, target: QtObjectLike, repaints: int, timeout_ms: int
    ) -> PaintTimeReply:
        """Time from ``update()`` to the next ``frameSwapped`` of the target's window."""
        app = running_app()

        if app is None:
            raise ValueError("No QApplication running")

        window = _quick.owning_window(target)
        # A QQuickWidget draws its QQuickWindow into a texture: that window is never "visible"
        # and never swaps; the widget showing it is what the user sees, and the window's
        # ``afterRendering`` marks each finished frame.
        host = _quick.quick_widget_for(target)
        shown = host.isVisible() if host is not None else window is not None and window.isVisible()

        if window is None or not shown or not _quick.is_quick_window(window):
            raise ValueError(f"Ref {ref} is not shown in a visible window")

        samples_ms: list[float] = []
        watcher = _SwapWatcher()
        name = "afterRendering" if host is not None else "frameSwapped"

        with _connected(_frame_swapped(window, name), watcher.on_swap):
            for _ in range(repaints):
                watcher.swapped = False
                start = time.perf_counter()

                if _quick.is_item(target):
                    target.update()

                window.update()

                if host is not None:
                    host.update()

                deadline = start + timeout_ms / 1000.0

                while not watcher.swapped and time.perf_counter() < deadline:
                    app.processEvents()

                if watcher.swapped:
                    samples_ms.append((time.perf_counter() - start) * 1000.0)

        if not samples_ms:
            return {
                "ref": ref,
                "samples_ms": [],
                "qml": True,
                "note": "No frame was swapped: the window may be hidden or not rendering.",
            }

        return _paint_reply(ref, samples_ms, qml=True)


def _paint_reply(ref: str, samples_ms: list[float], *, qml: bool) -> PaintTimeReply:
    stats = _stats(samples_ms)
    reply: PaintTimeReply = {
        "ref": ref,
        "samples_ms": stats["samples_ms"],
        "avg_ms": stats["avg_ms"],
        "max_ms": stats["max_ms"],
        "min_ms": stats["min_ms"],
        "iterations": stats["iterations"],
    }

    if qml:
        reply["qml"] = True

    return reply


def _stats(samples_ms: list[float]) -> StatsReply:
    return {
        "samples_ms": [round(s, 3) for s in samples_ms],
        "avg_ms": round(statistics.fmean(samples_ms), 3),
        "max_ms": round(max(samples_ms), 3),
        "min_ms": round(min(samples_ms), 3),
        "iterations": len(samples_ms),
    }
