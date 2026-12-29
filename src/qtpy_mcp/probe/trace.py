"""Trace folder: per-action before/after screenshots and the widget tree, on demand.

Each :meth:`TraceRecorder.trace_capture` call is one deliberate snapshot (an agent or test
calls it before and after an action it wants evidence for) — nothing is captured
automatically. Screenshots reuse :class:`~qtpy_mcp.probe.screenshotter.Screenshotter`;
widget trees reuse :class:`~qtpy_mcp.probe.introspector.Introspector`.
"""

from __future__ import annotations

import base64
import itertools
import json
import time
from pathlib import Path

from qtpy_mcp.probe._evidence_shared import evidence_root, slugify
from qtpy_mcp.probe.introspector import Introspector
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.screenshotter import Screenshotter
from qtpy_mcp.reply_types import (
    TraceCaptureReply,
    TraceEntry,
    TraceStartReply,
    TraceStopReply,
)

__all__ = ["TraceRecorder"]

_VALID_PHASES = ("before", "after", "manual")


class _Trace:
    def __init__(self, trace_id: str, directory: Path) -> None:
        self.id = trace_id
        self.dir = directory
        self.entries: list[TraceEntry] = []
        self.seq = itertools.count(1)


class TraceRecorder:
    """Starts a trace folder on disk and appends per-action evidence to it on demand."""

    def __init__(
        self,
        registry: RefRegistry,
        screenshotter: Screenshotter,
        introspector: Introspector,
    ) -> None:
        """Capture stills of refs from the given registry."""
        self._registry = registry
        self._screenshotter = screenshotter
        self._introspector = introspector
        self._traces: dict[str, _Trace] = {}
        self._ids = itertools.count(1)

    def trace_start(self, name: str | None = None) -> TraceStartReply:
        """Create a new trace folder and return its id and directory."""
        trace_id = f"t{next(self._ids)}"
        directory = _new_trace_directory(name, trace_id)
        directory.mkdir(parents=True, exist_ok=True)
        self._traces[trace_id] = _Trace(trace_id, directory)

        return {"trace_id": trace_id, "dir": str(directory)}

    def _require_trace(self, trace_id: str) -> _Trace:
        """Return an active trace."""
        trace = self._traces.get(trace_id)

        if trace is None:
            raise ValueError(f"Unknown trace_id {trace_id!r} (already stopped?)")

        return trace

    def trace_capture(
        self,
        trace_id: str,
        label: str,
        phase: str = "manual",
        ref: str | None = None,
        full_window: bool = False,
        include_tree: bool = True,
    ) -> TraceCaptureReply:
        """Capture a screenshot (and optionally the widget tree) into a running trace."""
        trace = self._require_trace(trace_id)

        if phase not in _VALID_PHASES:
            raise ValueError(f"phase must be one of {_VALID_PHASES}, got {phase!r}")

        seq = next(trace.seq)
        base_name = f"{seq:03d}-{slugify(label)}-{phase}"

        shot = self._screenshotter.screenshot(ref=ref, full_window=full_window, format="png")
        image_path = trace.dir / f"{base_name}.png"
        image_path.write_bytes(base64.b64decode(shot["image"]))

        entry: TraceEntry = {
            "seq": seq,
            "label": label,
            "phase": phase,
            "image": image_path.name,
            "width": shot["width"],
            "height": shot["height"],
            "timestamp": time.time(),
        }

        if include_tree:
            snap = (
                self._introspector.snapshot(root_ref=ref) if ref else self._introspector.snapshot()
            )
            tree_path = trace.dir / f"{base_name}.tree.txt"
            tree_path.write_text(snap["tree"], encoding="utf-8")
            entry["tree"] = tree_path.name
            entry["widget_count"] = snap["widget_count"]

        trace.entries.append(entry)
        self._write_manifest(trace)

        return {"trace_id": trace_id, **entry}

    def _pop_trace(self, trace_id: str) -> _Trace:
        """Remove and return an active trace."""
        trace = self._traces.pop(trace_id, None)

        if trace is None:
            raise ValueError(f"Unknown trace_id {trace_id!r} (already stopped?)")

        return trace

    def trace_stop(self, trace_id: str) -> TraceStopReply:
        """Finalize a trace (writes the manifest one last time) and stop tracking it."""
        trace = self._pop_trace(trace_id)

        self._write_manifest(trace)

        return {"trace_id": trace_id, "dir": str(trace.dir), "entries": len(trace.entries)}

    def _write_manifest(self, trace: _Trace) -> None:
        manifest_path = trace.dir / "manifest.json"
        manifest_path.write_text(
            json.dumps({"trace_id": trace.id, "entries": trace.entries}, indent=2),
            encoding="utf-8",
        )


def _new_trace_directory(name: str | None, trace_id: str) -> Path:
    """Return the evidence folder for a new trace."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    folder = f"{stamp}-{slugify(name)}-{trace_id}" if name else f"{stamp}-{trace_id}"

    return evidence_root() / "traces" / folder
