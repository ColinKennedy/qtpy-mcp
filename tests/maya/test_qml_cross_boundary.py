"""Goals that span Maya and a QML app open in it: one tool set, one instance, one ref space.

Every test ends in a value check on the other side of the boundary. They run for both QML demos
(plain QtQuick and QtQuick.Controls) in both hostings (QQuickWidget and QQuickView).
"""

from __future__ import annotations

import time
from collections.abc import Callable

from tests.maya.qml_support import QmlDemo
from tests.real.conftest import text_of


def eventually(check: Callable[[], bool], seconds: float = 8.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.2)
    return False


def test_qml_slider_drives_a_maya_attribute(demo: QmlDemo) -> None:
    demo.text("qt_set_property", ref=demo.ref("amountSlider"), property_name="value", value=60)

    assert eventually(lambda: demo.amount() == 60.0)


def test_maya_attribute_drives_the_qml_slider(demo: QmlDemo) -> None:
    demo.set_amount(15)

    assert eventually(lambda: demo.label("amountLabel") == "15")
    demo.text(
        "qt_expect", ref=demo.ref("amountSlider"), kind="property", property_name="value",
        expected=15, timeout_ms=3000,
    )  # fmt: skip


def test_qml_button_creates_a_maya_node(demo: QmlDemo) -> None:
    field = demo.ref("nameField")
    demo.text("qt_click", ref=field)
    demo.text("qt_type", ref=field, text="alpha")
    demo.text("qt_click", ref=demo.ref("createButton"))

    assert eventually(lambda: "alpha" in demo.scene_nodes())
    assert demo.label("statusLabel") == "created alpha"


def test_maya_node_appears_in_the_qml_list(demo: QmlDemo) -> None:
    demo.make_node("beta")

    demo.show_page("tabNodes")

    assert eventually(lambda: demo.has("row_beta"))


def test_drag_a_qml_row_onto_the_drop_area(demo: QmlDemo) -> None:
    demo.make_node("gamma")
    demo.show_page("tabNodes")
    assert eventually(lambda: demo.has("row_gamma"))

    demo.text("qt_drag", source=demo.ref("row_gamma"), target=demo.ref("dropArea"), steps=20)

    assert eventually(lambda: "gamma" in demo.label("droppedLabel"))
    assert demo.label("statusLabel") == "dropped gamma"


def test_external_text_dropped_on_the_drop_area(demo: QmlDemo) -> None:
    demo.show_page("tabNodes")

    demo.text("qt_drop", target=demo.ref("dropArea"), text="delta")

    assert eventually(lambda: "delta" in demo.label("droppedLabel"))


def test_alternating_maya_and_qml_calls_need_no_instance_switch(demo: QmlDemo) -> None:
    demo.set_amount(5)
    assert eventually(lambda: demo.label("amountLabel") == "5")

    demo.text("qt_set_property", ref=demo.ref("amountSlider"), property_name="value", value=9)
    assert eventually(lambda: demo.amount() == 9.0)

    demo.set_amount(3)
    assert eventually(lambda: demo.label("amountLabel") == "3")


def test_popup_choice_in_qml_does_not_disturb_maya(demo: QmlDemo) -> None:
    before = demo.scene_nodes()
    demo.text("qt_click", ref=demo.ref("optionsButton"))
    demo.text("qt_set_property", ref=demo.ref("verboseCheck"), property_name="checked", value=True)
    demo.text("qt_click", ref=demo.ref("closeOptions"))

    assert demo.scene_nodes() == before
    assert demo.app.alive()
    assert "Found" in text_of(demo.call("qt_find_widget", class_name="QMenuBar"))
