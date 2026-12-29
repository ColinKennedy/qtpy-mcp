"""Screenshot capture of widgets, QML items and windows -> PNG/JPEG -> base64."""

from __future__ import annotations

import base64
import os
from typing import TYPE_CHECKING

from qtpy_mcp.probe._capture import default_quick_window, grab_target_with_method, supported_target
from qtpy_mcp.probe._qt import (
    QtCore,
    QtWidgets,
    active_window,
    running_app,
    scoped,
    top_level_widgets,
)
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.reply_types import ScreenshotReply

if TYPE_CHECKING:
    from qtpy_mcp.probe._quick_protocols import QuickWindowLike

_QBuffer = QtCore.QBuffer
_QIODevice = scoped(QtCore.QIODevice)
_Qt = scoped(QtCore.Qt)
_QApplication = QtWidgets.QApplication
_QWidget = QtWidgets.QWidget


_FORMATS = {"PNG": "PNG", "JPEG": "JPEG", "JPG": "JPEG"}


def _clamp_env(name: str, default: int, lo: int, hi: int) -> int:
    return max(lo, min(int(os.getenv(name, str(default))), hi))


# Uses, or must run after, a definition above it, so it cannot move up.
_DEFAULT_SCREENSHOT_MAX_WIDTH = _clamp_env(  # colint: ignore[STY-004]
    "QTPY_MCP_SCREENSHOT_MAX_WIDTH", 1920, 1, 7680
)
_DEFAULT_SCREENSHOT_MAX_HEIGHT = _clamp_env(  # colint: ignore[STY-004]
    "QTPY_MCP_SCREENSHOT_MAX_HEIGHT", 1080, 1, 4320
)
_DEFAULT_JPEG_QUALITY = _clamp_env("QTPY_MCP_JPEG_QUALITY", 80, 1, 100)  # colint: ignore[STY-004]


# Uses, or must run after, a definition above it, so it cannot move up.
class Screenshotter:  # colint: ignore[STY-004]
    """Captures widget screenshots as base64-encoded images."""

    def __init__(self, registry: RefRegistry) -> None:
        """Resolve refs through the given registry."""
        self._registry = registry

    def _require_capturable(self, ref: str) -> object:
        """Resolve a ref that can be captured."""
        obj = self._registry.resolve_or_raise(ref)

        if not supported_target(obj):
            raise ValueError(
                f"Ref {ref} ({type(obj).__name__}) is not a widget, QML item or window"
            )

        return obj

    def _screenshot_target(self, full_window: bool, ref: str | None) -> object:
        """Choose what to capture from the ref and window flag."""
        if ref:
            widget = self._require_capturable(ref)
        elif full_window:
            widget = _largest_window()
        else:
            widget = _active_or_first_window()

        return widget

    def screenshot(
        self,
        ref: str | None = None,
        full_window: bool = False,
        max_width: int = _DEFAULT_SCREENSHOT_MAX_WIDTH,
        max_height: int = _DEFAULT_SCREENSHOT_MAX_HEIGHT,
        format: str = "png",
        quality: int = _DEFAULT_JPEG_QUALITY,
    ) -> ScreenshotReply:
        """Grab a widget (or full window) as a base64 image."""
        fmt = _checked_format(format)
        _check_quality(quality)

        if max_width < 1 or max_height < 1:
            raise ValueError(
                f"max_width and max_height must be at least 1, got {max_width}x{max_height}"
            )

        widget: object

        widget = self._screenshot_target(full_window, ref)

        pixmap, method = grab_target_with_method(widget)

        if pixmap.isNull():
            raise ValueError("grab() returned null pixmap")

        # Downscale if exceeds max dimensions
        if pixmap.width() > max_width or pixmap.height() > max_height:
            pixmap = pixmap.scaled(
                max_width,
                max_height,
                _Qt.AspectRatioMode.KeepAspectRatio,
                _Qt.TransformationMode.SmoothTransformation,
            )

        buf = _QBuffer()
        buf.open(_QIODevice.OpenModeFlag.WriteOnly)

        if fmt == "JPEG":
            pixmap.save(buf, "JPEG", quality)
        else:
            pixmap.save(buf, "PNG")

        img_bytes = bytes(buf.data())
        buf.close()

        b64 = base64.b64encode(img_bytes).decode("ascii")

        return {
            "image": b64,
            "width": pixmap.width(),
            "height": pixmap.height(),
            "format": fmt.lower(),
            "capture_method": method,
        }


def _checked_format(format: str) -> str:
    """The Qt image format name for ``format`` (png, jpeg or jpg); anything else is refused."""
    if format.upper() not in _FORMATS:
        raise ValueError(f"format must be 'png' or 'jpeg', got {format!r}")

    return _FORMATS[format.upper()]


def _check_quality(quality: int) -> None:
    """Refuse a JPEG ``quality`` outside 1-100."""
    if not 1 <= quality <= 100:
        raise ValueError(f"quality must be an integer from 1 to 100, got {quality!r}")


def _largest_window() -> QtWidgets.QWidget | QuickWindowLike:
    """Choose the largest visible window."""
    widget: QtWidgets.QWidget | QuickWindowLike | None
    app = running_app()

    if app is None:
        raise ValueError("No QApplication running")

    # Hosts keep zero-sized helper windows around; the real window is the biggest.
    windows = [w for w in top_level_widgets(app) if w.isVisible() and w.width() > 0]

    if windows:
        widget = max(windows, key=lambda w: w.width() * w.height())
    else:
        widget = default_quick_window()

        if not widget:
            raise ValueError("No visible top-level window")

    return widget


def _first_visible_window(app: QtWidgets.QApplication) -> QtWidgets.QWidget | QuickWindowLike:
    """Choose the first visible window."""
    windows = [w for w in top_level_widgets(app) if w.isVisible()]

    if windows:
        return windows[0]

    widget = default_quick_window()

    if widget is None:
        raise ValueError("No visible window")

    return widget


def _active_or_first_window() -> QtWidgets.QWidget | QuickWindowLike:
    """Choose the active window, else the first visible one."""
    app = running_app()

    if app is None:
        raise ValueError("No QApplication running")

    active = active_window(app)

    if active is not None:
        return active

    return _first_visible_window(app)
