"""GIF encoding for recorded frames (Pillow). Runs in the MCP server, not in the app."""

from __future__ import annotations

import io
import itertools
from collections.abc import Sequence
from dataclasses import dataclass

from PIL import Image

__all__ = ["DEFAULT_MAX_WIDTH", "EncodedGif", "encode_gif"]

DEFAULT_MAX_WIDTH = 640


_PALETTE_SAMPLE_FRAMES = 12


@dataclass(frozen=True)
class EncodedGif:
    """An encoded animated GIF plus a few facts about it."""

    data: bytes
    frames: int
    duration_s: float
    width: int
    height: int


def _paste_resized(img: Image.Image, scale: float, size: tuple[int, int]) -> Image.Image:
    """Resize the image and center it on a new canvas."""
    width = max(1, min(size[0], round(img.width * scale)))
    height = max(1, min(size[1], round(img.height * scale)))
    resized = img.resize((width, height), Image.Resampling.LANCZOS)
    corner = img.getpixel((0, 0))
    canvas = Image.new("RGB", size, corner if isinstance(corner, tuple) else (0, 0, 0))
    canvas.paste(resized, ((size[0] - width) // 2, (size[1] - height) // 2))

    return canvas


def _resize_onto_canvas(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Scale an image to fit and pad it to the canvas size."""
    scale = min(size[0] / img.width, size[1] / img.height)

    return _paste_resized(img, scale, size)


def _fit_to_canvas(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Scale ``img`` to fit a ``size`` canvas, keeping its aspect, and letterbox the rest.

    Frames change size when the recorded window is resized. Scaling keeps everything visible
    and consistent from frame to frame; the bars take the frame's corner colour (usually
    the window background) rather than a black that was never on screen.
    """
    if img.size == size:
        return img

    return _resize_onto_canvas(img, size)


def _exact_palette(images: Sequence[Image.Image]) -> Image.Image | None:
    """A palette image holding every colour used by ``images``, or ``None`` above 256."""
    colours: set[tuple[int, int, int]] = set()

    for img in images:
        found = img.getcolors(maxcolors=256)

        if found is None:
            return None

        for _, colour in found:
            if isinstance(colour, tuple) and len(colour) == 3:
                colours.add((colour[0], colour[1], colour[2]))

        if len(colours) > 256:
            return None

    flat = [channel for colour in sorted(colours) for channel in colour]
    palette = Image.new("P", (1, 1))
    palette.putpalette(flat + [0] * (768 - len(flat)))

    return palette


def _shared_palette(images: Sequence[Image.Image]) -> Image.Image:
    """One 256-colour palette for the whole recording.

    A palette per frame makes colours shimmer from frame to frame and bloats the file (each
    frame then carries its own table). Recordings of flat UI usually fit 256 colours
    exactly; otherwise the palette is fitted to a sample of frames spread over the recording.
    """
    exact = _exact_palette(images)

    if exact is not None:
        return exact

    step = max(1, len(images) // _PALETTE_SAMPLE_FRAMES)
    sample = list(images[::step])
    width = max(img.width for img in sample)
    montage = Image.new("RGB", (width, sum(img.height for img in sample)))
    top = 0

    for img in sample:
        montage.paste(img, (0, top))
        top += img.height

    return montage.quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)


def _fit_frames(
    base: tuple[int, int], decoded: list[Image.Image], out_size: tuple[int, int]
) -> list[Image.Image]:
    """Fit every frame to the output size."""
    rgb: list[Image.Image] = []

    for img in decoded:
        fitted = _fit_to_canvas(img, base)

        if out_size != base:
            fitted = fitted.resize(out_size, Image.Resampling.LANCZOS)

        rgb.append(fitted)

    return rgb


def _decode_frames(
    frames: Sequence[tuple[bytes, float]], max_width: int | None
) -> tuple[tuple[int, int], list[Image.Image]]:
    """Decode the frames and fit them to one output size."""
    decoded = [Image.open(io.BytesIO(png)).convert("RGB") for png, _ in frames]
    base = decoded[0].size
    out_size = base

    if max_width and base[0] > max_width:
        out_size = (max_width, max(1, round(base[1] * max_width / base[0])))

    rgb = _fit_frames(base, decoded, out_size)

    return out_size, rgb


def _quantize_frames(dither: bool, rgb: list[Image.Image]) -> list[Image.Image]:
    """Reduce the frames to one shared palette."""
    palette = _shared_palette(rgb)
    mode = Image.Dither.FLOYDSTEINBERG if dither else Image.Dither.NONE

    return [img.quantize(palette=palette, dither=mode) for img in rgb]


def encode_gif(
    frames: Sequence[tuple[bytes, float]],
    *,
    last_frame_ms: int = 100,
    max_width: int | None = DEFAULT_MAX_WIDTH,
    min_frame_ms: int = 20,
    dither: bool = True,
) -> EncodedGif:
    """Encode ``(png_bytes, timestamp_seconds)`` frames into a looping GIF.

    All frames share one palette. ``dither`` spreads the error of colours the palette could
    not hold exactly (gradients, shadows) instead of leaving bands; colours it holds exactly,
    such as flat fills and text in few colours, are never dithered.
    """
    if not frames:
        raise ValueError("No frames to encode.")

    out_size, rgb = _decode_frames(frames, max_width)

    images = _quantize_frames(dither, rgb)

    # Delays come from cumulative stamps rounded to GIF's 10 ms tick, so rounding errors
    # cannot pile up over a long recording.
    ticks = [round(t * 100) * 10 for _, t in frames]
    durations = [max(min_frame_ms, b - a) for a, b in itertools.pairwise(ticks)]
    durations.append(max(min_frame_ms, last_frame_ms))

    buf = io.BytesIO()
    images[0].save(
        buf,
        format="GIF",
        save_all=True,
        append_images=images[1:],
        duration=durations,
        loop=0,
        optimize=False,
    )

    return EncodedGif(
        data=buf.getvalue(),
        frames=len(images),
        duration_s=sum(durations) / 1000.0,
        width=out_size[0],
        height=out_size[1],
    )
