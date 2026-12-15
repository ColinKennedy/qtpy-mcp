"""A 1000-row ListView and running animations while screenshots and GIFs are taken in Maya."""

from __future__ import annotations

import base64
import io
import re
import time
from collections.abc import Iterator

import pytest

from tests.maya.conftest import MayaApp
from tests.maya.qml_support import HOSTINGS, QmlDemo, close_qml, open_qml
from tests.real.conftest import png_of, text_of


@pytest.fixture(scope="module", params=HOSTINGS)
def load(request: pytest.FixtureRequest, maya: MayaApp) -> Iterator[QmlDemo]:
    page = open_qml(maya, "load", request.param)
    yield page
    close_qml(maya, request.param)


def spinner_x(page: QmlDemo) -> float:
    out = page.text("qt_widget_details", ref=page.ref("spinner"))
    line = next(line for line in out.splitlines() if re.match(r"\s*x:", line))
    return float(line.split(":")[1])


def test_big_list_reports_all_rows_and_scrolls_to_the_end(load: QmlDemo) -> None:
    view = load.ref("bigList")

    count = load.text("qt_item_view", ref=view, action="count")
    load.text("qt_scroll", ref=view, to="bottom")

    assert "1000" in count
    assert load.has("big_999") or load.has("big_998") or load.has("big_997")


def test_screenshot_while_the_animation_runs(load: QmlDemo) -> None:
    for _ in range(4):
        image = png_of(load.call("qt_screenshot", ref=load.ref("demoRoot"), full_window=True))
        assert image.width >= 300 and image.height >= 300
        colours = image.getcolors(maxcolors=100_000)
        assert colours is None or len(colours) >= 3


def test_animation_actually_moves_between_two_reads(load: QmlDemo) -> None:
    first = spinner_x(load)
    time.sleep(0.4)

    assert spinner_x(load) != first


def test_gif_has_several_different_frames(load: QmlDemo) -> None:
    from PIL import Image

    result = load.call("qt_record", action="gif", ref=load.ref("demoRoot"), duration=1.5, fps=6.0)

    assert not result.is_error, text_of(result)
    block = next(c for c in result.content if c.type == "image")
    with Image.open(io.BytesIO(base64.b64decode(block.data))) as gif:
        assert gif.n_frames > 1
        frames = []
        for index in range(gif.n_frames):
            gif.seek(index)
            frames.append(gif.convert("RGB").tobytes())
    assert len(set(frames)) > 1, "every GIF frame is identical: the animation did not record"


def test_screenshot_and_gif_while_scrolling_a_big_list(load: QmlDemo) -> None:
    view = load.ref("bigList")
    for _ in range(3):
        load.text("qt_scroll", ref=view, dy=10)
        assert not load.call("qt_screenshot", ref=view).is_error
    result = load.call("qt_record", action="gif", ref=view, duration=0.8, fps=5.0)

    assert not result.is_error, text_of(result)
