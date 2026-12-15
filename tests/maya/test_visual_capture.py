"""Screenshots, recording and visual checks on a real Maya (plain widgets)."""

from __future__ import annotations

import base64
import io
import time

import pytest
from PIL import Image

from tests.maya.conftest import FIXTURES, MayaApp
from tests.real.conftest import png_of, text_of

SCRIPTS = FIXTURES / "scripts"


@pytest.fixture(scope="module")
def swatch(maya: MayaApp) -> MayaApp:
    maya.run_script(SCRIPTS / "visual_widget.py")
    time.sleep(1.5)
    return maya


def distinct(image: Image.Image) -> int:
    colours = image.getcolors(maxcolors=1_000_000)
    return len(colours) if colours is not None else 1_000_000


def test_swatch_screenshot_has_the_known_colours(swatch: MayaApp) -> None:
    ref = swatch.visible_ref(object_name="qtmcpSwatch")

    result = swatch.call("qt_screenshot", ref=ref)

    assert not result.is_error, text_of(result)
    image = png_of(result)
    assert (image.width, image.height) == (200, 120) or image.width >= 200
    scale = image.width / 200
    assert image.getpixel((int(50 * scale), int(60 * scale))) == (255, 0, 0)
    assert image.getpixel((int(150 * scale), int(30 * scale))) == (0, 255, 0)
    assert image.getpixel((int(150 * scale), int(90 * scale))) == (0, 0, 255)


def test_scale_option_downscales(swatch: MayaApp) -> None:
    ref = swatch.visible_ref(object_name="qtmcpSwatch")

    image = png_of(swatch.call("qt_screenshot", ref=ref, max_width=100))

    assert image.width == 100
    assert image.getpixel((25, 30)) == (255, 0, 0)


def test_child_widget_capture_is_one_colour(swatch: MayaApp) -> None:
    ref = swatch.visible_ref(object_name="qtmcpGreen")

    image = png_of(swatch.call("qt_screenshot", ref=ref))

    assert image.getcolors() == [(image.width * image.height, (0, 255, 0))]


def test_jpeg_format(swatch: MayaApp) -> None:
    ref = swatch.visible_ref(object_name="qtmcpSwatch")
    result = swatch.call("qt_screenshot", ref=ref, format="jpeg", quality=90)
    block = next(c for c in result.content if c.type == "image")

    image = Image.open(io.BytesIO(base64.b64decode(block.data)))

    assert image.format == "JPEG"
    assert image.size[0] >= 200


def test_annotate_draws_numbered_boxes_on_a_cmds_window(swatch: MayaApp) -> None:
    ref = swatch.visible_ref(object_name="qtmcpShot")
    plain = png_of(swatch.call("qt_screenshot", ref=ref))

    result = swatch.call("qt_screenshot", ref=ref, annotate=True)

    assert not result.is_error, text_of(result)
    assert "qtmcpShotButton" in text_of(result) or "Shot Button" in text_of(result)
    annotated = png_of(result)
    assert annotated.size == plain.size
    assert annotated.tobytes() != plain.tobytes()


def test_cmds_window_by_name(swatch: MayaApp) -> None:
    ref = swatch.visible_ref(object_name="qtmcpShot")

    image = png_of(swatch.call("qt_screenshot", ref=ref))

    assert (image.width, image.height) == (300, 200)
    assert distinct(image) >= 3


def test_cmds_window_by_title(swatch: MayaApp) -> None:
    image = png_of(
        swatch.call("qt_screenshot", window_title="qtmcp shot window", class_name="QWidget")
    )

    assert image.width >= 100
    assert distinct(image) >= 2


def test_main_window_is_not_blank(swatch: MayaApp) -> None:
    ref = swatch.visible_ref(object_name="MayaWindow")

    result = swatch.call("qt_screenshot", ref=ref)

    assert not result.is_error, text_of(result)
    image = png_of(result)
    print("MAIN", image.size, distinct(image), text_of(result))
    assert image.width >= 800
    assert distinct(image) > 50


def test_dialog_screenshot_is_its_colour(swatch: MayaApp) -> None:
    swatch.run_script(SCRIPTS / "visual_popups.py")
    time.sleep(1)
    ref = swatch.visible_ref(object_name="qtmcpDialog")

    image = png_of(swatch.call("qt_screenshot", ref=ref))

    assert (image.width, image.height) == (220, 140)
    assert image.getpixel((5, 5)) == (255, 0, 255)


def test_menu_screenshot_has_text_and_entries(swatch: MayaApp) -> None:
    swatch.run_script(SCRIPTS / "visual_popups.py")
    time.sleep(1)
    ref = swatch.visible_ref(object_name="qtmcpMenu")

    result = swatch.call("qt_screenshot", ref=ref)

    assert not result.is_error, text_of(result)
    image = png_of(result)
    print("MENU", image.size, distinct(image), text_of(result))
    assert image.width > 50
    assert image.height > 40
    assert distinct(image) >= 3


def tag_viewport(app: MayaApp) -> str:
    """Name Maya's active 3D view widget so it can be found; returns its class name."""
    app.py_exec(
        "import shiboken6, __main__\n"
        "from maya import OpenMayaUI\n"
        "from PySide6 import QtWidgets\n"
        "view = OpenMayaUI.M3dView.active3dView()\n"
        "w = shiboken6.wrapInstance(int(view.widget()), QtWidgets.QWidget)\n"
        "w.setObjectName('qtmcpViewport')\n"
        "__main__.qtmcp_viewport = w\n"
    )
    return app.py("__import__('__main__').qtmcp_viewport.metaObject().className()")


def test_viewport_screenshot_shows_the_scene(swatch: MayaApp) -> None:
    """Maya's GL viewport is a child widget whose Qt render is black; the screen rect is used."""
    swatch.mel("polyCube -n vizCube; select -clear; refresh -f")
    assert tag_viewport(swatch) == "QmayaGLWidget"
    ref = swatch.visible_ref(object_name="qtmcpViewport")

    result = swatch.call("qt_screenshot", ref=ref)

    assert not result.is_error, text_of(result)
    assert "screen pixels" in text_of(result)
    image = png_of(result)
    assert image.width > 200
    assert distinct(image) > 5, image.getcolors(10)
    assert image.getpixel((image.width // 2, image.height // 2)) != (0, 0, 0)
