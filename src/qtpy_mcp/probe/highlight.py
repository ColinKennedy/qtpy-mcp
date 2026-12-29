"""On-screen highlight: draws a box around a widget, QML item or window.

Two things happen on :meth:`Highlighter.highlight`:

1. A real, frameless, click-through overlay window is shown on screen around the
   widget's global rect, so a human (or a screen recording) can see what is being
   reasoned about. It auto-clears after ``duration_ms``.
2. Optionally (``capture=True``, the default) the same box is drawn onto a screenshot
   of the widget with Pillow and returned as an image — useful when the real screen
   isn't visible to whoever is driving the probe (headless CI, a remote app).

:func:`box_rect` is deliberately factored out and tiny: a future ``probe/spatial.py``
(numbered-box annotated screenshots, see docs/BUILD_PLAN.md PR1) should import it instead
of re-deriving widget-to-box geometry. No such module exists yet in this codebase.
"""

from __future__ import annotations

import base64
import io
import itertools
import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

from qtpy_mcp.probe import _qt_image
from qtpy_mcp.probe._activation import keep_active_window
from qtpy_mcp.probe._capture import global_rect, supported_target
from qtpy_mcp.probe._pillow import pillow_available
from qtpy_mcp.probe._qt import QtCore, QtGui, QtWidgets, scoped
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.screenshotter import Screenshotter
from qtpy_mcp.reply_types import HighlightReply, HighlightStopReply

if TYPE_CHECKING:
    from PIL import Image, ImageDraw

logger = logging.getLogger(__name__)

_Qt = scoped(QtCore.Qt)
_QRect = QtCore.QRect
_QTimer = QtCore.QTimer
_QColor = QtGui.QColor
_QPainter = QtGui.QPainter
_QPen = QtGui.QPen
_QWidget = QtWidgets.QWidget

__all__ = [
    "DEFAULT_COLOR",
    "DEFAULT_DURATION_MS",
    "DEFAULT_LINE_WIDTH_PX",
    "MAX_DURATION_MS",
    "MAX_LINE_WIDTH_PX",
    "Highlighter",
    "box_rect",
]

DEFAULT_COLOR = "#ff3b30"
DEFAULT_LINE_WIDTH_PX = 3
DEFAULT_DURATION_MS = 1500
_DEFAULT_PADDING_PX = 2
#: Limits that keep the values inside what Qt accepts: a pen wider than a C ``int`` raises from
#: ``paintEvent`` with the painter still active, which aborts the host when the overlay dies, and
#: a timer interval past ``INT_MAX`` raises after the overlay is already on screen.
MAX_LINE_WIDTH_PX = 100
MAX_DURATION_MS = 3_600_000


class _Overlay(_QWidget):
    """Frameless, click-through, translucent box drawn over a widget on screen."""

    def __init__(self, rect: QtCore.QRect, color: QtGui.QColor, line_width: int) -> None:
        flags = (
            _Qt.WindowType.FramelessWindowHint
            | _Qt.WindowType.WindowStaysOnTopHint
            | _Qt.WindowType.Tool
            | _Qt.WindowType.WindowTransparentForInput
            # WA_ShowWithoutActivating is only honoured at show time; Qt 5 still made the overlay
            # the active window on the next event pass, taking activation from the app's window.
            | _Qt.WindowType.WindowDoesNotAcceptFocus
        )
        super().__init__(None, flags)
        self.setAttribute(_Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(_Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self._color = color
        self._line_width = line_width
        self._expiry: QtCore.QTimer | None = None
        self.setGeometry(rect)

    def auto_close(self, duration_ms: int, callback: Callable[[], object]) -> None:
        timer = _QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(callback)
        self._expiry = timer
        timer.start(duration_ms)

    def dismiss(self) -> None:
        timer = self._expiry

        if timer is not None:
            timer.stop()

            try:
                timer.timeout.disconnect()
            except (RuntimeError, TypeError) as exc:
                logger.debug("Highlight expiry callback already disconnected: '%s'", exc)

            self._expiry = None

        self.close()
        self.deleteLater()

    def _paint_outline(self) -> QtGui.QPainter:
        """Draw the highlight rectangle and return the still-active painter."""
        painter = _QPainter(self)
        pen = _QPen(self._color)
        pen.setWidth(self._line_width)
        painter.setPen(pen)
        half = max(1, self._line_width // 2)
        painter.drawRect(self.rect().adjusted(half, half, -half, -half))

        return painter

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        painter = self._paint_outline()
        painter.end()


class Highlighter:
    """Draws a box around a widget: a real on-screen overlay plus an annotated screenshot."""

    def __init__(self, registry: RefRegistry, screenshotter: Screenshotter) -> None:
        """Draw highlights for refs in the given registry."""
        self._registry = registry
        self._screenshotter = screenshotter
        self._overlays: dict[str, _Overlay] = {}
        self._ids = itertools.count(1)
        self._closed = False

    def highlight(
        self,
        ref: str,
        color: str = DEFAULT_COLOR,
        line_width: int = DEFAULT_LINE_WIDTH_PX,
        duration_ms: int = DEFAULT_DURATION_MS,
        capture: bool = True,
    ) -> HighlightReply:
        """Show an on-screen box around ``ref`` and (optionally) return an annotated image."""
        if self._closed:
            raise ValueError("The highlight service has shut down")

        widget = self._registry.resolve_or_raise(ref)

        if not supported_target(widget):
            raise ValueError(
                f"Ref {ref} ({type(widget).__name__}) is not a widget, QML item or window"
            )

        if not 1 <= line_width <= MAX_LINE_WIDTH_PX:
            raise ValueError(f"line_width must be between 1 and {MAX_LINE_WIDTH_PX}")

        if duration_ms > MAX_DURATION_MS:
            raise ValueError(f"duration_ms must be at most {MAX_DURATION_MS}")

        rgb = _parse_color(color)
        qcolor = _QColor(*rgb)
        annotated: tuple[str, int, int] | None = None

        if capture:
            # Capture can fail or deliver events that destroy the target. Publish an
            # overlay only once the caller can receive its ID.
            shot = self._screenshotter.screenshot(ref=ref, format="png")
            annotate = _annotate_pillow if pillow_available() else _annotate_qt
            annotated = annotate(shot["image"], rgb, line_width)
            widget = self._registry.resolve_or_raise(ref)

        if self._closed:
            raise ValueError("The highlight service shut down during capture")

        gx, gy, gw, gh = global_rect(widget)
        x, y, w, h = box_rect(gx, gy, gw, gh)
        # NOTE: internal widget that no person hovers.
        overlay = _Overlay(_QRect(x, y, w, h), qcolor, line_width)

        with keep_active_window():
            overlay.show()

        highlight_id = f"h{next(self._ids)}"
        self._overlays[highlight_id] = overlay

        if duration_ms > 0:
            overlay.auto_close(duration_ms, lambda: self.highlight_stop(highlight_id))

        result: HighlightReply = {"highlight_id": highlight_id, "ref": ref}

        if annotated:
            result["image"], result["width"], result["height"] = annotated

        return result

    def close(self) -> None:
        """Stop timers and dismiss every overlay while the host is still running."""
        self._closed = True

        for highlight_id in list(self._overlays):
            self.highlight_stop(highlight_id)

    def highlight_stop(self, highlight_id: str | None = None) -> HighlightStopReply:
        """Close an overlay early (it would otherwise auto-close after ``duration_ms``)."""
        if not isinstance(highlight_id, str) or not highlight_id:
            raise ValueError(
                "highlight_stop needs the highlight_id that qt_highlight returned (e.g. 'h1')"
            )

        overlay = self._overlays.pop(highlight_id, None)

        if overlay is None:
            return {"ok": False, "error": f"Unknown highlight_id {highlight_id!r}"}

        overlay.dismiss()

        return {"ok": True}


def box_rect(
    x: int, y: int, width: int, height: int, padding: int = _DEFAULT_PADDING_PX
) -> tuple[int, int, int, int]:
    """``(x, y, width, height)`` of a box padded around a widget's rect."""
    return (x - padding, y - padding, width + 2 * padding, height + 2 * padding)


def _require_color(color: str) -> QtGui.QColor:
    """Parse a color name, rejecting an invalid one."""
    qcolor = _QColor(color)

    if not qcolor.isValid():
        raise ValueError(f"Invalid color: {color!r}")

    return qcolor


def _parse_color(color: str) -> tuple[int, int, int]:
    qcolor = _require_color(color)

    return qcolor.red(), qcolor.green(), qcolor.blue()


def _open_annotation_image(b64_png: str) -> tuple[ImageDraw.ImageDraw, Image.Image]:
    """Decode a PNG and return a drawing context with its image."""
    # NOTE: Pillow may be missing in a host's Python; load it only when needed.
    from PIL import Image, ImageDraw

    image = Image.open(io.BytesIO(base64.b64decode(b64_png))).convert("RGB")
    draw = ImageDraw.Draw(image)

    return draw, image


def _annotate_pillow(
    b64_png: str, rgb: tuple[int, int, int], line_width: int
) -> tuple[str, int, int]:
    """The screenshot with a border drawn on it (Pillow), as a base64 PNG with its size."""
    draw, image = _open_annotation_image(b64_png)
    inset = max(0, line_width // 2)
    draw.rectangle(
        [inset, inset, image.width - 1 - inset, image.height - 1 - inset],
        outline=rgb,
        width=line_width,
    )
    buf = io.BytesIO()
    image.save(buf, format="PNG")

    return base64.b64encode(buf.getvalue()).decode("ascii"), image.width, image.height


def _annotate_qt(b64_png: str, rgb: tuple[int, int, int], line_width: int) -> tuple[str, int, int]:
    """:func:`_annotate_pillow` with Qt only, for applications that ship no Pillow (Nuke)."""
    image = _qt_image.draw_border(_qt_image.decode_png(b64_png), rgb, line_width)

    return _qt_image.encode_png(image), image.width(), image.height()
