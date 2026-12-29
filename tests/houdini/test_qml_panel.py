"""The tool families against a non-trivial QML app docked in Houdini (Qt 5.15, PySide2).

Everything is checked by values (properties, labels, scene state), not by pictures.
"""

from __future__ import annotations

import json
import time

from tests.houdini.conftest import QmlPanel
from tests.real.conftest import text_of


def test_qml_items_are_listed_once(panel: QmlPanel) -> None:
    """QML items are listed once."""
    out = panel.text("qt_find_widget", object_name="amountSlider", visible_only=False)

    assert out.startswith("Found 1 widget")


def test_qml_tree_is_visible_inside_the_quick_widget(panel: QmlPanel) -> None:
    """QML tree is visible inside the quick widget."""
    tree = json.loads(panel.text("qt_qml", max_depth=3))

    assert tree["available"] is True
    assert "demoRoot" in json.dumps(tree)


def test_details_report_class_and_properties(panel: QmlPanel) -> None:
    """Details report class and properties."""
    out = panel.text("qt_widget_details", ref=panel.ref("amountSlider"))

    assert "Class: Slider" in out
    assert "value:" in out


def test_set_property_and_expect_property(panel: QmlPanel) -> None:
    """Set property and expect property."""
    slider = panel.ref("amountSlider")

    panel.text("qt_set_property", ref=slider, property_name="value", value=42)

    out = panel.text(
        "qt_expect",
        ref=slider,
        kind="property",
        property_name="value",
        expected=42,
        timeout_ms=3000,
    )
    assert out.startswith("OK")


def test_create_button_follows_the_name_field(panel: QmlPanel) -> None:
    """Create button follows the name field."""
    button = panel.ref("createButton")
    field = panel.ref("nameField")
    panel.text("qt_expect", ref=button, kind="enabled", expected=False)

    panel.text("qt_click", ref=field)
    panel.text("qt_type", ref=field, text="alpha")

    panel.text("qt_expect", ref=button, kind="enabled", expected=True, timeout_ms=3000)
    assert "alpha" == panel.label("nameField")


def test_disabled_control_refuses_a_click(panel: QmlPanel) -> None:
    """Disabled control refuses a click."""
    result = panel.call("qt_click", ref=panel.ref("createButton"))

    assert result.is_error
    assert "disabled" in text_of(result)


def test_clear_first_replaces_the_text(panel: QmlPanel) -> None:
    """Clear first replaces the text."""
    field = panel.ref("nameField")
    panel.text("qt_type", ref=field, text="first")

    panel.text("qt_type", ref=field, text="second", clear_first=True)

    assert "second" == panel.label("nameField")


def test_set_value_on_slider_spinbox_combo_and_checkbox(panel: QmlPanel) -> None:
    """Set value on slider spinbox combo and checkbox."""
    panel.text("qt_set_value", ref=panel.ref("amountSlider"), value=40)
    panel.text("qt_set_value", ref=panel.ref("countSpin"), value=7)
    panel.text("qt_set_value", ref=panel.ref("modeCombo"), value="Sphere")
    panel.text("qt_set_value", ref=panel.ref("enabledCheck"), value=False)

    panel.text(
        "qt_expect", ref=panel.ref("amountSlider"), kind="property", property_name="value",
        expected=40, timeout_ms=3000,
    )  # fmt: skip
    panel.text(
        "qt_expect", ref=panel.ref("countSpin"), kind="property", property_name="value", expected=7
    )
    panel.text(
        "qt_expect", ref=panel.ref("modeCombo"), kind="property", property_name="currentText",
        expected="Sphere",
    )  # fmt: skip
    panel.text("qt_expect", ref=panel.ref("enabledCheck"), kind="checked", expected=False)


def test_keyboard_moves_the_slider(panel: QmlPanel) -> None:
    """Keyboard moves the slider."""
    slider = panel.ref("amountSlider")
    panel.text("qt_set_property", ref=slider, property_name="value", value=10)
    panel.text("qt_keys", ref=slider, keys="Right")

    panel.text(
        "qt_expect",
        ref=slider,
        kind="property",
        property_name="value",
        expected=11,
        timeout_ms=3000,
    )


def test_mouse_hover_and_click_on_a_tab(panel: QmlPanel) -> None:
    """Mouse hover and click on a tab."""
    panel.text("qt_mouse", ref=panel.ref("tabNodes"), action="move")

    panel.show_page("tabNodes")

    panel.text(
        "qt_expect", ref=panel.ref("nodeList"), kind="visible", expected=True, timeout_ms=3000
    )


def test_popup_opens_and_closes(panel: QmlPanel) -> None:
    """Popup opens and closes."""
    panel.text("qt_click", ref=panel.ref("optionsButton"))

    popup = panel.text("qt_active_popup")
    assert "optionsPopup" in popup
    assert "Modal" in popup

    panel.text("qt_set_value", ref=panel.ref("verboseCheck"), value=True)
    panel.text("qt_expect", ref=panel.ref("verboseCheck"), kind="checked", expected=True)
    panel.text("qt_click", ref=panel.ref("closeOptions"))
    deadline = time.monotonic() + 5

    while "optionsPopup" in panel.text("qt_active_popup") and time.monotonic() < deadline:
        time.sleep(0.2)

    assert "optionsPopup" not in panel.text("qt_active_popup")


def test_modal_popup_blocks_the_page_underneath(panel: QmlPanel) -> None:
    """Modal popup blocks the page underneath."""
    panel.text("qt_click", ref=panel.ref("optionsButton"))

    result = panel.call("qt_click", ref=panel.ref("tabNodes"))

    assert result.is_error
    assert "covered" in text_of(result) or "not actionable" in text_of(result)
    panel.text("qt_click", ref=panel.ref("closeOptions"))


def test_locator_names_the_item(panel: QmlPanel) -> None:
    """Locator names the item."""
    out = panel.text("qt_generate_locator", ref=panel.ref("createButton"))

    assert "createButton" in out


def _assert_layout_tools_answer(panel: QmlPanel, slider: str) -> None:
    """The visibility and layout tools answer for the QML item."""
    assert "visible" in panel.text("qt_check_visible", ref=slider).lower()
    assert panel.text("qt_describe_layout", ref=slider)
    assert panel.text("qt_neighbors", ref=slider)


def test_layout_and_visibility_tools_work_on_qml(panel: QmlPanel) -> None:
    """Layout and visibility tools work on QML."""
    slider = panel.ref("amountSlider")

    _assert_layout_tools_answer(panel, slider)


def test_signal_spy_sees_a_qml_signal(panel: QmlPanel) -> None:
    """Signal spy sees a QML signal."""
    slider = panel.ref("amountSlider")
    started = panel.text("qt_signal_spy", action="start", ref=slider, signal="valueChanged")

    panel.text("qt_set_property", ref=slider, property_name="value", value=77)

    spy_id = json.loads(started)["spy_id"] if started.lstrip().startswith("{") else None

    if spy_id is None:
        events = panel.text("qt_signal_spy", action="read", ref=slider, signal="valueChanged")
    else:
        events = panel.text("qt_signal_spy", action="read", spy_id=spy_id)

    assert "valueChanged" in events or "77" in events


def test_input_method_text_reaches_the_field(panel: QmlPanel) -> None:
    """Input method text reaches the field."""
    field = panel.ref("nameField")
    panel.text("qt_click", ref=field)

    panel.text("qt_keys", ref=field, text="EF", method="ime")

    assert "EF" == panel.label("nameField")


def test_wheel_scrolls_a_qml_list(panel: QmlPanel) -> None:
    """Wheel scrolls a QML list."""
    panel.show_page("tabLog")
    log = panel.ref("logList")

    panel.text("qt_scroll", ref=log, dy=5)

    out = panel.text("qt_widget_details", ref=log)
    content_y = next(line for line in out.splitlines() if line.strip().startswith("contentY:"))
    assert float(content_y.split(":")[1]) > 0


def test_scroll_to_the_bottom_of_a_qml_list(panel: QmlPanel) -> None:
    """Scroll to the bottom of a QML list."""
    panel.show_page("tabLog")

    panel.text("qt_scroll", ref=panel.ref("logList"), to="bottom")

    assert _eventually_visible(panel, "log_79")


def _eventually_visible(panel: QmlPanel, object_name: str) -> bool:
    """Whether the delegate exists (a ListView only creates the rows near the viewport)."""
    deadline = time.monotonic() + 5

    while time.monotonic() < deadline:
        found = panel.call("qt_find_widget", object_name=object_name, visible_only=True)

        if not found.is_error and "Found" in text_of(found):
            return True

        time.sleep(0.2)

    return False
