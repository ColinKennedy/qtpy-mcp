"""Shapes of the replies the probe's RPC methods return.

Each probe method answers with a plain JSON object whose keys are fixed per method. A
``TypedDict`` here documents that shape and lets the type checker verify both the probe (which
builds the dict) and its callers (which read it). Values stay JSON-compatible so the reply can
be sent over the wire as is.

This module is import-light (typing only) so the probe, which runs inside the target app,
and the server can both use it.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TypedDict

from qtpy_mcp.json_types import JSON, JsonObject

__all__ = [
    "AnimationsReply",
    "ClipboardReply",
    "EmitSignalReply",
    "HighlightReply",
    "HighlightStopReply",
    "QuitReply",
    "RecordFrame",
    "RecordStartReply",
    "RecordStopReply",
    "ScreenshotReply",
    "SettingsIsolateReply",
    "SettingsWriteReply",
    "SpyReadReply",
    "SpyStartReply",
    "StubCallsReply",
    "ThreadCheckReply",
    "ThreadInfo",
    "ThreadWarning",
    "TraceStartReply",
    "TraceStopReply",
    "UnstubReply",
]


class ScreenshotReply(TypedDict):
    """``screenshot``: a base64 image of a widget, item or window."""

    image: str
    width: int
    height: int
    format: str


class _HighlightReplyRequired(TypedDict):
    highlight_id: str
    ref: str


class HighlightReply(_HighlightReplyRequired, total=False):
    """``highlight``: the overlay's id, plus an annotated image when ``capture`` was true."""

    image: str
    width: int
    height: int


class _HighlightStopReplyRequired(TypedDict):
    ok: bool


class HighlightStopReply(_HighlightStopReplyRequired, total=False):
    """``highlight_stop``: ``ok`` is false (with ``error``) for an unknown overlay id."""

    error: str


class RecordStartReply(TypedDict):
    """``record_start``."""

    recording_id: str
    ref: str
    fps: float
    max_seconds: float


class RecordFrame(TypedDict):
    """One recorded frame: a base64 PNG and its time offset in seconds."""

    png: str
    t: float


class RecordStopReply(TypedDict):
    """``record_stop``: every captured frame plus how the recording ended."""

    frames: list[RecordFrame]
    width: int
    height: int
    fps: float
    truncated: bool
    error: str | None


ThreadWarning = TypedDict(
    "ThreadWarning",
    {"class": str, "object_name": str, "thread_name": str},
)
"""A widget that lives on a non-GUI thread (``class`` is a keyword, so the functional syntax)."""


class ThreadInfo(TypedDict):
    """One thread and how many QObjects / widgets live on it."""

    name: str
    id: int
    object_count: int
    widget_count: int


class ThreadCheckReply(TypedDict):
    """``thread_check``."""

    gui_thread: str | None
    threads: list[ThreadInfo]
    warnings: list[ThreadWarning]
    qthreads: list[dict[str, JSON]]


class TraceStartReply(TypedDict):
    """``trace_start``."""

    trace_id: str
    dir: str


class TraceStopReply(TypedDict):
    """``trace_stop``."""

    trace_id: str
    dir: str
    entries: int


class QuitReply(TypedDict):
    """``app_quit``."""

    quitting: bool
    windows: int


class _EmitSignalReplyRequired(TypedDict):
    emitted: str
    args: JSON


class EmitSignalReply(_EmitSignalReplyRequired, total=False):
    """``emit_signal``; ``qml`` is present (true) only for a QML signal."""

    qml: bool


class _SpyStartReplyRequired(TypedDict):
    spy_id: str
    signal: str


class SpyStartReply(_SpyStartReplyRequired, total=False):
    """``spy_start``; ``qml`` is present (true) only for a QML signal."""

    qml: bool


class SpyReadReply(TypedDict):
    """``spy_read`` / ``spy_stop``."""

    spy_id: str
    signal: str
    count: int
    events: Sequence[JSON]
    dropped: int


class SettingsIsolateReply(TypedDict):
    """``settings_isolate``."""

    directory: str


class SettingsWriteReply(TypedDict):
    """``settings_write``."""

    key: str
    value: JSON
    file: str


class ClipboardReply(TypedDict):
    """``clipboard``."""

    text: str


class UnstubReply(TypedDict):
    """``unstub``."""

    restored: int


class StubCallsReply(TypedDict):
    """``stub_calls``."""

    dialogs: list[JSON]
    network: list[JSON]


class AnimationsReply(TypedDict):
    """``animations``: each entry describes one running animation (Qt or QML)."""

    action: str
    count: int
    animations: list[JsonObject]
