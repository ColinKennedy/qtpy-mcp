"""Tests for the timing module: best-effort paint time and event-loop latency."""

from __future__ import annotations

import pytest

from qtpy_mcp.probe._qt import QtWidgets
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.timing import MAX_SAMPLES, TimingProbe


def test_event_loop_latency_returns_stats(
    qapp: QtWidgets.QApplication, registry: RefRegistry
) -> None:
    """Event loop latency returns stats."""
    probe = TimingProbe(registry)

    result = probe.event_loop_latency(iterations=3, timeout_ms=1000)

    assert result["iterations"] == 3
    assert len(result["samples_ms"]) == 3
    assert result["avg_ms"] >= 0.0
    assert result["min_ms"] <= result["avg_ms"] <= result["max_ms"]


def test_event_loop_latency_rejects_zero_iterations(
    qapp: QtWidgets.QApplication, registry: RefRegistry
) -> None:
    """Event loop latency rejects zero iterations."""
    probe = TimingProbe(registry)

    with pytest.raises(ValueError, match="iterations"):
        probe.event_loop_latency(iterations=0)


def test_event_loop_latency_rejects_a_sample_count_that_would_freeze_the_gui(
    qapp: QtWidgets.QApplication, registry: RefRegistry
) -> None:
    """Event loop latency rejects a sample count that would freeze the GUI."""
    with pytest.raises(ValueError, match="iterations must be between"):
        TimingProbe(registry).event_loop_latency(iterations=MAX_SAMPLES + 1)

    with pytest.raises(ValueError, match="iterations must be between"):
        TimingProbe(registry).event_loop_latency(iterations=float("nan"))


def test_paint_time_rejects_a_repaint_count_that_would_freeze_the_gui(
    qapp: QtWidgets.QApplication, sample_window: QtWidgets.QMainWindow, registry: RefRegistry
) -> None:
    """Paint time rejects a repaint count that would freeze the GUI."""
    ref = registry.register(sample_window)

    with pytest.raises(ValueError, match="repaints must be between"):
        TimingProbe(registry).paint_time(ref, repaints=10**9)


def test_paint_time_returns_stats_or_note(
    qapp: QtWidgets.QApplication, sample_window: QtWidgets.QMainWindow, registry: RefRegistry
) -> None:
    """Paint time returns stats or note."""
    from qtpy_mcp.probe._qt import QtWidgets as _QtWidgets

    QPushButton = _QtWidgets.QPushButton
    button = sample_window.findChild(QPushButton, "IncrementButton")
    ref = registry.register(button, prefix="w")

    probe = TimingProbe(registry)
    result = probe.paint_time(ref, repaints=2, timeout_ms=1000)

    assert result["ref"] == ref

    if result["samples_ms"]:
        assert result["avg_ms"] >= 0.0
        assert "note" not in result
    else:
        assert "note" in result


def test_paint_time_rejects_non_widget_ref(registry: RefRegistry) -> None:
    """Paint time rejects non widget ref."""
    probe = TimingProbe(registry)
    ref = registry.register(object(), prefix="w")

    with pytest.raises(ValueError, match="is not a QWidget"):
        probe.paint_time(ref)


def test_paint_time_rejects_zero_repaints(
    qapp: QtWidgets.QApplication, sample_window: QtWidgets.QMainWindow, registry: RefRegistry
) -> None:
    """Paint time rejects zero repaints."""
    from qtpy_mcp.probe._qt import QtWidgets as _QtWidgets

    QPushButton = _QtWidgets.QPushButton
    button = sample_window.findChild(QPushButton, "IncrementButton")
    ref = registry.register(button, prefix="w")

    probe = TimingProbe(registry)

    with pytest.raises(ValueError, match="repaints"):
        probe.paint_time(ref, repaints=0)
