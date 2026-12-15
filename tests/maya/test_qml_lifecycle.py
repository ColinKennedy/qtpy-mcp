"""QML windows opened and closed again and again inside Maya, with refs held across the close.

PySide6 ties wrappers of child objects to their parent wrapper, so stale refs and "C++ object
already deleted" are the historical failure. A closed window must give a clear error, never a
crash, and the next window must work.
"""

from __future__ import annotations

import re

import pytest

from tests.maya.conftest import MayaApp
from tests.maya.qml_support import HOSTINGS, close_qml, open_qml
from tests.real.conftest import text_of

BAD = ("already deleted", "Traceback", "access violation")


def collect_garbage(maya: MayaApp) -> None:
    maya.py_exec("import gc; gc.collect(); gc.collect()")


@pytest.mark.parametrize("hosting", HOSTINGS)
@pytest.mark.parametrize("qml", ["demo_controls", "demo_plain"])
def test_open_use_close_repeatedly(maya: MayaApp, hosting: str, qml: str) -> None:
    for round_number in range(3):
        demo = open_qml(maya, qml, hosting)
        slider = demo.ref("amountSlider")
        demo.text("qt_set_property", ref=slider, property_name="value", value=10 + round_number)
        demo.text("qt_expect", ref=slider, kind="property", property_name="value",
                  expected=10 + round_number, timeout_ms=3000)  # fmt: skip
        collect_garbage(maya)
        # the ref still resolves after a collection while the window is open
        assert "value" in demo.text("qt_widget_details", ref=slider)
        close_qml(maya, hosting)
        collect_garbage(maya)

        stale = maya.call("qt_widget_details", ref=slider)

        assert stale.is_error, "a ref to a closed QML window must be an error"
        message = text_of(stale)
        assert not any(bad in message for bad in BAD), message
        assert maya.alive()
    # and a fresh window still works after all the churn
    demo = open_qml(maya, qml, hosting)
    try:
        assert re.search(r"\[ref=", demo.text("qt_find_widget", object_name="amountSlider"))
    finally:
        close_qml(maya, hosting)


@pytest.mark.parametrize("hosting", HOSTINGS)
def test_every_tool_keeps_working_on_refs_across_many_calls_and_collections(
    maya: MayaApp, hosting: str
) -> None:
    demo = open_qml(maya, "demo_controls", hosting)
    try:
        field = demo.ref("nameField")
        slider = demo.ref("amountSlider")
        for number in range(15):
            demo.text("qt_set_property", ref=slider, property_name="value", value=number)
            assert "value" in demo.text("qt_widget_details", ref=slider)
            demo.text("qt_get_text", ref=field)
            demo.text("qt_describe_layout", ref=slider)
            demo.text("qt_neighbors", ref=slider)
            assert not demo.call("qt_screenshot", ref=slider).is_error
            if number % 4 == 0:
                collect_garbage(maya)
        out = demo.text("qt_find_widget", object_name="amountSlider", visible_only=False)
        assert not any(bad in out for bad in BAD), out
        assert not any(bad in demo.text("qt_qml", max_depth=2) for bad in BAD)
    finally:
        close_qml(maya, hosting)
