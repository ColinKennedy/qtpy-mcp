"""Tests for the trace module: per-action before/after screenshots and widget tree on demand."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from qtpy_mcp.probe._qt import QtWidgets
from qtpy_mcp.probe.introspector import Introspector
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.screenshotter import Screenshotter
from qtpy_mcp.probe.trace import TraceRecorder


def _recorder(registry: RefRegistry) -> TraceRecorder:
    return TraceRecorder(registry, Screenshotter(registry), Introspector(registry))


def test_trace_start_creates_directory(
    qapp: QtWidgets.QApplication,
    sample_window: QtWidgets.QMainWindow,
    registry: RefRegistry,
    evidence_dir: Path,
) -> None:
    """Trace start creates directory."""
    recorder = _recorder(registry)

    result = recorder.trace_start(name="my-test")

    trace_dir = Path(result["dir"])
    assert trace_dir.is_dir()
    assert result["trace_id"]


def test_trace_capture_writes_screenshot_and_tree(
    qapp: QtWidgets.QApplication,
    sample_window: QtWidgets.QMainWindow,
    registry: RefRegistry,
    evidence_dir: Path,
) -> None:
    """Trace capture writes screenshot and tree."""
    recorder = _recorder(registry)
    started = recorder.trace_start(name="capture-test")
    trace_id = started["trace_id"]

    entry = recorder.trace_capture(trace_id, label="before-click", phase="before", full_window=True)

    trace_dir = Path(started["dir"])
    assert (trace_dir / entry["image"]).is_file()
    assert "tree" in entry
    assert (trace_dir / entry["tree"]).is_file()
    assert entry["seq"] == 1
    assert entry["phase"] == "before"


def test_trace_capture_without_tree(
    qapp: QtWidgets.QApplication,
    sample_window: QtWidgets.QMainWindow,
    registry: RefRegistry,
    evidence_dir: Path,
) -> None:
    """Trace capture without tree."""
    recorder = _recorder(registry)
    started = recorder.trace_start()
    entry = recorder.trace_capture(
        started["trace_id"], label="no-tree", full_window=True, include_tree=False
    )

    assert "tree" not in entry


def test_trace_capture_increments_sequence(
    qapp: QtWidgets.QApplication,
    sample_window: QtWidgets.QMainWindow,
    registry: RefRegistry,
    evidence_dir: Path,
) -> None:
    """Trace capture increments sequence."""
    recorder = _recorder(registry)
    started = recorder.trace_start()
    trace_id = started["trace_id"]

    first = recorder.trace_capture(trace_id, label="a", full_window=True)
    second = recorder.trace_capture(trace_id, label="b", full_window=True)

    assert first["seq"] == 1
    assert second["seq"] == 2


def test_trace_capture_invalid_phase_raises(
    qapp: QtWidgets.QApplication,
    sample_window: QtWidgets.QMainWindow,
    registry: RefRegistry,
    evidence_dir: Path,
) -> None:
    """Trace capture invalid phase raises."""
    recorder = _recorder(registry)
    started = recorder.trace_start()

    with pytest.raises(ValueError, match="phase must be one of"):
        recorder.trace_capture(started["trace_id"], label="x", phase="sideways", full_window=True)


def test_trace_capture_unknown_trace_id_raises(registry: RefRegistry) -> None:
    """Trace capture unknown trace id raises."""
    recorder = _recorder(registry)

    with pytest.raises(ValueError, match="Unknown trace_id"):
        recorder.trace_capture("t999", label="x")


def test_trace_stop_writes_manifest_and_returns_summary(
    qapp: QtWidgets.QApplication,
    sample_window: QtWidgets.QMainWindow,
    registry: RefRegistry,
    evidence_dir: Path,
) -> None:
    """Trace stop writes manifest and returns summary."""
    recorder = _recorder(registry)
    started = recorder.trace_start(name="stop-test")
    trace_id = started["trace_id"]
    recorder.trace_capture(trace_id, label="only-step", full_window=True)

    result = recorder.trace_stop(trace_id)

    assert result["entries"] == 1
    manifest_path = Path(result["dir"]) / "manifest.json"
    assert manifest_path.is_file()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert len(manifest["entries"]) == 1
    assert manifest["entries"][0]["label"] == "only-step"


def test_trace_stop_unknown_trace_id_raises(registry: RefRegistry) -> None:
    """Trace stop unknown trace id raises."""
    recorder = _recorder(registry)

    with pytest.raises(ValueError, match="Unknown trace_id"):
        recorder.trace_stop("t999")


def test_trace_stop_then_capture_fails(
    qapp: QtWidgets.QApplication,
    sample_window: QtWidgets.QMainWindow,
    registry: RefRegistry,
    evidence_dir: Path,
) -> None:
    """Trace stop then capture fails."""
    recorder = _recorder(registry)
    started = recorder.trace_start()
    trace_id = started["trace_id"]
    recorder.trace_stop(trace_id)

    with pytest.raises(ValueError, match="Unknown trace_id"):
        recorder.trace_capture(trace_id, label="too-late", full_window=True)
