"""Tests for the Screenshotter module."""

import base64
import re
from collections.abc import Sequence

from qtpy_mcp.json_types import JsonObject
from qtpy_mcp.probe._qt import QtGui

_REF_PATTERN = re.compile(r"\[ref=([^\]]+)\]")


def _snapshot_and_find_ref(introspector, name):
    tree = introspector.snapshot()["tree"]

    for row in tree.splitlines():
        if name not in row:
            continue

        match = _REF_PATTERN.search(row)

        if match:
            return match.group(1)

    raise ValueError(f"Widget '{name}' not found in snapshot")


def test_screenshot_full_window(qapp, sample_window, introspector, screenshotter):
    """Screenshot full window."""
    introspector.snapshot()  # populate registry
    result = screenshotter.screenshot(full_window=True)
    assert result["width"] > 0
    assert result["height"] > 0
    png_bytes = base64.b64decode(result["image"])
    assert png_bytes[:4] == b"\x89PNG"


def test_screenshot_specific_widget(qapp, sample_window, introspector, screenshotter):
    """Screenshot specific widget."""
    ref = _snapshot_and_find_ref(introspector, "SearchField")
    result = screenshotter.screenshot(ref=ref)
    assert result["width"] > 0
    assert result["height"] > 0
    png_bytes = base64.b64decode(result["image"])
    assert png_bytes[:4] == b"\x89PNG"


def test_screenshot_graphics_view(qapp, sample_window, introspector, screenshotter):
    """Screenshot graphics view."""
    ref = _snapshot_and_find_ref(introspector, "TestGraphicsView")
    result = screenshotter.screenshot(ref=ref)
    assert result["width"] > 0
    assert result["height"] > 0


def _expect_scaled_png(result: JsonObject) -> None:
    """Expect scaled png."""
    assert result["width"] <= 100
    assert result["height"] <= 100
    assert result["format"] == "png"


def test_screenshot_with_max_size(qapp, sample_window, introspector, screenshotter):
    """Screenshot with max size."""
    introspector.snapshot()
    result = screenshotter.screenshot(full_window=True, max_width=100, max_height=100)
    _expect_scaled_png(result)


def test_screenshot_jpeg_format(qapp, sample_window, introspector, screenshotter):
    """Screenshot jpeg format."""
    introspector.snapshot()
    result = screenshotter.screenshot(full_window=True, format="jpeg")
    assert result["format"] == "jpeg"
    img_bytes = base64.b64decode(result["image"])
    assert img_bytes[:2] == b"\xff\xd8"


def _paint_two_colors(colors: Sequence[str]) -> tuple[QtGui.QPainter, QtGui.QPixmap]:
    """A pixmap split between two colours, and its open painter."""
    from qtpy_mcp.probe._qt import QtCore, QtGui

    pixmap = QtGui.QPixmap(40, 40)
    pixmap.fill(QtGui.QColor(colors[0]))
    painter = QtGui.QPainter(pixmap)
    painter.fillRect(QtCore.QRect(0, 0, 20, 40), QtGui.QColor(colors[-1]))

    return painter, pixmap


def _filled_pixmap(colors):
    painter, pixmap = _paint_two_colors(colors)
    painter.end()

    return pixmap


def test_black_native_grab_falls_back_to_screen(qapp, sample_window, monkeypatch):
    """A visible top-level whose Qt render is all black reports the screen capture instead."""
    from qtpy_mcp.probe import _capture

    sample_window.show()
    monkeypatch.setattr(sample_window, "grab", lambda *a: _filled_pixmap(["black"]))
    monkeypatch.setattr(_capture, "_screen_pixmap", lambda w: _filled_pixmap(["red", "blue"]))
    _pixmap, method = _capture.grab_target_with_method(sample_window)
    assert method == "screen"


def test_legitimately_black_widget_stays_render(qapp, sample_window, monkeypatch):
    """If the screen is uniform too, the black render is kept (legitimate content)."""
    from qtpy_mcp.probe import _capture

    sample_window.show()
    monkeypatch.setattr(sample_window, "grab", lambda *a: _filled_pixmap(["black"]))
    monkeypatch.setattr(_capture, "_screen_pixmap", lambda w: _filled_pixmap(["black"]))
    _pixmap, method = _capture.grab_target_with_method(sample_window)
    assert method == "render"


def _show_child_panel(qapp, sample_window):
    from qtpy_mcp.probe._qt import QtWidgets

    sample_window.show()
    qapp.processEvents()
    panel = QtWidgets.QWidget(sample_window)
    panel.setGeometry(10, 20, 60, 40)
    panel.show()
    qapp.processEvents()

    return panel


def test_black_child_widget_falls_back_to_the_screen_rect(qapp, sample_window, monkeypatch):
    """A GL child widget (Maya's 3D viewport) renders black: capture its rect from the screen."""
    from qtpy_mcp.probe import _capture
    from qtpy_mcp.probe._qt import QtCore

    panel = _show_child_panel(qapp, sample_window)
    asked = []

    class FakeScreen:
        """A screen with canned grabs."""

        def grabWindow(self, wid, *rect):
            """Return a canned screen grab."""
            asked.append(rect)

            return _filled_pixmap(["red", "blue"])

    monkeypatch.setattr(panel, "grab", lambda *a: _filled_pixmap(["black"]))
    monkeypatch.setattr(sample_window.windowHandle(), "screen", lambda: FakeScreen())
    pixmap, method = _capture.grab_target_with_method(panel)

    assert method == "screen"
    assert not pixmap.isNull()
    assert asked == [(10, 20, 60, 40)]
    assert QtCore.QPoint(*asked[0][:2]) == panel.mapTo(sample_window, QtCore.QPoint(0, 0))


def test_black_child_widget_over_black_screen_stays_render(qapp, sample_window, monkeypatch):
    """Black child widget over black screen stays render."""
    from qtpy_mcp.probe import _capture

    panel = _show_child_panel(qapp, sample_window)

    class FakeScreen:
        """A screen with canned grabs."""

        def grabWindow(self, wid, *rect):
            """Return a canned screen grab."""
            return _filled_pixmap(["black"])

    monkeypatch.setattr(panel, "grab", lambda *a: _filled_pixmap(["black"]))
    monkeypatch.setattr(sample_window.windowHandle(), "screen", lambda: FakeScreen())

    assert _capture.grab_target_with_method(panel)[1] == "render"


def test_flat_coloured_child_widget_is_not_replaced_by_the_screen(qapp, sample_window, monkeypatch):
    """An ordinary one-colour panel must keep its render: the screen may show a window above it."""
    from qtpy_mcp.probe import _capture
    from qtpy_mcp.probe._qt import QtGui

    panel = _show_child_panel(qapp, sample_window)
    green = QtGui.QPixmap(60, 40)
    green.fill(QtGui.QColor("green"))

    class FakeScreen:
        """A screen with canned grabs."""

        def grabWindow(self, wid, *rect):
            """Return a canned screen grab."""
            return _filled_pixmap(["red", "blue"])

    monkeypatch.setattr(panel, "grab", lambda *a: green)
    monkeypatch.setattr(sample_window.windowHandle(), "screen", lambda: FakeScreen())

    assert _capture.grab_target_with_method(panel)[1] == "render"
