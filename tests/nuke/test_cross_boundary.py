"""Goals that span Nuke and a QML app open in it: one tool set, one instance, one ref space.

Every test ends in a value check on the other side of the boundary. They run for both QML demos
(plain QtQuick and QtQuick.Controls) in both hostings (QQuickWidget and QQuickView).
"""

from __future__ import annotations

import time
from collections.abc import Callable

from tests.nuke.conftest import QmlDemo
from tests.real.conftest import text_of


def eventually(check: Callable[[], bool], seconds: float = 8.0) -> bool:
    """Poll ``check`` until it is true or the time runs out."""
    deadline = time.monotonic() + seconds

    while time.monotonic() < deadline:
        if check():
            return True

        time.sleep(0.2)

    return False


def _amount(demo: QmlDemo) -> float:
    """Return the demo node's ``amount`` knob value."""
    return float(demo.app.py("nuke.toNode('qml_demo')['amount'].value()"))


def _node_names(demo: QmlDemo) -> list[str]:
    """Return the names of all nodes in Nuke."""
    return (
        demo.app.py("sorted(n.name() for n in nuke.allNodes())")
        .strip("[]")
        .replace("'", "")
        .split(", ")
    )


def test_qml_slider_drives_a_nuke_knob(demo: QmlDemo) -> None:
    """QML slider drives a Nuke knob."""
    demo.text("qt_set_property", ref=demo.ref("amountSlider"), property_name="value", value=60)

    assert eventually(lambda: _amount(demo) == 60.0)


def test_nuke_knob_drives_the_qml_slider(demo: QmlDemo) -> None:
    """Nuke knob drives the QML slider."""
    demo.app.py("nuke.toNode('qml_demo')['amount'].setValue(15)")

    assert eventually(lambda: demo.label("amountLabel") == "15")
    demo.text(
        "qt_expect", ref=demo.ref("amountSlider"), kind="property", property_name="value",
        expected=15, timeout_ms=3000,
    )  # fmt: skip


def test_qml_button_creates_a_nuke_node(demo: QmlDemo) -> None:
    """QML button creates a Nuke node."""
    field = demo.ref("nameField")
    demo.text("qt_click", ref=field)
    demo.text("qt_type", ref=field, text="alpha")
    demo.text("qt_click", ref=demo.ref("createButton"))

    assert eventually(lambda: "alpha" in _node_names(demo))
    assert "created alpha" == demo.label("statusLabel")


def test_nuke_node_appears_in_the_qml_list(demo: QmlDemo) -> None:
    """Nuke node appears in the QML list."""
    demo.app.py("nuke.nodes.NoOp().setName('beta')")

    demo.show_page("tabNodes")

    assert eventually(lambda: demo.has("row_beta"))


def test_drag_a_qml_row_onto_the_drop_area(demo: QmlDemo) -> None:
    """Drag a QML row onto the drop area."""
    demo.app.py("nuke.nodes.NoOp().setName('gamma')")
    demo.show_page("tabNodes")
    assert eventually(lambda: demo.has("row_gamma"))

    demo.text("qt_drag", source=demo.ref("row_gamma"), target=demo.ref("dropArea"), steps=20)

    assert eventually(lambda: "gamma" in demo.label("droppedLabel"))
    assert "dropped gamma" == demo.label("statusLabel")


def test_external_text_dropped_on_the_drop_area(demo: QmlDemo) -> None:
    """External text dropped on the drop area."""
    demo.show_page("tabNodes")

    demo.text("qt_drop", target=demo.ref("dropArea"), text="delta")

    assert eventually(lambda: "delta" in demo.label("droppedLabel"))


def test_alternating_nuke_and_qml_calls_need_no_instance_switch(demo: QmlDemo) -> None:
    """Alternating Nuke and QML calls need no instance switch."""
    demo.app.py("nuke.toNode('qml_demo')['amount'].setValue(5)")
    assert eventually(lambda: demo.label("amountLabel") == "5")

    demo.text("qt_set_property", ref=demo.ref("amountSlider"), property_name="value", value=9)
    assert eventually(lambda: _amount(demo) == 9.0)

    demo.app.py("nuke.toNode('qml_demo')['amount'].setValue(3)")
    assert eventually(lambda: demo.label("amountLabel") == "3")


def _assert_nuke_untouched(demo: QmlDemo, before: list[str]) -> None:
    """Nuke kept its nodes and main window."""
    assert _node_names(demo) == before
    assert demo.app.alive()
    assert "Found" in text_of(demo.call("qt_find_widget", class_name="QMainWindow"))


def test_popup_choice_in_qml_does_not_disturb_nuke(demo: QmlDemo) -> None:
    """Popup choice in QML does not disturb Nuke."""
    before = _node_names(demo)
    demo.text("qt_click", ref=demo.ref("optionsButton"))
    demo.text("qt_set_property", ref=demo.ref("verboseCheck"), property_name="checked", value=True)
    demo.text("qt_click", ref=demo.ref("closeOptions"))

    _assert_nuke_untouched(demo, before)
