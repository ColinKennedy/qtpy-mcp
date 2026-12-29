"""GIF encoding is pure Pillow, so these run without any Qt binding."""

from __future__ import annotations

import io
from typing import TYPE_CHECKING

import pytest
from PIL import Image

from qtpy_mcp.server.gif import encode_gif
from tests.gif_util import read_gif

if TYPE_CHECKING:
    from PIL.GifImagePlugin import GifImageFile


def _png(color: tuple[int, int, int], size: tuple[int, int] = (64, 48)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")

    return buf.getvalue()


def _assert_animated_gif(gif: GifImageFile) -> None:
    """Assert the GIF has the three expected frames."""
    assert gif.is_animated
    assert 3 == gif.n_frames
    assert (64, 48) == gif.size


def test_encode_gif_produces_animated_gif() -> None:
    """The encoded GIF keeps frame size, per-frame delays and total duration."""
    frames = [(_png((255, 0, 0)), 0.0), (_png((0, 255, 0)), 0.1), (_png((0, 0, 255)), 0.2)]
    result = encode_gif(frames, last_frame_ms=100)
    assert b"GIF89a" == result.data[:6]
    assert (result.width, result.height) == (64, 48)
    gif = read_gif(result.data)
    _assert_animated_gif(gif)
    assert [100, 100, 100] == gif.durations
    assert result.duration_s == pytest.approx(0.3)


def test_encode_gif_downscales_wide_frames() -> None:
    """1280x720 frames come out as a 320x180 GIF."""
    frames = [(_png((10, 20, 30), (1280, 720)), 0.0), (_png((30, 20, 10), (1280, 720)), 0.1)]
    result = encode_gif(frames, max_width=320)
    assert (result.width, result.height) == (320, 180)


def test_encode_gif_tolerates_frames_that_change_size() -> None:
    """A later, larger frame is fitted to the first frame's size."""
    frames = [(_png((255, 0, 0), (60, 40)), 0.0), (_png((0, 255, 0), (80, 50)), 0.1)]
    gif = read_gif(encode_gif(frames).data)
    assert (60, 40) == gif.size
    assert 2 == gif.n_frames


def test_encode_gif_requires_frames() -> None:
    """An empty frame list raises instead of writing an empty file."""
    with pytest.raises(ValueError, match="No frames"):
        encode_gif([])


def _gradient_png(shift: int = 0) -> bytes:
    img = Image.new("RGB", (240, 48))
    pixels = img.load()
    assert pixels is not None

    for x in range(240):
        for y in range(48):
            pixels[x, y] = ((x * 2 + shift) % 256, (y * 5) % 256, 255 - x)

    buf = io.BytesIO()
    img.save(buf, format="PNG")

    return buf.getvalue()


def _block_diffs(a: Image.Image, b: Image.Image) -> list[int]:
    """Return the per-byte differences of the two downscaled images."""
    small_a = a.resize((a.width // 8, a.height // 8), Image.Resampling.BOX)
    small_b = b.resize((b.width // 8, b.height // 8), Image.Resampling.BOX)

    return [abs(p - q) for p, q in zip(small_a.tobytes(), small_b.tobytes(), strict=True)]


def _block_error(a: Image.Image, b: Image.Image) -> float:
    """Mean abs error after averaging 8x8 blocks: what the eye sees, not per-pixel noise."""
    diffs = _block_diffs(a, b)

    return sum(diffs) / len(diffs)


def test_encode_gif_dithers_gradients_to_match_the_source() -> None:
    """A gradient encoded with dithering is closer to the source than one without."""
    frames = [(_gradient_png(0), 0.0), (_gradient_png(40), 0.1)]
    source = Image.open(io.BytesIO(frames[0][0])).convert("RGB")
    banded = Image.open(io.BytesIO(encode_gif(frames, max_width=None, dither=False).data))
    dithered = Image.open(io.BytesIO(encode_gif(frames, max_width=None).data))
    assert _block_error(dithered.convert("RGB"), source) < _block_error(
        banded.convert("RGB"), source
    )


def test_encode_gif_keeps_flat_colours_exact() -> None:
    """An image with few colours survives encoding pixel for pixel."""
    img = Image.new("RGB", (64, 48), (250, 250, 250))
    img.paste((20, 40, 200), (8, 8, 40, 24))
    img.paste((10, 10, 10), (10, 30, 50, 32))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    gif = Image.open(io.BytesIO(encode_gif([(buf.getvalue(), 0.0)], max_width=None).data))
    assert gif.convert("RGB").tobytes() == img.tobytes()


def test_encode_gif_scales_resized_frames_instead_of_padding_black() -> None:
    """A smaller frame is scaled and letterboxed in the background colour, not black."""
    white_bg = Image.new("RGB", (100, 50), (255, 255, 255))
    small = Image.new("RGB", (50, 50), (255, 255, 255))
    small.paste((255, 0, 0), (10, 10, 40, 40))
    first, second = io.BytesIO(), io.BytesIO()
    white_bg.save(first, format="PNG")
    small.save(second, format="PNG")
    result = encode_gif([(first.getvalue(), 0.0), (second.getvalue(), 0.1)], max_width=None)
    assert (result.width, result.height) == (100, 50)
    gif = Image.open(io.BytesIO(result.data))
    gif.seek(1)
    frame = gif.convert("RGB")
    assert (255, 255, 255) == frame.getpixel((2, 2))  # letterbox takes the background colour
    assert (255, 0, 0) == frame.getpixel((50, 25))  # content scaled, not cropped


def test_encode_gif_delays_do_not_drift_over_a_long_recording() -> None:
    # 33 ms stamps: per-frame rounding to 10 ms would be off by up to 3 ms each frame.
    """Rounding to GIF time units does not accumulate across 100 frames."""
    frames = [(_png((i, 0, 0)), i * 0.033) for i in range(100)]
    gif = read_gif(encode_gif(frames, last_frame_ms=100).data)
    assert sum(gif.durations[:-1]) == pytest.approx(99 * 33, abs=10)
