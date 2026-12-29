"""Frame capture for GIF recording, inside the target app (Qt.py + stdlib only).

The probe only *captures* PNG frames on a ``QTimer`` (so the app's event loop keeps
running normally); the MCP server process encodes them to a GIF with Pillow, so no
imaging library has to be installed inside Houdini/Blender/Maya.
"""

from __future__ import annotations

import base64
import itertools
import logging
import math
import time
from typing import TYPE_CHECKING

from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._capture import default_quick_window, grab_target, supported_target
from qtpy_mcp.probe._qt import QtCore, QtWidgets, active_window, scoped, top_level_widgets
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.reply_types import (
    RecordStartReply,
    RecordStopReply,
)

if TYPE_CHECKING:
    from qtpy_mcp.probe._qt import QtGui

_QApplication = QtWidgets.QApplication
_QBuffer = QtCore.QBuffer
_QIODevice = scoped(QtCore.QIODevice)
_QTimer = QtCore.QTimer
_Qt = scoped(QtCore.Qt)

_log = logging.getLogger(__name__)


_MAX_FPS = 30.0
_MIN_FPS = 0.1  # one frame per ten seconds; slower would overflow the timer interval
_MAX_SECONDS = 60.0
_MAX_FRAME_BYTES = 10 * 1024 * 1024  # stays well under the RPC line limit once base64'd
_MAX_RECORDINGS = 8


class _Recording:
    def __init__(self, ref: str, widget: object, fps: float, max_seconds: float, max_width: int):
        self.ref = ref
        self.widget = widget
        self.fps = fps
        self.max_seconds = max_seconds
        self.max_width = max_width
        self.frames: list[tuple[bytes, float]] = []
        self.size = (0, 0)
        self.bytes = 0
        self.error = ""
        self.truncated = False
        self.t0 = time.monotonic()
        self.last_slot = 0  # the fps-grid slot of the latest scheduled frame (0 is ``t0``)
        self.timer: QtCore.QTimer | None = None
        self.finished = False

    def elapsed(self) -> float:
        return time.monotonic() - self.t0

    def capture(self) -> None:
        """Hold the last in-range image if Qt dispatches the timer after the deadline."""
        stamp = self.elapsed() if self.frames else 0.0

        if stamp > self.max_seconds:
            self._store_frame(self.frames[-1][0], self.max_seconds)

            return

        png, w, h = _grab_png(self.widget, self.max_width)

        if not self.frames:
            self.size = (w, h)

        self._store_frame(png, stamp)

    def _store_frame(self, png: bytes, stamp: float) -> None:
        if self.frames and self.frames[-1][0] == png:
            # Unchanged picture: a run of identical frames keeps only its first and latest
            # entry, so a static window costs no memory yet the delays still add up.
            if len(self.frames) >= 2 and self.frames[-2][0] == png:
                self.frames[-1] = (png, stamp)

                return
        elif self.bytes + len(png) > _MAX_FRAME_BYTES:
            self.truncated = True
            self.halt()

            return

        self.frames.append((png, stamp))
        self.bytes += len(png)

    def start(self) -> None:
        """Create the timer and aim it at the first scheduled frame."""
        timer = _QTimer()
        timer.setSingleShot(True)
        timer.setTimerType(_Qt.TimerType.PreciseTimer)
        timer.timeout.connect(self.tick)
        self.timer = timer
        self._schedule()

    def _next_deadline(self) -> float:
        """Seconds since ``t0`` of the next frame: the next point on the fps grid.

        Counting from ``t0`` (not from the end of the last grab) stops the per-frame cost
        from adding to the interval, and a slow frame skips grid points instead of bursting.
        """
        now = self.elapsed()
        # Never reuse a slot: a timer that fires a little early would otherwise find the same
        # slot still "next" and capture a second frame a millisecond later.
        slot = max(self.last_slot + 1, math.floor(now * self.fps + 1e-6) + 1)
        self.last_slot = slot

        return min(slot / self.fps, self.max_seconds)

    def _schedule(self) -> None:
        if self.timer is None:
            return

        wait = max(0.0, self._next_deadline() - self.elapsed())
        self.timer.start(max(1, round(wait * 1000)))

    def tick(self) -> None:
        if not _quick_alive(self.widget):
            self.error = "recording stopped early: the recorded item or window was destroyed"
            _log.warning("recording '%s': '%s'", self.ref, self.error)
            self.halt()

            return

        try:
            self.capture()
        except (ValueError, RuntimeError) as exc:
            _log.warning("recording '%s' stopped early: '%s'", self.ref, exc)
            self.error = f"recording stopped early: {exc}"
            self.halt()

            return

        if self.elapsed() >= self.max_seconds - 1e-3:
            self.halt()
        elif self.timer is not None and not self.truncated:
            self._schedule()

    def halt(self) -> None:
        self.finished = True

        if self.timer is not None:
            self.timer.stop()

    @property
    def running(self) -> bool:
        return self.timer is not None and not self.finished


class RecordingManager:
    """Starts/stops background frame captures of widgets."""

    def __init__(self, registry: RefRegistry) -> None:
        """Record targets from the given registry."""
        self._registry = registry
        self._recordings: dict[str, _Recording] = {}
        self._ids = itertools.count(1)
        self._closed = False

    def _default_window(self) -> object:
        app = _QApplication.instance()

        if app is None:
            raise ValueError("No QApplication running")

        active = active_window(app)

        if active is not None:
            return active

        windows = [w for w in top_level_widgets(app) if w.isVisible() and w.isWindow()]

        if not windows:
            quick = default_quick_window()

            if quick is None:
                raise ValueError("No visible window to record")

            return quick

        return max(windows, key=lambda w: int(w.width()) * int(w.height()))

    def _check_record_start(self, fps: float, max_seconds: float) -> None:
        """Reject recording after shutdown or with out-of-range limits."""
        if self._closed:
            raise ValueError("The recording service has shut down")

        if not _MIN_FPS <= fps <= _MAX_FPS:
            raise ValueError(f"fps must be between {_MIN_FPS:g} and {_MAX_FPS:g}, got {fps:g}")

        if not 0 < max_seconds <= _MAX_SECONDS:
            raise ValueError(f"max_seconds must be in (0, {_MAX_SECONDS:g}]")

    def _require_recordable(self, ref: str) -> object:
        """Resolve a ref that can be recorded."""
        widget = self._registry.resolve_or_raise(ref)

        if not supported_target(widget):
            raise ValueError(
                f"Ref {ref} ({type(widget).__name__}) is not a widget, QML item or window"
            )

        return widget

    def record_start(
        self,
        ref: str | None = None,
        fps: float = 10.0,
        max_seconds: float = 10.0,
        max_width: int = 640,
    ) -> RecordStartReply:
        """Start recording a widget, QML item or window."""
        self._check_record_start(fps, max_seconds)

        if len(self._recordings) >= _MAX_RECORDINGS:
            raise ValueError(
                "Too many recordings in progress; stop some with qt_record(action='stop')."
            )

        if ref:
            widget = self._require_recordable(ref)
        else:
            widget = self._default_window()
            ref = self._registry.register(widget, prefix="w")

        rec = _Recording(ref, widget, fps, max_seconds, max_width)
        rec.capture()

        # Embedded Quick capture pumps Qt events while waiting for the frame.
        # Shutdown may have run before there was a recording to stop.
        if self._closed:
            raise ValueError("The recording service shut down during the first frame")

        rec.start()
        rid = f"r{next(self._ids)}"
        self._recordings[rid] = rec

        return {"recording_id": rid, "ref": ref, "fps": fps, "max_seconds": max_seconds}

    def stop_all(self) -> None:
        """Stop every capture timer without collecting frames (the host is exiting)."""
        self._closed = True

        for rec in self._recordings.values():
            rec.halt()

        self._recordings.clear()

    def _pop_recording(self, recording_id: str) -> _Recording:
        """Remove and return an active recording."""
        rec = self._recordings.pop(recording_id, None)

        if rec is None:
            raise ValueError(f"Unknown recording {recording_id!r} (already stopped?)")

        return rec

    def _finish_recording(self, recording_id: str) -> _Recording:
        """Stop the recording and capture its final frame."""
        rec = self._pop_recording(recording_id)

        was_running = rec.running and rec.elapsed() <= rec.max_seconds
        rec.halt()

        if was_running:
            try:
                rec.capture()
            except (ValueError, RuntimeError) as exc:
                _log.warning("recording '%s' final frame failed: '%s'", rec.ref, exc)
                rec.error = rec.error or f"final frame failed: {exc}"

        return rec

    def record_stop(self, recording_id: str) -> RecordStopReply:
        """Stop a recording and return its frames."""
        rec = self._finish_recording(recording_id)

        return {
            "frames": [
                {"png": base64.b64encode(png).decode("ascii"), "t": round(t, 4)}
                for png, t in rec.frames
            ],
            "width": rec.size[0],
            "height": rec.size[1],
            "fps": rec.fps,
            "truncated": rec.truncated,
            "error": rec.error,
        }


def _quick_alive(obj: object) -> bool:
    """False when ``obj`` is a QML item or QObject whose C++ side is gone."""
    return not isinstance(obj, QtCore.QObject) or _quick.is_alive(obj)


def _require_pixmap(widget: object) -> QtGui.QPixmap:
    """Grab the widget, rejecting one without a size."""
    pixmap = grab_target(widget)

    if pixmap.isNull() or pixmap.width() == 0 or pixmap.height() == 0:
        raise ValueError("The widget has no size yet (not shown or laid out).")

    return pixmap


def _grab_png(widget: object, max_width: int | None = None) -> tuple[bytes, int, int]:
    """Render a widget, QML item or window to PNG bytes, downscaled to ``max_width`` if wider."""
    pixmap = _require_pixmap(widget)

    if max_width and pixmap.width() > max_width:
        height = max(1, round(pixmap.height() * max_width / pixmap.width()))
        pixmap = pixmap.scaled(
            max_width,
            height,
            _Qt.AspectRatioMode.IgnoreAspectRatio,
            _Qt.TransformationMode.SmoothTransformation,
        )

    buf = _QBuffer()
    buf.open(_QIODevice.OpenModeFlag.WriteOnly)

    if not pixmap.save(buf, "PNG"):
        raise RuntimeError("Qt failed to encode a frame as PNG.")

    png = bytes(buf.data())
    buf.close()

    return png, int(pixmap.width()), int(pixmap.height())
