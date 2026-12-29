"""Tests for the timing module: best-effort paint time and event-loop latency."""

from __future__ import annotations

import pytest

from qtpy_mcp.probe._qt import QtCore, QtWidgets
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.timing import MAX_SAMPLES, TimingProbe
from qtpy_mcp.reply_types import PaintTimeReply, StatsReply


def _expect_three_samples(result: StatsReply) -> None:
    """Expect three samples."""
    assert result["iterations"] == 3
    assert len(result["samples_ms"]) == 3
    assert result["avg_ms"] >= 0.0


def test_event_loop_latency_returns_stats(
    qapp: QtWidgets.QApplication, registry: RefRegistry
) -> None:
    """Event loop latency returns stats."""
    probe = TimingProbe(registry)

    result = probe.event_loop_latency(iterations=3, timeout_ms=1000)

    _expect_three_samples(result)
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


def _time_button_paint(
    registry: RefRegistry, sample_window: QtWidgets.QMainWindow
) -> tuple[str, PaintTimeReply]:
    """Time two repaints of the sample window's button; returns its ref and the reply."""
    ref = _register_increment_button(registry, sample_window)
    probe = TimingProbe(registry)

    return ref, probe.paint_time(ref, repaints=2, timeout_ms=1000)


def test_paint_time_returns_stats_or_note(
    qapp: QtWidgets.QApplication, sample_window: QtWidgets.QMainWindow, registry: RefRegistry
) -> None:
    """Paint time returns stats or note."""
    ref, result = _time_button_paint(registry, sample_window)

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


def _increment_button(sample_window: QtWidgets.QMainWindow) -> QtCore.QObject:
    """The sample window's ``IncrementButton``."""
    from qtpy_mcp.probe._qt import QtWidgets as _QtWidgets

    QPushButton = _QtWidgets.QPushButton

    return sample_window.findChild(QPushButton, "IncrementButton")


def _register_increment_button(registry: RefRegistry, sample_window: QtWidgets.QMainWindow) -> str:
    """Register the sample window's button and return its ref."""
    button = _increment_button(sample_window)

    return registry.register(button, prefix="w")


def test_paint_time_rejects_zero_repaints(
    qapp: QtWidgets.QApplication, sample_window: QtWidgets.QMainWindow, registry: RefRegistry
) -> None:
    """Paint time rejects zero repaints."""
    ref = _register_increment_button(registry, sample_window)

    probe = TimingProbe(registry)

    with pytest.raises(ValueError, match="repaints"):
        probe.paint_time(ref, repaints=0)
