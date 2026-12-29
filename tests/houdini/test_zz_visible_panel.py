"""The QML demo as a person sees it: painted on screen, and driven through the tools.

A ``QQuickWidget`` in a Python Panel reads fine through every tool but shows blank on screen in
Houdini 20.5. The ``qml_demo_view`` panel hosts the same QML in a ``QQuickView`` inside a window
container, which does paint. This test looks at the real pixels of that window once.

Named ``zz`` so it runs after the files whose lookups the second copy of the app would make
ambiguous; the floating panel is closed again at the end.
"""

from __future__ import annotations

import re
import sys
import time

import pytest

from tests.houdini.conftest import FIXTURES, QmlPanel
from tests.real.conftest import text_of

pytestmark = pytest.mark.skipif(
    sys.platform != "win32", reason="PrintWindow capture is Windows-only"
)


def slider_refs(panel: QmlPanel) -> list[str]:
    """Return the refs of every amount slider."""
    out = text_of(panel.call("qt_find_widget", object_name="amountSlider", visible_only=False))

    return re.findall(r"\[ref=([^\]]+)\]", out)


def test_visible_panel_paints_and_drives_houdini(panel: QmlPanel) -> None:
    """Visible panel paints and drives Houdini."""
    from tests.winshot import capture_window

    before = slider_refs(panel)
    panel.app.run_script(FIXTURES / "scripts" / "float_view_panel.py")

    try:
        deadline = time.monotonic() + 30
        new = [ref for ref in slider_refs(panel) if ref not in before]

        while not new and time.monotonic() < deadline:
            time.sleep(0.5)
            new = [ref for ref in slider_refs(panel) if ref not in before]

        assert len(new) == 1, f"expected one new amountSlider, got {new}"

        panel.text("qt_set_value", ref=new[0], value=64)
        assert panel.app.parm("/obj/qml_demo/tx") == 64.0

        time.sleep(2)  # let the window paint after the change
        image = capture_window(panel.app.pid, width=(380, 520), height=(560, 760))
        assert image is not None, "the floating panel window was not found"
        colours = image.getcolors(maxcolors=1_000_000)

        # A blank panel is one flat colour; the controls add many.
        assert colours is None or len(colours) > 30, f"the panel painted {len(colours)} colours"
    finally:
        panel.app.run_script(FIXTURES / "scripts" / "close_floating.py")
