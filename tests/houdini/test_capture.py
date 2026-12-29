"""Whole-window capture of a Qt widget window, the docked QML app and a short recording.

Pictures are a last resort: this file takes three captures and the floating-window test takes
the fourth, which is the cap. They only show that a Qt window, a QQuickWidget and a recording
come back as real pixels. The checks are numeric (size and colour variety), so nothing here
needs anyone to look at an image.
"""

from __future__ import annotations

from PIL import Image

from tests.houdini.conftest import QmlPanel
from tests.real.conftest import png_of, text_of

MIN_DISTINCT_COLOURS = 8


def _distinct_colours(image: object) -> int:
    """Count the colours in the image, capped at one million."""
    colours = image.getcolors(maxcolors=1_000_000)  # type: ignore[attr-defined]

    return len(colours) if colours is not None else 1_000_000


def _assert_panel_painted(image: Image.Image) -> None:
    """The image covers the panel and shows real content."""
    assert image.width >= 300
    assert image.height >= 400
    assert _distinct_colours(image) >= MIN_DISTINCT_COLOURS


def test_screenshot_of_the_docked_qml_panel(panel: QmlPanel) -> None:
    """Screenshot of the docked QML panel."""
    host = panel.app.ref(class_name="QQuickWidget", object_name="QT_Feel")

    image = png_of(panel.call("qt_screenshot", ref=host))

    _assert_panel_painted(image)


def test_screenshot_of_a_houdini_qt_widget_window(panel: QmlPanel) -> None:
    """A real Qt widget window (Houdini's Python shell editor), not an OpenGL ``RE_Window``.

    Houdini's own panes are OpenGL windows whose pixels Qt cannot read back: they capture as
    one flat colour, so they cannot be used to prove capture works.
    """
    editor = panel.app.ref(class_name="QPlainTextEdit")

    image = png_of(panel.call("qt_screenshot", ref=editor))

    assert image.width > 100
    assert image.height > 20


def test_short_recording_of_the_panel(panel: QmlPanel) -> None:
    """Short recording of the panel."""
    host = panel.app.ref(class_name="QQuickWidget", object_name="QT_Feel")

    result = panel.call("qt_record", action="gif", ref=host, duration=1.0, fps=5.0)

    assert not result.is_error
    assert "GIF:" in text_of(result)
