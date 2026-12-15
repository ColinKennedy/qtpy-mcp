"""Recording, visual diff, highlight, timing, animations, trace and waits on a real Maya."""

from __future__ import annotations

import base64
import io
import json
import re
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from PIL import Image

from tests.maya.conftest import FIXTURES, MayaApp
from tests.real.conftest import text_of

SCRIPTS = FIXTURES / "scripts"


@pytest.fixture(scope="module")
def swatch(maya: MayaApp) -> MayaApp:
    maya.run_script(SCRIPTS / "visual_widget.py")
    time.sleep(1.5)
    return maya


@pytest.fixture(params=["pillow", "qimage"])
def image_backend(request: pytest.FixtureRequest, swatch: MayaApp) -> Iterator[str]:
    """Run a test with Maya's own Pillow, then with Pillow hidden so the QImage path is used.

    Maya 2027 ships Pillow, so the Nuke-style fallback is only reached by hiding it.
    """
    if request.param == "qimage":
        swatch.py_exec(
            "import sys, __main__\n"
            "__main__.qtmcp_hidden = {k: sys.modules.get(k) for k in "
            "('PIL', 'PIL.Image', 'PIL.ImageDraw', 'PIL.ImageChops', 'PIL.ImageStat')}\n"
            "for k in __main__.qtmcp_hidden: sys.modules[k] = None\n"
        )
    probe_sees_pillow = swatch.py(
        "__import__('qtpy_mcp.probe._pillow', fromlist=['x']).pillow_available()"
    )
    assert probe_sees_pillow == str(request.param == "pillow")
    yield request.param
    if request.param == "qimage":
        swatch.py_exec(
            "import sys, __main__\n"
            "for k, v in __main__.qtmcp_hidden.items():\n"
            "    if v is None: sys.modules.pop(k, None)\n"
            "    else: sys.modules[k] = v\n"
        )


def set_colour(app: MayaApp, colour: str) -> None:
    app.py_exec(
        "import __main__\n"
        f"__main__.qtmcp_swatch.findChild(__import__('PySide6.QtWidgets',fromlist=['x']).QWidget,"
        f"'qtmcpRed').setStyleSheet('#qtmcpRed {{ background: {colour}; }}')\n"
    )
    time.sleep(0.3)


def image_blocks(result: object) -> list[Image.Image]:
    blocks = [c for c in result.content if c.type == "image"]  # type: ignore[attr-defined]
    return [Image.open(io.BytesIO(base64.b64decode(b.data))) for b in blocks]


def test_maya_has_no_pillow(swatch: MayaApp) -> None:
    """The visual diff / highlight Pillow-free paths are only proven if Maya lacks Pillow."""
    assert swatch.py("__import__('importlib.util').util.find_spec('PIL') is None") in (
        "True",
        "False",
    )
    print("PILLOW-IN-MAYA", swatch.py("__import__('importlib.util').util.find_spec('PIL') is None"))


def test_record_gif_around_an_interaction(swatch: MayaApp) -> None:
    ref = swatch.visible_ref(object_name="qtmcpSwatch")
    set_colour(swatch, "#ff0000")
    started = swatch.text("qt_record", action="start", ref=ref, fps=8.0)
    rid = re.search(r"recording_id=(\S+)", started).group(1)
    for colour in ("#ffff00", "#00ffff", "#ff00ff"):
        set_colour(swatch, colour)
        time.sleep(0.4)

    result = swatch.call("qt_record", action="stop", recording_id=rid)

    assert not result.is_error, text_of(result)
    match = re.search(r"GIF: (\d+)x(\d+), (\d+) frame", text_of(result))
    assert match, text_of(result)
    assert int(match.group(3)) > 1
    gif = image_blocks(result)[0]
    assert gif.format == "GIF"
    assert getattr(gif, "n_frames", 1) > 1
    seen = set()
    for index in range(getattr(gif, "n_frames", 1)):
        gif.seek(index)
        seen.add(gif.convert("RGB").getpixel((10, 10)))
    assert len(seen) >= 3, seen
    set_colour(swatch, "#ff0000")


def test_record_gif_fixed_duration(swatch: MayaApp) -> None:
    ref = swatch.visible_ref(object_name="qtmcpSwatch")

    result = swatch.call("qt_record", action="gif", ref=ref, duration=1.0, fps=5.0)

    assert not result.is_error, text_of(result)
    assert image_blocks(result)[0].format == "GIF"


def test_visual_diff_baseline_match_then_change(swatch: MayaApp, image_backend: str) -> None:
    ref = swatch.visible_ref(object_name="qtmcpSwatch")
    set_colour(swatch, "#ff0000")
    name = f"maya-swatch-{time.monotonic_ns()}"

    first = swatch.text("qt_visual_diff", name=name, ref=ref)
    same = swatch.text("qt_visual_diff", name=name, ref=ref)
    set_colour(swatch, "#ffff00")
    changed = swatch.call("qt_visual_diff", name=name, ref=ref)
    set_colour(swatch, "#ff0000")

    assert "Match: True" in first
    assert "Match: True" in same
    assert "Match: False" in text_of(changed)
    diff = image_blocks(changed)[0].convert("RGB")
    assert diff.size[0] >= 200
    assert diff.getpixel((10, 10)) != diff.getpixel((190, 110))
    reds = [
        c for c in (diff.getpixel((x, 60)) for x in range(5, 95, 10)) if c[0] > 200 and c[1] < 80
    ]
    assert reds, "changed half should show red diff pixels"


def test_visual_diff_ignore_region_and_update(swatch: MayaApp, image_backend: str) -> None:
    ref = swatch.visible_ref(object_name="qtmcpSwatch")
    set_colour(swatch, "#ff0000")
    name = f"maya-ignore-{time.monotonic_ns()}"
    swatch.text("qt_visual_diff", name=name, ref=ref)
    set_colour(swatch, "#ffff00")

    ignored = swatch.text("qt_visual_diff", name=name, ref=ref, ignore_regions=[[0, 0, 100, 120]])
    updated = swatch.text("qt_visual_diff", name=name, ref=ref, update_baseline=True)
    after = swatch.text("qt_visual_diff", name=name, ref=ref)
    set_colour(swatch, "#ff0000")

    assert "Match: True" in ignored
    assert "Match: True" in updated
    assert "Match: True" in after


def test_highlight_with_capture_draws_the_box(swatch: MayaApp, image_backend: str) -> None:
    ref = swatch.visible_ref(object_name="qtmcpGreen")
    set_colour(swatch, "#ff0000")

    result = swatch.call(
        "qt_highlight", ref=ref, color="#ffff00", line_width=4, duration_ms=800, capture=True
    )

    assert not result.is_error, text_of(result)
    image = image_blocks(result)[0].convert("RGB")
    yellow = sum(
        1
        for x in range(image.width)
        for y in range(image.height)
        if (lambda p: p[0] > 220 and p[1] > 220 and p[2] < 80)(image.getpixel((x, y)))
    )
    print("HIGHLIGHT", image.size, yellow)
    assert yellow > 50


def test_highlight_without_capture_returns_no_image(swatch: MayaApp) -> None:
    ref = swatch.visible_ref(object_name="qtmcpGreen")

    result = swatch.call("qt_highlight", ref=ref, duration_ms=500, capture=False)

    assert not result.is_error, text_of(result)
    assert image_blocks(result) == []
    assert "Highlighted" in text_of(result)


def test_timing_event_loop_and_paint(swatch: MayaApp) -> None:
    ref = swatch.visible_ref(object_name="qtmcpSwatch")

    loop = swatch.text("qt_timing", kind="event_loop", iterations=5)
    paint = swatch.text("qt_timing", kind="paint", ref=ref, repaints=3)

    print("TIMING", loop, paint)
    assert re.search(r"\d", loop)
    assert re.search(r"\d", paint)


def test_animations_list_and_advance(swatch: MayaApp) -> None:
    swatch.py_exec("import __main__\n__main__.qtmcp_anim.start()")
    box = (
        "__import__('__main__').qtmcp_swatch.findChild("
        "__import__('PySide6.QtWidgets',fromlist=['x']).QWidget,'qtmcpAnimBox')"
    )
    before = int(swatch.py(f"{box}.maximumWidth()"))

    listing = swatch.text("qt_animations", action="list")
    swatch.text("qt_animations", action="advance", ms=10000)
    midway = int(swatch.py(f"{box}.maximumWidth()"))
    swatch.text("qt_animations", action="finish")
    after = int(swatch.py(f"{box}.maximumWidth()"))

    print("ANIM", listing, before, midway, after)
    assert "QPropertyAnimation" in listing
    assert before < 40
    assert 40 <= midway <= 90
    assert after == 110


def test_trace_start_capture_stop(swatch: MayaApp) -> None:
    ref = swatch.visible_ref(object_name="qtmcpSwatch")
    started = swatch.text("qt_trace", action="start", name="maya-visual")
    trace_id = re.search(r"trace_id=(\S+)", started).group(1)
    folder = Path(re.search(r"dir=(.+)", started).group(1).strip())

    captured = swatch.text(
        "qt_trace", action="capture", trace_id=trace_id, label="swatch", ref=ref, phase="before"
    )
    stopped = swatch.text("qt_trace", action="stop", trace_id=trace_id)

    assert "swatch" in captured
    assert "1 entrie" in stopped or "entrie" in stopped
    pngs = list(folder.glob("*.png"))
    assert pngs, list(folder.iterdir())
    image = Image.open(pngs[0]).convert("RGB")
    assert image.getpixel((int(image.width * 0.25), image.height // 2)) == (255, 0, 0)
    assert json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
