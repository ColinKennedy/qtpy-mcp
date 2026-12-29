"""Visual diffs and annotated highlights work in an application whose Python has no Pillow.

Nuke ships no Pillow, so with it missing these tools fall back to Qt's own ``QImage``. Here the
fallback is forced (``pillow_available`` is patched to ``False``) and checked against the Pillow
path with the same inputs, for a widget and for a QML item.
"""

from __future__ import annotations

import base64
import io
import os
from pathlib import Path

import pytest
from PIL import Image

from qtpy_mcp.reply_types import DiffReply

os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

from qtpy_mcp.probe import _qt_image
from qtpy_mcp.probe._qt import QT_BINDING, QtCore, QtGui, QtWidgets, native
from qtpy_mcp.probe._quick import quick_module
from qtpy_mcp.probe.evidence import VisualRegression, compute_diff
from qtpy_mcp.probe.highlight import Highlighter
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.screenshotter import Screenshotter

FIXTURES = Path(__file__).parent / "fixtures" / "qml"


needs_quick = pytest.mark.skipif(
    quick_module() is None or QT_BINDING == "PySide2",
    reason="QtQuick is not installed (or PySide2 offscreen Quick grabs abort)",
)


@pytest.fixture
def no_pillow(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make Pillow look unavailable."""
    monkeypatch.setattr("qtpy_mcp.probe.evidence.pillow_available", lambda: False)
    monkeypatch.setattr("qtpy_mcp.probe.highlight.pillow_available", lambda: False)


def _png(b64: str) -> Image.Image:
    return Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB")


def _qimage(width: int, height: int, colour: tuple[int, int, int]) -> QtGui.QImage:
    image = QtGui.QImage(width, height, QtGui.QImage.Format.Format_RGB32)
    image.fill(QtGui.QColor(*colour))

    return image


def _paint(
    image: QtGui.QImage, x: int, y: int, w: int, h: int, colour: tuple[int, int, int]
) -> QtGui.QImage:
    out = image.copy()
    painter = QtGui.QPainter(out)
    painter.fillRect(x, y, w, h, QtGui.QColor(*colour))
    painter.end()

    return out


def _diff(
    a: QtGui.QImage, b: QtGui.QImage, ignore_regions: list[list[int]] | None = None
) -> DiffReply:
    return _qt_image.diff_images(
        a, b, tolerance=0.0, pixel_threshold=30, ignore_regions=ignore_regions
    )


# wanna-split: ignore[WS204]
def test_qt_diff_counts_changed_pixels_like_pillow(qapp: QtWidgets.QApplication) -> None:
    """Qt diff counts changed pixels like Pillow."""
    base = _qimage(10, 10, (0, 0, 0))
    changed = _paint(base, 0, 0, 3, 3, (255, 255, 255))

    result = _diff(base, changed)
    reference = compute_diff(
        _png(_qt_image.encode_png(base)), _png(_qt_image.encode_png(changed)), tolerance=0.0
    )

    assert result["diff_pixel_count"] == reference["diff_pixel_count"] == 9
    assert result["diff_ratio"] == reference["diff_ratio"]
    assert result["match"] is False
    overlay = _png(result["diff_image"])
    assert (255, 0, 0) == overlay.getpixel((0, 0))
    assert (0, 0, 0) == overlay.getpixel((9, 9))


def test_qt_diff_ignore_regions_threshold_and_size(qapp: QtWidgets.QApplication) -> None:
    """Qt diff ignore regions threshold and size."""
    base = _qimage(10, 10, (0, 0, 0))
    changed = _paint(base, 0, 0, 3, 3, (255, 255, 255))

    assert 0 == _diff(base, changed, ignore_regions=[[0, 0, 5, 5]])["diff_pixel_count"]
    faint = _paint(base, 0, 0, 3, 3, (5, 5, 5))
    assert 0 == _diff(base, faint)["diff_pixel_count"]
    assert _diff(base, _qimage(20, 10, (0, 0, 0)))["error"].startswith("size mismatch")

    with pytest.raises(ValueError, match="ignore_regions"):
        _diff(base, changed, ignore_regions=[[1, 2]])


# wanna-split: ignore[WS204]
def test_qt_border_matches_pillow_outline(qapp: QtWidgets.QApplication) -> None:
    """Qt border matches Pillow outline."""
    out = _qt_image.draw_border(_qimage(20, 12, (255, 255, 255)), (255, 0, 0), 2)
    image = _png(_qt_image.encode_png(out))

    assert (255, 0, 0) == image.getpixel((0, 0))
    assert (255, 0, 0) == image.getpixel((19, 11))
    assert (255, 0, 0) == image.getpixel((1, 5))
    assert (255, 255, 255) == image.getpixel((10, 6))


# wanna-split: ignore[WS204]
def test_widget_visual_diff_without_pillow(
    qapp: QtWidgets.QApplication,
    sample_window: QtWidgets.QMainWindow,
    registry: RefRegistry,
    evidence_dir: Path,
    no_pillow: None,
) -> None:
    """Widget visual diff without Pillow."""
    vr = VisualRegression(registry, Screenshotter(registry))

    first = vr.visual_diff("w", full_window=True)
    second = vr.visual_diff("w", full_window=True)

    assert first["baseline_created"] is True
    assert second["match"] is True
    assert 0.0 == second["diff_ratio"]
    assert Path(first["baseline_path"]).is_file()


def test_widget_highlight_without_pillow(
    qapp: QtWidgets.QApplication,
    sample_window: QtWidgets.QMainWindow,
    registry: RefRegistry,
    no_pillow: None,
) -> None:
    """Widget highlight without Pillow."""
    button = sample_window.findChild(QtWidgets.QPushButton, "IncrementButton")
    ref = registry.register(button, prefix="w")
    highlighter = Highlighter(registry, Screenshotter(registry))

    result = highlighter.highlight(ref, color="#ff0000", line_width=1, duration_ms=0, capture=True)

    image = _png(result["image"])
    assert (result["width"], result["height"]) == image.size
    assert (255, 0, 0) == image.getpixel((0, 0))
    highlighter.highlight_stop(result["highlight_id"])


def _pump(qapp: QtWidgets.QApplication, ms: int = 150) -> None:
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec() if hasattr(loop, "exec") else loop.exec_()
    qapp.processEvents()


@needs_quick
def test_qml_item_diff_and_highlight_without_pillow(
    qapp: QtWidgets.QApplication, registry: RefRegistry, evidence_dir: Path, no_pillow: None
) -> None:
    """QML item diff and highlight without Pillow."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    widget = native("QtQuickWidgets").QQuickWidget()
    widget.setSource(QtCore.QUrl.fromLocalFile(str(FIXTURES / "capture_item_root.qml")))
    widget.show()
    _pump(qapp)

    try:
        box = widget.rootObject().findChild(QtCore.QObject, "greenBox")
        ref = registry.register(box, "q")

        vr = VisualRegression(registry, Screenshotter(registry))
        assert vr.visual_diff("box", ref=ref)["baseline_created"] is True
        assert vr.visual_diff("box", ref=ref)["match"] is True
        box.setProperty("color", "#ff0000")
        _pump(qapp)
        changed = vr.visual_diff("box", ref=ref, tolerance=0.0)
        assert changed["match"] is False
        assert changed["diff_ratio"] > 0.5

        result = Highlighter(registry, Screenshotter(registry)).highlight(
            ref, color="#0000ff", line_width=1, duration_ms=0, capture=True
        )
        assert (0, 0, 255) == _png(result["image"]).getpixel((0, 0))
    finally:
        widget.close()
        widget.deleteLater()
