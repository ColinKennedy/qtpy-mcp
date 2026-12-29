"""Tests for the evidence module: visual regression (baseline, diff, tolerance, ignore regions)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from qtpy_mcp.probe._qt import QT_BINDING, QtWidgets
from qtpy_mcp.probe.evidence import VisualRegression, compute_diff
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.screenshotter import Screenshotter


def _solid(color: tuple[int, int, int], size: tuple[int, int] = (10, 10)) -> Image.Image:
    return Image.new("RGB", size, color)


def _with_patch(
    base: Image.Image, box: tuple[int, int, int, int], color: tuple[int, int, int]
) -> Image.Image:
    """A copy of ``base`` with ``box`` (x0, y0, x1, y1) painted ``color``."""
    img = base.copy()

    for x in range(box[0], box[2]):
        for y in range(box[1], box[3]):
            img.putpixel((x, y), color)

    return img


# --- compute_diff: pure, numeric, no Qt ---


# wanna-split: ignore[WS204]
def test_compute_diff_identical_images_match() -> None:
    """Compute diff identical images match."""
    a = _solid((10, 20, 30))
    b = _solid((10, 20, 30))
    result = compute_diff(a, b)

    assert result["match"] is True
    assert result["diff_ratio"] == 0.0
    assert result["diff_pixel_count"] == 0
    assert result["total_pixels"] == 100
    assert "diff_image" in result


# wanna-split: ignore[WS204]
def test_compute_diff_counts_differing_pixels_exactly() -> None:
    """A 10x10 image with a 3x3 patch changed should report exactly 9/100 different."""
    base = _solid((0, 0, 0))
    changed = _with_patch(base, (0, 0, 3, 3), (255, 255, 255))

    result = compute_diff(base, changed, tolerance=0.0, pixel_threshold=30)

    assert result["diff_pixel_count"] == 9
    assert result["total_pixels"] == 100
    assert result["diff_ratio"] == 9 / 100
    assert result["match"] is False  # 0.09 > tolerance 0.0


def test_compute_diff_within_tolerance_matches() -> None:
    """Compute diff within tolerance matches."""
    base = _solid((0, 0, 0))
    changed = _with_patch(base, (0, 0, 3, 3), (255, 255, 255))

    result = compute_diff(base, changed, tolerance=0.1, pixel_threshold=30)

    assert result["diff_ratio"] == 9 / 100
    assert result["match"] is True  # 0.09 <= tolerance 0.1


def test_compute_diff_pixel_threshold_ignores_small_differences() -> None:
    """A barely-different patch (channel diff below pixel_threshold) should not count."""
    base = _solid((100, 100, 100))
    changed = _with_patch(base, (0, 0, 3, 3), (105, 100, 100))  # sum diff = 5

    result = compute_diff(base, changed, tolerance=0.0, pixel_threshold=30)

    assert result["diff_pixel_count"] == 0
    assert result["match"] is True


def test_compute_diff_ignore_regions_excludes_patch() -> None:
    """Compute diff ignore regions excludes patch."""
    base = _solid((0, 0, 0))
    changed = _with_patch(base, (0, 0, 3, 3), (255, 255, 255))

    result = compute_diff(
        base, changed, tolerance=0.0, pixel_threshold=30, ignore_regions=[[0, 0, 3, 3]]
    )

    assert result["diff_pixel_count"] == 0
    assert result["match"] is True


def test_compute_diff_invalid_ignore_region_raises() -> None:
    """Compute diff invalid ignore region raises."""
    base = _solid((0, 0, 0))
    changed = _solid((0, 0, 0))

    with pytest.raises(ValueError, match="x, y, width, height"):
        compute_diff(base, changed, ignore_regions=[[0, 0, 3]])  # missing height


# wanna-split: ignore[WS204]
def test_compute_diff_size_mismatch_reports_error() -> None:
    """Compute diff size mismatch reports error."""
    a = _solid((0, 0, 0), size=(10, 10))
    b = _solid((0, 0, 0), size=(20, 10))

    result = compute_diff(a, b)

    assert result["match"] is False
    assert "size mismatch" in result["error"]
    assert result["diff_ratio"] == 1.0


def test_compute_diff_rejects_out_of_range_tolerance() -> None:
    """Compute diff rejects out of range tolerance."""
    a = _solid((0, 0, 0))
    b = _solid((0, 0, 0))

    with pytest.raises(ValueError, match="tolerance"):
        compute_diff(a, b, tolerance=1.5)


# wanna-split: ignore[WS201, WS204]
def test_compute_diff_image_is_valid_png() -> None:
    """Compute diff image is valid PNG."""
    base = _solid((0, 0, 0))
    changed = _with_patch(base, (0, 0, 3, 3), (255, 255, 255))

    result = compute_diff(base, changed)

    import base64
    import io

    decoded = base64.b64decode(result["diff_image"])
    diff_img = Image.open(io.BytesIO(decoded))
    assert diff_img.format == "PNG"
    assert diff_img.size == (10, 10)
    # The changed patch should be highlighted red in the diff image.
    assert diff_img.convert("RGB").getpixel((0, 0)) == (255, 0, 0)
    # An untouched pixel should keep the "current" image's color.
    assert diff_img.convert("RGB").getpixel((9, 9)) == (0, 0, 0)


# --- VisualRegression: baseline save + diff, through real Qt widgets ---


# wanna-split: ignore[WS204]
def test_visual_baseline_save_writes_file(
    qapp: QtWidgets.QApplication,
    sample_window: QtWidgets.QMainWindow,
    registry: RefRegistry,
    evidence_dir: Path,
) -> None:
    """Visual baseline save writes file."""
    screenshotter = Screenshotter(registry)
    vr = VisualRegression(registry, screenshotter)

    result = vr.visual_baseline_save("main-window", full_window=True)

    assert Path(result["path"]).is_file()
    assert result["width"] > 0
    assert result["height"] > 0


# wanna-split: ignore[WS204]
def test_visual_diff_first_run_creates_baseline(
    qapp: QtWidgets.QApplication,
    sample_window: QtWidgets.QMainWindow,
    registry: RefRegistry,
    evidence_dir: Path,
) -> None:
    """Visual diff first run creates baseline."""
    screenshotter = Screenshotter(registry)
    vr = VisualRegression(registry, screenshotter)

    result = vr.visual_diff("first-run", full_window=True)

    assert result["match"] is True
    assert result["baseline_created"] is True
    assert Path(result["baseline_path"]).is_file()


# wanna-split: ignore[WS201, WS204]
def test_visual_diff_matches_unchanged_window(
    qapp: QtWidgets.QApplication,
    sample_window: QtWidgets.QMainWindow,
    registry: RefRegistry,
    evidence_dir: Path,
) -> None:
    """Visual diff matches unchanged window."""
    screenshotter = Screenshotter(registry)
    vr = VisualRegression(registry, screenshotter)

    vr.visual_baseline_save("steady-window", full_window=True)
    result = vr.visual_diff("steady-window", full_window=True)

    assert result["match"] is True
    assert result["diff_ratio"] == 0.0
    assert result["baseline_created"] is False


@pytest.mark.skipif(
    QT_BINDING == "PySide2",
    reason="PySide2's offscreen grab does not repaint the changed label reliably",
)
# wanna-split: ignore[WS201]
def test_visual_diff_detects_changed_widget(
    qapp: QtWidgets.QApplication,
    sample_window: QtWidgets.QMainWindow,
    registry: RefRegistry,
    evidence_dir: Path,
) -> None:
    """Visual diff detects changed widget."""
    screenshotter = Screenshotter(registry)
    vr = VisualRegression(registry, screenshotter)

    vr.visual_baseline_save("label-text", ref=None, full_window=False)

    from qtpy_mcp.probe._qt import QtWidgets as _QtWidgets

    QLabel = _QtWidgets.QLabel
    counter_label = sample_window.findChild(QLabel, "CounterLabel")
    counter_label.setText("Count: 999999")
    counter_label.resize(counter_label.sizeHint())
    qapp.processEvents()

    result = vr.visual_diff("label-text", tolerance=0.0, pixel_threshold=10)

    assert result["match"] is False
    assert result["diff_ratio"] > 0.0


# wanna-split: ignore[WS201, WS204]
def test_visual_diff_update_baseline_overwrites(
    qapp: QtWidgets.QApplication,
    sample_window: QtWidgets.QMainWindow,
    registry: RefRegistry,
    evidence_dir: Path,
) -> None:
    """Visual diff update baseline overwrites."""
    screenshotter = Screenshotter(registry)
    vr = VisualRegression(registry, screenshotter)

    vr.visual_baseline_save("overwrite-me", full_window=True)
    result = vr.visual_diff("overwrite-me", full_window=True, update_baseline=True)

    assert result["match"] is True
    assert result["baseline_updated"] is True
    assert result["baseline_created"] is False
