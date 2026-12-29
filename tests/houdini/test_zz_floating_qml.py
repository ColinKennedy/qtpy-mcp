"""The QML app in a floating Houdini window, next to the docked copy.

Named ``zz`` so it runs last: two copies of the app share every objectName, which would make
the other files' lookups ambiguous. The floating panel is closed again at the end.
"""

from __future__ import annotations

import re
import time
from collections.abc import Sized

from PIL import Image

from tests.houdini.conftest import FIXTURES, QmlPanel
from tests.real.conftest import png_of, text_of


def _quick_widget_refs(panel: QmlPanel) -> list[str]:
    """Return the refs of the visible QQuickWidgets."""
    out = text_of(panel.call("qt_find_widget", class_name="QQuickWidget", visible_only=True))

    return re.findall(r"\[ref=([^\]]+)\]", out)


def _find_floating_slider(panel: QmlPanel, docked: list[str]) -> tuple[list[str], str]:
    """Wait for the floating QQuickWidget and find its slider."""
    deadline = time.monotonic() + 30
    refs = _quick_widget_refs(panel)

    while len(refs) <= len(docked) and time.monotonic() < deadline:
        time.sleep(0.5)
        refs = _quick_widget_refs(panel)

    floating = [ref for ref in refs if ref not in docked]
    assert 1 == len(floating), f"expected one new QQuickWidget, got {refs} (docked {docked})"

    slider_out = panel.text(
        "qt_find_widget", object_name="amountSlider", root_ref=floating[0], visible_only=False
    )

    return floating, slider_out


def _assert_floating_copy_driven(
    panel: QmlPanel, image: Image.Image, colours: Sized | None
) -> None:
    """The floating slider set the parameter and the copy painted."""
    assert 77.0 == panel.app.parm("/obj/qml_demo/tx")
    assert image.width >= 300
    assert colours is None or len(colours) > 8


def test_floating_copy_is_driven_independently_and_captured(panel: QmlPanel) -> None:
    """Floating copy is driven independently and captured."""
    docked = _quick_widget_refs(panel)
    panel.app.run_script(FIXTURES / "scripts" / "float_panel.py")

    try:
        floating, slider_out = _find_floating_slider(panel, docked)
        slider = re.search(r"\[ref=([^\]]+)\]", slider_out)
        assert slider, slider_out
        panel.text("qt_set_value", ref=slider.group(1), value=77)
        image = png_of(panel.call("qt_screenshot", ref=floating[0]))
        colours = image.getcolors(maxcolors=1_000_000)

        _assert_floating_copy_driven(panel, image, colours)
    finally:
        panel.app.run_script(FIXTURES / "scripts" / "close_floating.py")
