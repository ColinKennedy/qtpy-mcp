"""Tests for the highlight module: on-screen box + annotated screenshot of a widget."""

from __future__ import annotations

import base64
import io

import pytest
from PIL import Image

from qtpy_mcp.probe._qt import QtWidgets
from qtpy_mcp.probe.highlight import MAX_LINE_WIDTH_PX, Highlighter, box_rect
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.screenshotter import Screenshotter


def test_box_rect_pads_around_widget() -> None:
    """Padding grows the box on every side."""
    x, y, w, h = box_rect(10, 20, 100, 50, padding=2)

    assert (x, y, w, h) == (8, 18, 104, 54)


def test_box_rect_zero_padding() -> None:
    """Zero padding leaves the box unchanged."""
    assert box_rect(10, 20, 100, 50, padding=0) == (10, 20, 100, 50)


def test_highlight_returns_annotated_image(
    qapp: QtWidgets.QApplication, sample_window: QtWidgets.QMainWindow, registry: RefRegistry
) -> None:
    """The reply carries an image of the reported size with the outline drawn on it."""
    from qtpy_mcp.probe._qt import QtWidgets as _QtWidgets

    QPushButton = _QtWidgets.QPushButton
    button = sample_window.findChild(QPushButton, "IncrementButton")
    ref = registry.register(button, prefix="w")

    screenshotter = Screenshotter(registry)
    highlighter = Highlighter(registry, screenshotter)

    result = highlighter.highlight(ref, color="#ff0000", line_width=1, duration_ms=0, capture=True)

    assert "image" in result
    decoded = base64.b64decode(result["image"])
    img = Image.open(io.BytesIO(decoded)).convert("RGB")
    assert img.size == (result["width"], result["height"])
    # line_width=1 keeps the inset at 0, so the outline is drawn right at the image edge.
    assert img.getpixel((0, 0)) == (255, 0, 0)

    highlighter.highlight_stop(result["highlight_id"])


def test_highlight_without_capture_omits_image(
    qapp: QtWidgets.QApplication, sample_window: QtWidgets.QMainWindow, registry: RefRegistry
) -> None:
    """``capture=False`` returns no image."""
    from qtpy_mcp.probe._qt import QtWidgets as _QtWidgets

    QPushButton = _QtWidgets.QPushButton
    button = sample_window.findChild(QPushButton, "IncrementButton")
    ref = registry.register(button, prefix="w")

    screenshotter = Screenshotter(registry)
    highlighter = Highlighter(registry, screenshotter)

    result = highlighter.highlight(ref, duration_ms=0, capture=False)

    assert "image" not in result
    highlighter.highlight_stop(result["highlight_id"])


def test_highlight_stop_removes_overlay(
    qapp: QtWidgets.QApplication, sample_window: QtWidgets.QMainWindow, registry: RefRegistry
) -> None:
    """Stopping removes the overlay once; a second stop reports failure."""
    from qtpy_mcp.probe._qt import QtWidgets as _QtWidgets

    QPushButton = _QtWidgets.QPushButton
    button = sample_window.findChild(QPushButton, "IncrementButton")
    ref = registry.register(button, prefix="w")

    screenshotter = Screenshotter(registry)
    highlighter = Highlighter(registry, screenshotter)
    result = highlighter.highlight(ref, duration_ms=0, capture=False)

    stop_result = highlighter.highlight_stop(result["highlight_id"])
    assert stop_result["ok"] is True

    second_stop = highlighter.highlight_stop(result["highlight_id"])
    assert second_stop["ok"] is False


def test_highlight_invalid_color_raises(
    qapp: QtWidgets.QApplication, sample_window: QtWidgets.QMainWindow, registry: RefRegistry
) -> None:
    """An unknown colour name raises ``ValueError``."""
    from qtpy_mcp.probe._qt import QtWidgets as _QtWidgets

    QPushButton = _QtWidgets.QPushButton
    button = sample_window.findChild(QPushButton, "IncrementButton")
    ref = registry.register(button, prefix="w")

    screenshotter = Screenshotter(registry)
    highlighter = Highlighter(registry, screenshotter)

    with pytest.raises(ValueError, match="Invalid color"):
        highlighter.highlight(ref, color="not-a-real-color", duration_ms=0)


@pytest.mark.parametrize(
    "kwargs",
    [{"line_width": 10**18}, {"line_width": MAX_LINE_WIDTH_PX + 1}, {"duration_ms": 10**18}],
    ids=["huge-pen", "wide-pen", "huge-duration"],
)
def test_highlight_rejects_values_qt_cannot_take_before_showing_an_overlay(
    qapp: QtWidgets.QApplication,
    sample_window: QtWidgets.QMainWindow,
    registry: RefRegistry,
    kwargs: dict[str, int],
) -> None:
    """Out-of-range arguments raise before any overlay window becomes visible."""
    highlighter = Highlighter(registry, Screenshotter(registry))
    ref = registry.register(sample_window, prefix="w")
    before = {w for w in qapp.topLevelWidgets() if w.isVisible()}

    with pytest.raises(ValueError, match="must be"):
        highlighter.highlight(ref, capture=False, **kwargs)

    assert {w for w in qapp.topLevelWidgets() if w.isVisible()} == before


def test_highlight_non_widget_ref_raises(registry: RefRegistry) -> None:
    """Highlighting a ref that is not a widget, item or window raises."""
    screenshotter = Screenshotter(registry)
    highlighter = Highlighter(registry, screenshotter)
    ref = registry.register(object(), prefix="w")

    with pytest.raises(ValueError, match="not a widget, QML item or window"):
        highlighter.highlight(ref, duration_ms=0)
