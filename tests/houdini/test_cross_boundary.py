"""Goals that span Houdini and the QML app: one tool set, one instance, one ref space.

Every test ends in a value check on the other side of the boundary.
"""

from __future__ import annotations

import time
from collections.abc import Callable

from tests.houdini.conftest import QmlPanel
from tests.real.conftest import text_of


def eventually(check: Callable[[], bool], seconds: float = 8.0) -> bool:
    """Poll ``check`` until it is true or the time runs out."""
    deadline = time.monotonic() + seconds

    while time.monotonic() < deadline:
        if check():
            return True

        time.sleep(0.2)

    return False


def _has_item(panel: QmlPanel, object_name: str) -> bool:
    """Whether a QML item with this objectName exists (rows appear when Houdini nodes do)."""
    result = panel.call("qt_find_widget", object_name=object_name, visible_only=False)

    return not result.is_error and "Found" in text_of(result)


def test_qml_slider_drives_a_houdini_parameter(panel: QmlPanel) -> None:
    """QML slider drives a Houdini parameter."""
    panel.text("qt_set_property", ref=panel.ref("amountSlider"), property_name="value", value=60)

    assert eventually(lambda: panel.app.parm("/obj/qml_demo/tx") == 60.0)


def test_slider_keyboard_steps_reach_houdini(panel: QmlPanel) -> None:
    """Slider keyboard steps reach Houdini."""
    slider = panel.ref("amountSlider")
    panel.text("qt_set_property", ref=slider, property_name="value", value=20)
    panel.text("qt_keys", ref=slider, keys="Right")

    assert eventually(lambda: panel.app.parm("/obj/qml_demo/tx") == 21.0)


def test_houdini_parameter_drives_the_qml_slider(panel: QmlPanel) -> None:
    """Houdini parameter drives the QML slider."""
    panel.app.hscript("opparm /obj/qml_demo tx 15")

    assert eventually(lambda: panel.label("amountLabel") == "15")
    panel.text(
        "qt_expect",
        ref=panel.ref("amountSlider"),
        kind="property",
        property_name="value",
        expected=15,
        timeout_ms=3000,
    )


def test_qml_button_creates_a_houdini_node(panel: QmlPanel) -> None:
    """QML button creates a Houdini node."""
    field = panel.ref("nameField")
    panel.text("qt_click", ref=field)
    panel.text("qt_type", ref=field, text="alpha")
    panel.text("qt_click", ref=panel.ref("createButton"))

    assert eventually(lambda: "alpha" in panel.app.children())
    assert "created alpha" == panel.label("statusLabel")


def test_houdini_node_appears_in_the_qml_list(panel: QmlPanel) -> None:
    """Houdini node appears in the QML list."""
    panel.app.hscript("opcf /obj")
    panel.app.hscript("opadd geo beta")

    panel.show_page("tabNodes")

    assert eventually(lambda: "beta" in panel.app.children())
    assert eventually(lambda: _has_item(panel, "row_beta"))


def test_drag_a_qml_row_onto_the_drop_area(panel: QmlPanel) -> None:
    """Drag a QML row onto the drop area."""
    panel.app.hscript("opcf /obj")
    panel.app.hscript("opadd geo gamma")
    panel.show_page("tabNodes")
    assert eventually(lambda: _has_item(panel, "row_gamma"))

    panel.text("qt_drag", source=panel.ref("row_gamma"), target=panel.ref("dropArea"), steps=20)

    assert eventually(lambda: "gamma" in panel.label("droppedLabel"))
    assert "dropped gamma" == panel.label("statusLabel")


def test_external_text_dropped_on_the_drop_area(panel: QmlPanel) -> None:
    """External text dropped on the drop area."""
    panel.show_page("tabNodes")

    panel.text("qt_drop", target=panel.ref("dropArea"), text="delta")

    assert eventually(lambda: "delta" in panel.label("droppedLabel"))


def test_alternating_houdini_and_qml_calls_need_no_instance_switch(panel: QmlPanel) -> None:
    """One flow: hscript, QML, hscript, QML; the same pid addresses both halves."""
    panel.app.hscript("opparm /obj/qml_demo tx 5")
    assert eventually(lambda: panel.label("amountLabel") == "5")

    panel.text("qt_set_value", ref=panel.ref("amountSlider"), value=9)
    assert eventually(lambda: panel.app.parm("/obj/qml_demo/tx") == 9.0)

    panel.app.hscript("opparm /obj/qml_demo tx 3")
    assert eventually(lambda: panel.label("amountLabel") == "3")


def test_popup_choice_in_qml_does_not_disturb_houdini(panel: QmlPanel) -> None:
    """Popup choice in QML does not disturb Houdini."""
    before = panel.app.children()
    panel.text("qt_click", ref=panel.ref("optionsButton"))
    panel.text("qt_set_value", ref=panel.ref("verboseCheck"), value=True)
    panel.text("qt_click", ref=panel.ref("closeOptions"))

    assert panel.app.children() == before
    assert panel.app.alive()
