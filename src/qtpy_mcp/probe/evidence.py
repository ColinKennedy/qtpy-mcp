"""Visual regression: baseline screenshot, diff image, numeric tolerance, ignore regions.

Reuses :class:`~qtpy_mcp.probe.screenshotter.Screenshotter` for capture — this module only
adds comparison. Pillow is already a hard dependency of the package (see
``pyproject.toml``), so diffing lives next to capture in the probe rather than in the MCP
server process.
"""

from __future__ import annotations

import base64
import io
from pathlib import Path
from typing import TYPE_CHECKING

from qtpy_mcp.probe import _qt_image
from qtpy_mcp.probe._evidence_shared import evidence_root, slugify
from qtpy_mcp.probe._pillow import pillow_available
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.screenshotter import Screenshotter
from qtpy_mcp.reply_types import (
    BaselineSaveReply,
    DiffReply,
)

if TYPE_CHECKING:
    from PIL import Image

__all__ = ["DEFAULT_PIXEL_THRESHOLD", "DEFAULT_TOLERANCE", "VisualRegression", "compute_diff"]

DEFAULT_TOLERANCE = 0.01
"""Fraction of pixels allowed to differ before :func:`compute_diff` reports a mismatch."""

DEFAULT_PIXEL_THRESHOLD = 30
"""Summed RGB channel difference (0-765) above which a pixel counts as "different"."""

_DIFF_HIGHLIGHT_COLOR = (255, 0, 0)
_BASELINE_SUFFIX = ".png"


class VisualRegression:
    """Baseline capture + pixel diff for visual regression, built on :class:`Screenshotter`."""

    def __init__(self, registry: RefRegistry, screenshotter: Screenshotter) -> None:
        """Resolve refs through the given registry."""
        self._registry = registry
        self._screenshotter = screenshotter

    def visual_baseline_save(
        self,
        name: str,
        ref: str | None = None,
        full_window: bool = False,
    ) -> BaselineSaveReply:
        """Capture the current widget/window and store it as the named baseline."""
        shot = self._screenshotter.screenshot(ref=ref, full_window=full_window, format="png")
        path = _baseline_path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(base64.b64decode(shot["image"]))

        return {
            "name": name,
            "path": str(path),
            "width": shot["width"],
            "height": shot["height"],
        }

    def visual_diff(
        self,
        name: str,
        ref: str | None = None,
        full_window: bool = False,
        tolerance: float = DEFAULT_TOLERANCE,
        pixel_threshold: int = DEFAULT_PIXEL_THRESHOLD,
        ignore_regions: list[list[int]] | None = None,
        update_baseline: bool = False,
    ) -> DiffReply:
        """Compare the current screenshot against the named baseline.

        If no baseline exists yet (or ``update_baseline`` is True), this call saves the
        current screenshot as the new baseline and reports a match — the first run of a
        visual regression test has nothing to compare against yet.
        """
        if not pillow_available():
            return self._visual_diff_qt(
                name, ref, full_window, tolerance, pixel_threshold, ignore_regions, update_baseline
            )

        # NOTE: Pillow may be missing in a host's Python; load it only when needed.
        from PIL import Image as PilImage

        shot = self._screenshotter.screenshot(ref=ref, full_window=full_window, format="png")
        current = PilImage.open(io.BytesIO(base64.b64decode(shot["image"]))).convert("RGB")

        path = _baseline_path(name)
        existed = path.exists()

        if not existed or update_baseline:
            path.parent.mkdir(parents=True, exist_ok=True)
            current.save(path, format="PNG")

            return {
                "name": name,
                "match": True,
                "baseline_created": not existed,
                "baseline_updated": existed and update_baseline,
                "baseline_path": str(path),
                "width": current.width,
                "height": current.height,
                "diff_ratio": 0.0,
            }

        baseline = PilImage.open(path)
        result = compute_diff(
            baseline,
            current,
            tolerance=tolerance,
            pixel_threshold=pixel_threshold,
            ignore_regions=ignore_regions,
        )
        result["name"] = name
        result["baseline_path"] = str(path)
        result["baseline_created"] = False
        result["baseline_updated"] = False

        return result

    def _visual_diff_qt(
        self,
        name: str,
        ref: str | None,
        full_window: bool,
        tolerance: float,
        pixel_threshold: int,
        ignore_regions: list[list[int]] | None,
        update_baseline: bool,
    ) -> DiffReply:
        """:meth:`visual_diff` with Qt only, for applications that ship no Pillow (Nuke)."""
        shot = self._screenshotter.screenshot(ref=ref, full_window=full_window, format="png")
        path = _baseline_path(name)
        existed = path.exists()

        if not existed or update_baseline:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(base64.b64decode(shot["image"]))

            return {
                "name": name,
                "match": True,
                "baseline_created": not existed,
                "baseline_updated": existed and update_baseline,
                "baseline_path": str(path),
                "width": shot["width"],
                "height": shot["height"],
                "diff_ratio": 0.0,
            }

        result = _qt_image.diff_images(
            _qt_image.load_png(str(path)),
            _qt_image.decode_png(shot["image"]),
            tolerance=tolerance,
            pixel_threshold=pixel_threshold,
            ignore_regions=ignore_regions,
        )
        result["name"] = name
        result["baseline_path"] = str(path)
        result["baseline_created"] = False
        result["baseline_updated"] = False

        return result


def _baseline_path(name: str) -> Path:
    return evidence_root() / "baselines" / f"{slugify(name)}{_BASELINE_SUFFIX}"


def _apply_ignore_regions(image: Image.Image, regions: list[list[int]]) -> Image.Image:
    """Paint ignore regions solid black on a copy so they never register as a diff."""
    if not regions:
        return image

    # NOTE: Pillow may be missing in a host's Python; load it only when needed.
    from PIL import ImageDraw

    masked = image.copy()
    draw = ImageDraw.Draw(masked)

    for region in regions:
        if len(region) != 4:
            raise ValueError(f"ignore_regions entries must be [x, y, width, height], got {region}")

        x, y, w, h = region
        draw.rectangle([x, y, x + w, y + h], fill=(0, 0, 0))

    return masked


def compute_diff(
    baseline: Image.Image,
    current: Image.Image,
    *,
    tolerance: float = DEFAULT_TOLERANCE,
    pixel_threshold: int = DEFAULT_PIXEL_THRESHOLD,
    ignore_regions: list[list[int]] | None = None,
) -> DiffReply:
    """Pure pixel diff between two images: no Qt, no disk I/O — easy to unit test.

    Returns a dict with ``match`` (bool), ``diff_ratio`` (0-1), pixel counts, and a
    base64-encoded PNG ``diff_image`` highlighting differing pixels in red (absent on a
    size mismatch, where the whole image is reported as differing).
    """
    if not (0.0 <= tolerance <= 1.0):
        raise ValueError("tolerance must be between 0.0 and 1.0")

    # NOTE: Pillow may be missing in a host's Python; load it only when needed.
    from PIL import Image as PilImage
    from PIL import ImageChops, ImageStat

    if baseline.size != current.size:
        return {
            "match": False,
            "error": (
                f"size mismatch: baseline {baseline.size[0]}x{baseline.size[1]}, "
                f"current {current.size[0]}x{current.size[1]}"
            ),
            "diff_ratio": 1.0,
            "width": current.width,
            "height": current.height,
        }

    base_rgb = baseline.convert("RGB")
    cur_rgb = current.convert("RGB")
    regions = ignore_regions or []
    masked_base = _apply_ignore_regions(base_rgb, regions)
    masked_cur = _apply_ignore_regions(cur_rgb, regions)

    diff = ImageChops.difference(masked_base, masked_cur)
    red, green, blue = diff.split()
    total_channel_diff = ImageChops.add(ImageChops.add(red, green), blue)
    mask = total_channel_diff.point(lambda p: 255 if p > pixel_threshold else 0)

    total_pixels = cur_rgb.width * cur_rgb.height
    diff_pixels = int(ImageStat.Stat(mask).sum[0] / 255) if total_pixels else 0
    diff_ratio = diff_pixels / total_pixels if total_pixels else 0.0

    overlay = PilImage.new("RGB", cur_rgb.size, _DIFF_HIGHLIGHT_COLOR)
    diff_image = PilImage.composite(overlay, cur_rgb, mask)
    buf = io.BytesIO()
    diff_image.save(buf, format="PNG")

    return {
        "match": diff_ratio <= tolerance,
        "diff_ratio": diff_ratio,
        "diff_pixel_count": diff_pixels,
        "total_pixels": total_pixels,
        "tolerance": tolerance,
        "pixel_threshold": pixel_threshold,
        "width": cur_rgb.width,
        "height": cur_rgb.height,
        "diff_image": base64.b64encode(buf.getvalue()).decode("ascii"),
    }
