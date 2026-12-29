"""Screenshots, GIF frames, highlight, visual diff and annotation for QML targets."""

from __future__ import annotations

import base64
import io
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Protocol

import pytest
from PIL import Image

from qtpy_mcp.probe._qt import QtWidgets

os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

from qtpy_mcp.probe._qt import QT_BINDING, QtCore, QtGui, native
from qtpy_mcp.probe._quick import quick_module
from qtpy_mcp.probe.evidence import VisualRegression
from qtpy_mcp.probe.highlight import Highlighter
from qtpy_mcp.probe.recording import RecordingManager, _grab_png
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.screenshotter import Screenshotter
from qtpy_mcp.probe.spatial import SpatialInspector
from qtpy_mcp.reply_types import ScreenshotReply

FIXTURES = Path(__file__).parent / "fixtures" / "qml"

pytestmark = [
    pytest.mark.skipif(quick_module() is None, reason=f"{QT_BINDING}.QtQuick is not installed"),
    pytest.mark.skipif(
        QT_BINDING == "PySide2",
        reason="PySide2 offscreen Quick grabs abort the process and poison later tests",
    ),
]


class _QuickHost(Protocol):
    """The part of ``QQuickView`` and ``QQuickWidget`` that these tests use."""

    def rootObject(self) -> QtCore.QObject: ...


def _pump(qapp: QtWidgets.QApplication, ms: int = 50) -> None:
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec() if hasattr(loop, "exec") else loop.exec_()
    qapp.processEvents()


def _decode(shot: ScreenshotReply) -> Image.Image:
    return Image.open(io.BytesIO(base64.b64decode(shot["image"]))).convert("RGB")


def _find(root: QtCore.QObject, name: str) -> QtCore.QObject:
    found = root.findChild(QtCore.QObject, name)
    assert found is not None, name

    return found


@pytest.fixture
def registry() -> RefRegistry:
    """Provide a fresh ref registry."""
    return RefRegistry()


@pytest.fixture
def scene(qapp: QtWidgets.QApplication) -> Iterator[QtGui.QWindow]:
    """The ApplicationWindow fixture, shown (QQuickWindow root)."""
    qml = native("QtQml")
    engine = qml.QQmlApplicationEngine()
    engine.load(QtCore.QUrl.fromLocalFile(str(FIXTURES / "capture_scene.qml")))
    _pump(qapp, 150)
    roots = engine.rootObjects()
    assert roots, "capture_scene.qml failed to load"
    window = roots[0]
    window.show()
    _pump(qapp, 150)

    yield window
    window.close()
    engine.deleteLater()
    _pump(qapp)


@pytest.fixture
def quick_widget(qapp: QtWidgets.QApplication) -> Iterator[_QuickHost]:
    """Show a QQuickWidget with the capture test scene."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    qw = native("QtQuickWidgets").QQuickWidget()
    qw.setSource(QtCore.QUrl.fromLocalFile(str(FIXTURES / "capture_item_root.qml")))
    qw.show()
    _pump(qapp, 150)
    assert qw.rootObject() is not None, "capture_item_root.qml failed to load"

    yield qw
    qw.close()
    qw.deleteLater()


@pytest.fixture
def quick_view(qapp: QtWidgets.QApplication) -> Iterator[_QuickHost]:
    """Show a QQuickView with the capture test scene."""
    view = native("QtQuick").QQuickView()
    view.setSource(QtCore.QUrl.fromLocalFile(str(FIXTURES / "capture_item_root.qml")))
    view.show()
    _pump(qapp, 150)
    assert view.rootObject() is not None

    yield view
    view.close()
    view.deleteLater()
    _pump(qapp)


def _center(img: Image.Image) -> tuple[int, int, int]:
    return img.getpixel((img.width // 2, img.height // 2))  # type: ignore[return-value]


def test_screenshot_quick_item_is_cropped_and_correct(
    registry: RefRegistry, scene: QtGui.QWindow, qapp: QtWidgets.QApplication
) -> None:
    """Screenshot quick item is cropped and correct."""
    ref = registry.register(_find(scene, "redBox"), "q")
    shot = Screenshotter(registry).screenshot(ref=ref)
    assert (shot["width"], shot["height"]) == (100, 80)
    r, g, b = _center(_decode(shot))
    assert r > 200 and g < 60 and b < 60


def test_screenshot_quick_window_ref(registry: RefRegistry, scene: QtGui.QWindow) -> None:
    """Screenshot quick window ref."""
    ref = registry.register(scene)
    shot = Screenshotter(registry).screenshot(ref=ref)
    assert (shot["width"], shot["height"]) == (320, 240)


def test_screenshot_default_target_is_quick_window(
    registry: RefRegistry, scene: QtGui.QWindow
) -> None:
    """Screenshot default target is quick window."""
    # No widgets are visible: the default must fall back to the visible Quick window.
    shot = Screenshotter(registry).screenshot()
    assert shot["width"] > 0
    shot = Screenshotter(registry).screenshot(full_window=True, format="jpeg")
    assert "jpeg" == shot["format"]


def test_screenshot_quick_widget_and_view(
    registry: RefRegistry, quick_widget: _QuickHost, quick_view: _QuickHost
) -> None:
    """Screenshot quick widget and view."""
    shots = Screenshotter(registry)
    w = shots.screenshot(ref=registry.register(quick_widget))
    v = shots.screenshot(ref=registry.register(quick_view))
    assert (w["width"], w["height"]) == (200, 120)
    assert (v["width"], v["height"]) == (200, 120)
    item = shots.screenshot(ref=registry.register(quick_widget.rootObject(), "q"))
    assert (item["width"], item["height"]) == (200, 120)


def test_screenshot_rejects_non_visual_ref(registry: RefRegistry, scene: QtGui.QWindow) -> None:
    """Screenshot rejects non visual ref."""
    ref = registry.register(QtCore.QObject())

    with pytest.raises(ValueError, match="not a widget, QML item or window"):
        Screenshotter(registry).screenshot(ref=ref)


def test_screenshot_hidden_window_errors(registry: RefRegistry, scene: QtGui.QWindow) -> None:
    """Screenshot hidden window errors."""
    ref = registry.register(_find(scene, "redBox"), "q")
    scene.hide()

    with pytest.raises(ValueError, match="not visible"):
        Screenshotter(registry).screenshot(ref=ref)


def test_gif_frames_from_quick_item_show_animation(
    registry: RefRegistry, scene: QtGui.QWindow, qapp: QtWidgets.QApplication
) -> None:
    """GIF frames from quick item show animation."""
    box = _find(scene, "animBox")
    first, w, h = _grab_png(box)
    assert first[:4] == b"\x89PNG" and (w, h) == (60, 60)
    mgr = RecordingManager(registry)
    started = mgr.record_start(ref=registry.register(scene), fps=20, max_seconds=2, max_width=320)
    _pump(qapp, 400)
    result = mgr.record_stop(started["recording_id"])
    assert len(result["frames"]) >= 3
    assert "" == result["error"]
    frames = [
        Image.open(io.BytesIO(base64.b64decode(f["png"]))).convert("RGB") for f in result["frames"]
    ]
    assert any(f.tobytes() != frames[0].tobytes() for f in frames[1:]), "animation not captured"


def test_record_default_target_uses_quick_window(
    registry: RefRegistry, scene: QtGui.QWindow, qapp: QtWidgets.QApplication
) -> None:
    """Record default target uses quick window."""
    mgr = RecordingManager(registry)
    started = mgr.record_start(fps=10, max_seconds=1)
    result = mgr.record_stop(started["recording_id"])
    assert result["frames"] and result["width"] > 0


# wanna-split: ignore[WS204]
def test_highlight_quick_item_boxes_the_item(
    registry: RefRegistry, scene: QtGui.QWindow, qapp: QtWidgets.QApplication
) -> None:
    """Highlight quick item boxes the item."""
    hl = Highlighter(registry, Screenshotter(registry))
    ref = registry.register(_find(scene, "blueBox"), "q")
    result = hl.highlight(ref, color="#00ff00", line_width=4, duration_ms=0)
    img = _decode(result)
    assert (img.width, img.height) == (100, 80)
    assert (0, 255, 0) == img.getpixel((3, 40))  # border drawn on the left edge
    assert {"ok": True} == hl.highlight_stop(result["highlight_id"])


def test_highlight_quick_item_rejects_a_pen_qt_cannot_take(
    registry: RefRegistry, scene: QtGui.QWindow, qapp: QtWidgets.QApplication
) -> None:
    """Highlight quick item rejects a pen Qt cannot take."""
    hl = Highlighter(registry, Screenshotter(registry))
    ref = registry.register(_find(scene, "blueBox"), "q")

    with pytest.raises(ValueError, match="line_width must be between"):
        hl.highlight(ref, line_width=10**18, duration_ms=0)


def test_visual_diff_quick_item(
    registry: RefRegistry,
    scene: QtGui.QWindow,
    qapp: QtWidgets.QApplication,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Visual diff quick item."""
    monkeypatch.setenv("QTPY_MCP_EVIDENCE_DIR", str(tmp_path))
    vr = VisualRegression(registry, Screenshotter(registry))
    ref = registry.register(_find(scene, "redBox"), "q")
    assert vr.visual_diff("red", ref=ref)["baseline_created"] is True
    assert vr.visual_diff("red", ref=ref)["match"] is True
    _find(scene, "redBox").setProperty("color", "#00ff00")
    _pump(qapp, 100)
    again = vr.visual_diff("red", ref=ref)
    assert again["match"] is False
    assert again["diff_ratio"] > 0.9


def test_annotated_quick_window_lists_items(registry: RefRegistry, scene: QtGui.QWindow) -> None:
    """Annotated quick window lists items."""
    spatial = SpatialInspector(registry, finder=None)
    result = spatial.screenshot_annotated(ref=registry.register(scene))
    assert result["width"] == 320 and result["height"] == 240
    classes = {e["objectName"] for e in result["legend"]}
    assert {"redBox", "okButton", "blueLabel"} <= classes
    assert all(e["ref"].startswith("q") for e in result["legend"])
    texts = {e["text"] for e in result["legend"]}
    assert {"OK", "Blue"} <= texts


# wanna-split: ignore[WS201]
def test_annotated_quick_widget_skips_hidden(
    registry: RefRegistry, quick_widget: _QuickHost
) -> None:
    """Annotated quick widget skips hidden."""
    spatial = SpatialInspector(registry, finder=None)
    result = spatial.screenshot_annotated(ref=registry.register(quick_widget))
    names = {e["objectName"] for e in result["legend"]}
    assert {"greenBox", "caption"} == names


def test_annotated_default_falls_back_to_quick_window(
    registry: RefRegistry, quick_view: _QuickHost
) -> None:
    """Annotated default falls back to quick window."""
    spatial = SpatialInspector(registry, finder=None)
    result = spatial.screenshot_annotated()
    assert {"greenBox", "caption"} == {e["objectName"] for e in result["legend"]}


@pytest.fixture(params=["view", "widget"])
def transformed(
    request: pytest.FixtureRequest, qapp: QtWidgets.QApplication
) -> Iterator[_QuickHost]:
    """``capture_transformed.qml`` in a QQuickView and in a QQuickWidget."""
    url = QtCore.QUrl.fromLocalFile(str(FIXTURES / "capture_transformed.qml"))

    if request.param == "view":
        host = native("QtQuick").QQuickView()
        host.setSource(url)
    else:
        # NOTE: test fixture widget; a tooltip would change what the tools under test see.
        host = native("QtQuickWidgets").QQuickWidget()
        host.setSource(url)

    host.show()
    _pump(qapp, 150)
    assert host.rootObject() is not None

    yield host
    host.close()
    host.deleteLater()
    _pump(qapp)


def test_screenshot_scaled_quick_item_covers_its_drawn_area(
    registry: RefRegistry, transformed: _QuickHost
) -> None:
    """Screenshot scaled quick item covers its drawn area."""
    # A 50x50 item with ``scale: 2`` draws as 100x100; the crop used the unscaled 50x50.
    ref = registry.register(_find(transformed.rootObject(), "scaledBox"), "q")
    shot = Screenshotter(registry).screenshot(ref=ref)
    assert (shot["width"], shot["height"]) == (100, 100)
    img = _decode(shot)
    assert (255, 0, 0) == img.getpixel((2, 2))
    assert (255, 0, 0) == img.getpixel((97, 97))


def test_screenshot_rotated_quick_item_follows_the_rotation(
    registry: RefRegistry, transformed: _QuickHost
) -> None:
    """Screenshot rotated quick item follows the rotation."""
    # Rotated 90 degrees the 100x20 item draws as 20x100 elsewhere; the crop used to cover
    # the unrotated rect, which was white background.
    ref = registry.register(_find(transformed.rootObject(), "rotatedBox"), "q")
    shot = Screenshotter(registry).screenshot(ref=ref)
    assert (shot["width"], shot["height"]) == (20, 100)
    assert (0, 255, 0) == _center(_decode(shot))


def test_recording_downscale_averages_pixels_instead_of_dropping_them(
    qapp: QtWidgets.QApplication,
) -> None:
    """Recording downscale averages pixels instead of dropping them."""
    # Frames wider than ``max_width`` were shrunk with nearest-neighbour sampling, so thin
    # lines and text came out jagged or vanished; a smooth shrink averages them to grey.
    view = native("QtQuick").QQuickView()
    view.setSource(QtCore.QUrl.fromLocalFile(str(FIXTURES / "capture_stripes.qml")))
    view.show()
    _pump(qapp, 150)

    try:
        png, width, _ = _grab_png(view, max_width=100)
    finally:
        view.close()
        view.deleteLater()

    assert 100 == width
    img = Image.open(io.BytesIO(png)).convert("RGB")
    greys = [img.getpixel((x, 5))[0] for x in range(10, 90)]
    assert all(60 < g < 200 for g in greys), greys
