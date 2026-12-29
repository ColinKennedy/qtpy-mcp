"""Image helpers that need only Qt, for hosts whose Python has no Pillow (Nuke).

Visual diffs and highlight annotation prefer Pillow when the application has it. Without it
these helpers do the same job with ``QImage`` so no package has to be added to the application.
The results mirror the Pillow paths (same keys, same red diff overlay, same ignore-region and
threshold rules).
"""

from __future__ import annotations

import array
import base64

from qtpy_mcp.probe._qt import QtCore, QtGui, scoped
from qtpy_mcp.reply_types import DiffReply

_QBuffer = QtCore.QBuffer
_QIODevice = scoped(QtCore.QIODevice)
_QImage = QtGui.QImage
_RGB32 = scoped(QtGui.QImage).Format.Format_RGB32

_RED = 0xFFFF0000
_BLACK = 0xFF000000


def decode_png(b64: str) -> QtGui.QImage:
    """A ``QImage`` (RGB32) from a base64 PNG."""
    image = _QImage()

    if not image.loadFromData(base64.b64decode(b64)):
        raise ValueError("the image data is not a readable picture")

    return image.convertToFormat(_RGB32)


def _read_image(path: str) -> QtGui.QImage:
    """Read an image file, rejecting one that cannot be decoded."""
    image = _QImage(path)

    if image.isNull():
        raise ValueError(f"cannot read the image at {path}")

    return image


def load_png(path: str) -> QtGui.QImage:
    """A ``QImage`` (RGB32) from a PNG file."""
    image = _read_image(path)

    return image.convertToFormat(_RGB32)


def encode_png(image: QtGui.QImage) -> str:
    """The base64 PNG of a ``QImage``."""
    buf = _QBuffer()
    buf.open(_QIODevice.OpenModeFlag.WriteOnly)

    if not image.save(buf, "PNG"):  # type: ignore[call-overload]  # PyQt takes str, stubs want bytes
        raise RuntimeError("Qt could not encode the image as PNG")

    data = bytes(buf.data())
    buf.close()

    return base64.b64encode(data).decode("ascii")


def _paint_border(out: QtGui.QImage, rgb: tuple[int, int, int], width: int) -> QtGui.QPainter:
    """Fill the four edges and return the still-active painter."""
    painter = QtGui.QPainter(out)
    colour = QtGui.QColor(*rgb)
    w, h = out.width(), out.height()
    edge = max(1, min(width, w // 2 or 1, h // 2 or 1))

    for x, y, rw, rh in (
        (0, 0, w, edge),
        (0, h - edge, w, edge),
        (0, 0, edge, h),
        (w - edge, 0, edge, h),
    ):
        painter.fillRect(x, y, rw, rh, colour)

    return painter


# Looking the value up is part of this helper's job.
def draw_border(  # colint: ignore[API-002]
    image: QtGui.QImage, rgb: tuple[int, int, int], width: int
) -> QtGui.QImage:
    """A copy of ``image`` with an inset border of ``width`` pixels (Pillow's outline look)."""
    out = image.copy()
    painter = _paint_border(out, rgb, width)

    painter.end()

    return out


def _pixels(image: QtGui.QImage) -> array.array[int]:
    """The pixels of an RGB32 image as unsigned 32-bit integers, row after row."""
    if image.bytesPerLine() != image.width() * 4:
        raise RuntimeError("RGB32 rows are expected to be tightly packed")

    size = image.width() * image.height() * 4
    bits = image.constBits()

    if hasattr(bits, "setsize"):  # PyQt hands back a sized-less sip.voidptr
        bits.setsize(size)

    words = array.array("I")
    words.frombytes(bytes(bits)[:size])

    return words


def _mask_regions(
    words: array.array[int], width: int, height: int, regions: list[list[int]]
) -> None:
    """Paint ignore regions black ([x, y, w, h], end inclusive like the Pillow path)."""
    for region in regions:
        if len(region) != 4:
            raise ValueError(f"ignore_regions entries must be [x, y, width, height], got {region}")

        x, y, w, h = region

        for row in range(max(0, y), min(height - 1, y + h) + 1):
            start = row * width + max(0, x)
            stop = row * width + min(width - 1, x + w) + 1

            if stop > start:
                words[start:stop] = array.array("I", [_BLACK]) * (stop - start)


def diff_images(
    baseline: QtGui.QImage,
    current: QtGui.QImage,
    *,
    tolerance: float,
    pixel_threshold: int,
    ignore_regions: list[list[int]] | None,
) -> DiffReply:
    """Pixel diff of two RGB32 ``QImage`` with the result keys of ``evidence.compute_diff``."""
    if not (0.0 <= tolerance <= 1.0):
        raise ValueError("tolerance must be between 0.0 and 1.0")

    if baseline.width() != current.width() or baseline.height() != current.height():
        return {
            "match": False,
            "error": (
                f"size mismatch: baseline {baseline.width()}x{baseline.height()}, "
                f"current {current.width()}x{current.height()}"
            ),
            "diff_ratio": 1.0,
            "width": current.width(),
            "height": current.height(),
        }

    width, height = current.width(), current.height()
    base_px, cur_px = _pixels(baseline), _pixels(current)
    regions = ignore_regions or []
    _mask_regions(base_px, width, height, regions)
    _mask_regions(cur_px, width, height, regions)
    out_px = array.array("I", _pixels(current))  # the overlay starts as the unmasked current

    diff_pixels = 0

    if base_px != cur_px:
        for index, (before, after) in enumerate(zip(base_px, cur_px, strict=True)):
            if before == after:
                continue

            total = (
                abs(((before >> 16) & 255) - ((after >> 16) & 255))
                + abs(((before >> 8) & 255) - ((after >> 8) & 255))
                + abs((before & 255) - (after & 255))
            )

            if total > pixel_threshold:
                diff_pixels += 1
                out_px[index] = _RED

    total_pixels = width * height
    diff_ratio = diff_pixels / total_pixels if total_pixels else 0.0
    # QImage borrows the buffer without owning it: keep ``raw`` alive until ``.copy()`` has made
    # the overlay its own pixels (a temporary here is freed early and PySide2 reads freed memory).
    raw = out_px.tobytes()
    overlay = _QImage(raw, width, height, width * 4, _RGB32).copy()
    del raw

    return {
        "match": diff_ratio <= tolerance,
        "diff_ratio": diff_ratio,
        "diff_pixel_count": diff_pixels,
        "total_pixels": total_pixels,
        "tolerance": tolerance,
        "pixel_threshold": pixel_threshold,
        "width": width,
        "height": height,
        "diff_image": encode_png(overlay),
    }
