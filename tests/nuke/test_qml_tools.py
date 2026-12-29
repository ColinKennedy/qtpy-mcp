"""The tool families against a QML app in Nuke.

The tool families against a non-trivial QML app open in Nuke (plain QtQuick and Controls,
as a QQuickWidget and as a QQuickView).

Everything is checked by values (properties, labels, Nuke state), not by pictures.
"""

from __future__ import annotations

import json
import time

import pytest

from tests.nuke.conftest import QmlDemo
from tests.real.conftest import text_of


def expect_property(demo: QmlDemo, name: str, prop: str, expected: object) -> None:
    """Assert that a demo item reaches a property value."""
    demo.text(
        "qt_expect", ref=demo.ref(name), kind="property", property_name=prop,
        expected=expected, timeout_ms=3000,
    )  # fmt: skip


def _has_visible(demo: QmlDemo, object_name: str) -> bool:
    """Whether the delegate exists (a ListView only creates the rows near the viewport)."""
    deadline = time.monotonic() + 5

    while time.monotonic() < deadline:
        found = demo.call("qt_find_widget", object_name=object_name, visible_only=True)

        if not found.is_error and "Found" in text_of(found):
            return True

        time.sleep(0.2)

    return False


def test_qml_items_are_listed_once(demo: QmlDemo) -> None:
    """QML items are listed once."""
    out = demo.text("qt_find_widget", object_name="amountSlider", visible_only=False)

    assert out.startswith("Found 1 widget")


def test_qml_tree_is_visible(demo: QmlDemo) -> None:
    """QML tree is visible."""
    tree = json.loads(demo.text("qt_qml", max_depth=3))

    assert tree["available"] is True
    assert "demoRoot" in json.dumps(tree)


def test_details_report_class_and_properties(demo: QmlDemo) -> None:
    """Details report class and properties."""
    out = demo.text("qt_widget_details", ref=demo.ref("amountSlider"))

    assert "value:" in out

    if demo.is_controls:
        assert "Class: Slider" in out


def test_set_property_and_expect_property(demo: QmlDemo) -> None:
    """Set property and expect property."""
    demo.text("qt_set_property", ref=demo.ref("amountSlider"), property_name="value", value=42)

    out = demo.text(
        "qt_expect", ref=demo.ref("amountSlider"), kind="property", property_name="value",
        expected=42, timeout_ms=3000,
    )  # fmt: skip
    assert out.startswith("OK")


def test_create_button_follows_the_name_field(demo: QmlDemo) -> None:
    """Create button follows the name field."""
    button = demo.ref("createButton")
    field = demo.ref("nameField")
    demo.text("qt_expect", ref=button, kind="enabled", expected=False)

    demo.text("qt_click", ref=field)
    demo.text("qt_type", ref=field, text="alpha")

    demo.text("qt_expect", ref=button, kind="enabled", expected=True, timeout_ms=3000)
    assert "alpha" == demo.label("nameField")


def test_disabled_control_refuses_a_click(demo: QmlDemo) -> None:
    """Disabled control refuses a click."""
    result = demo.call("qt_click", ref=demo.ref("createButton"))

    assert result.is_error
    assert "disabled" in text_of(result)


def test_clear_first_replaces_the_text(demo: QmlDemo) -> None:
    """Clear first replaces the text."""
    field = demo.ref("nameField")
    demo.text("qt_type", ref=field, text="first")

    demo.text("qt_type", ref=field, text="second", clear_first=True)

    assert "second" == demo.label("nameField")


def test_set_value_on_slider_and_checkbox(demo: QmlDemo) -> None:
    """Set value on slider and checkbox."""
    if not demo.is_controls:
        pytest.skip("covered by test_set_value_on_custom_items_says_what_to_use")

    demo.text("qt_set_value", ref=demo.ref("amountSlider"), value=40)
    demo.text("qt_set_value", ref=demo.ref("enabledCheck"), value=False)

    expect_property(demo, "amountSlider", "value", 40)
    demo.text("qt_expect", ref=demo.ref("enabledCheck"), kind="checked", expected=False)


def test_set_value_on_custom_items_says_what_to_use(demo: QmlDemo) -> None:
    """Custom items name the generic property route.

    Hand-made items (no Controls type) have no known value: the error says so, and the
    generic property route works on the same items.
    """
    if demo.is_controls:
        pytest.skip("the Controls demo has real controls")

    result = demo.call("qt_set_value", ref=demo.ref("amountSlider"), value=40)

    assert result.is_error
    assert "does not support" in text_of(result)
    demo.text("qt_set_property", ref=demo.ref("amountSlider"), property_name="value", value=40)
    expect_property(demo, "amountSlider", "value", 40)


def test_set_value_on_spinbox_and_combo(demo: QmlDemo) -> None:
    """Set value on spinbox and combo."""
    if not demo.is_controls:
        pytest.skip("the plain demo has no SpinBox or ComboBox")

    demo.text("qt_set_value", ref=demo.ref("countSpin"), value=7)
    demo.text("qt_set_value", ref=demo.ref("modeCombo"), value="Sphere")

    expect_property(demo, "countSpin", "value", 7)
    expect_property(demo, "modeCombo", "currentText", "Sphere")


def test_keyboard_moves_the_slider(demo: QmlDemo) -> None:
    """Keyboard moves the slider."""
    if not demo.is_controls:
        pytest.skip("only Controls' Slider has keyboard handling")

    slider = demo.ref("amountSlider")
    demo.text("qt_set_property", ref=slider, property_name="value", value=10)
    demo.text("qt_keys", ref=slider, keys="Right")

    expect_property(demo, "amountSlider", "value", 11)


def test_mouse_hover_and_click_on_a_tab(demo: QmlDemo) -> None:
    """Mouse hover and click on a tab."""
    demo.text("qt_mouse", ref=demo.ref("tabNodes"), action="move")

    demo.show_page("tabNodes")

    demo.text("qt_expect", ref=demo.ref("nodeList"), kind="visible", expected=True, timeout_ms=3000)


def test_popup_opens_and_closes(demo: QmlDemo) -> None:
    """Popup opens and closes."""
    demo.text("qt_click", ref=demo.ref("optionsButton"))

    if demo.is_controls:
        popup = demo.text("qt_active_popup")
        assert "optionsPopup" in popup
        assert "Modal" in popup

    demo.text("qt_set_property", ref=demo.ref("verboseCheck"), property_name="checked", value=True)
    demo.text(
        "qt_expect",
        ref=demo.ref("verboseCheck"),
        kind="property",
        property_name="checked",
        expected=True,
    )
    demo.text("qt_click", ref=demo.ref("closeOptions"))

    if demo.is_controls:
        deadline = time.monotonic() + 5

        while "optionsPopup" in demo.text("qt_active_popup") and time.monotonic() < deadline:
            time.sleep(0.2)

        assert "optionsPopup" not in demo.text("qt_active_popup")
    else:
        demo.text("qt_expect", ref=demo.ref("optionsPopup"), kind="visible", expected=False)


def test_modal_popup_blocks_the_page_underneath(demo: QmlDemo) -> None:
    """Modal popup blocks the page underneath."""
    demo.text("qt_click", ref=demo.ref("optionsButton"))

    result = demo.call("qt_click", ref=demo.ref("tabNodes"))

    assert result.is_error
    assert "covered" in text_of(result) or "not actionable" in text_of(result)
    demo.text("qt_click", ref=demo.ref("closeOptions"))


def test_locator_names_the_item(demo: QmlDemo) -> None:
    """Locator names the item."""
    out = demo.text("qt_generate_locator", ref=demo.ref("createButton"))

    assert "createButton" in out


def test_layout_and_visibility_tools_work_on_qml(demo: QmlDemo) -> None:
    # A fresh ref per call: Controls may rebuild an item between two calls.
    """Layout and visibility tools work on QML."""
    assert "visible" in demo.text("qt_check_visible", ref=demo.ref("amountSlider")).lower()
    assert demo.text("qt_describe_layout", ref=demo.ref("amountSlider"))
    assert demo.text("qt_neighbors", ref=demo.ref("amountSlider"))


def test_signal_spy_sees_a_qml_signal(demo: QmlDemo) -> None:
    """Signal spy sees a QML signal."""
    slider = demo.ref("amountSlider")
    started = demo.text("qt_signal_spy", action="start", ref=slider, signal="valueChanged")

    demo.text("qt_set_property", ref=slider, property_name="value", value=77)

    spy_id = json.loads(started)["spy_id"] if started.lstrip().startswith("{") else None

    if spy_id is None:
        events = demo.text("qt_signal_spy", action="read", ref=slider, signal="valueChanged")
    else:
        events = demo.text("qt_signal_spy", action="read", spy_id=spy_id)

    assert "valueChanged" in events or "77" in events


def test_input_method_text_reaches_the_field(demo: QmlDemo) -> None:
    """Input method text reaches the field."""
    field = demo.ref("nameField")
    demo.text("qt_click", ref=field)

    demo.text("qt_keys", ref=field, text="EF", method="ime")

    assert "EF" == demo.label("nameField")


def test_wheel_scrolls_a_qml_list(demo: QmlDemo) -> None:
    """Wheel scrolls a QML list."""
    demo.show_page("tabLog")
    log = demo.ref("logList")

    demo.text("qt_scroll", ref=log, dy=5)

    out = demo.text("qt_widget_details", ref=log)
    content_y = next(line for line in out.splitlines() if line.strip().startswith("contentY:"))
    assert float(content_y.split(":")[1]) > 0


def test_scroll_to_the_bottom_of_a_qml_list(demo: QmlDemo) -> None:
    """Scroll to the bottom of a QML list."""
    demo.show_page("tabLog")

    demo.text("qt_scroll", ref=demo.ref("logList"), to="bottom")

    assert _has_visible(demo, "log_79")
