"""Actions and values: every effect is read back through ``maya.cmds`` or Python state."""

from __future__ import annotations

import json
import re

import pytest

from tests.maya.conftest import MayaApp
from tests.maya.widgets_support import (
    SCRIPTS,
    build_windows,
    cmds,
    extra_state,
    object_ref,
    panel_state,
    ref_in,
)
from tests.real.conftest import text_of


@pytest.fixture(autouse=True)
def ui(maya: MayaApp) -> MayaApp:
    """Fresh windows and scene state for every test."""
    build_windows(maya)
    return maya


def widget(ui: MayaApp, name: str, class_name: str = "") -> str:
    """Ref of the widget whose objectName is exactly ``name`` (the search is a substring match)."""
    query = {"object_name": name}
    if class_name:
        query["class_name"] = class_name
    found = ui.text("qt_find_widget", visible_only=False, **query)
    exact = re.search(rf'"{re.escape(name)}" \[ref=([^\]]+)\]', found)
    assert exact, f"no widget named exactly {name!r}: {found}"
    return exact.group(1)


def error_of(ui: MayaApp, tool: str, **args: object) -> str:
    result = ui.call(tool, **args)
    assert result.is_error, f"{tool} should have failed: {text_of(result)}"
    return text_of(result)


def translate_x(ui: MayaApp) -> float:
    return float(cmds(ui, "getAttr('qtmcpCube.translateX')"))


# ------------------------------------------------------------------- click


def test_click_button_runs_its_command(ui: MayaApp) -> None:
    ref = widget(ui, "qtmcpButton")

    for _ in range(3):
        assert ui.text("qt_click", ref=ref) == "Clicked."

    assert panel_state(ui)["clicks"] == 3


def test_click_check_box_toggles_it(ui: MayaApp) -> None:
    ref = widget(ui, "qtmcpCheck")

    ui.text("qt_click", ref=ref)
    first = (panel_state(ui)["check"], cmds(ui, "checkBox('qtmcpCheck', query=True, value=True)"))
    ui.text("qt_click", ref=ref)
    second = (panel_state(ui)["check"], cmds(ui, "checkBox('qtmcpCheck', query=True, value=True)"))

    assert first == (True, "True")
    assert second == (False, "False")


def test_click_radio_button_selects_it(ui: MayaApp) -> None:
    two = ui.text("qt_find_widget", class_name="QRadioButton", text="two")
    ref = re.search(r"\[ref=([^\]]+)\]", two)
    assert ref

    ui.text("qt_click", ref=ref.group(1))

    assert panel_state(ui)["radio"] == 2
    assert cmds(ui, "radioButtonGrp('qtmcpRadio', query=True, select=True)") == "2"


def test_click_disabled_button_is_refused(ui: MayaApp) -> None:
    ref = widget(ui, "qtmcpButton")
    ui.text("qt_set_property", ref=ref, property_name="enabled", value=False)

    message = error_of(ui, "qt_click", ref=ref)

    assert "Timed out" in message
    assert "enabled" in message or "disabled" in message
    assert panel_state(ui)["clicks"] == 0
    assert cmds(ui, "button('qtmcpButton', query=True, enable=True)") == "False"


def test_click_symbol_check_box_and_icon_check_box(ui: MayaApp) -> None:
    ui.text("qt_click", ref=widget(ui, "qtmcpSymbol"))
    ui.text("qt_click", ref=widget(ui, "qtmcpIconCheck"))

    state = extra_state(ui)
    assert state["symbol"] is True
    assert state["icon_check"] is True
    assert cmds(ui, "symbolCheckBox('qtmcpSymbol', query=True, value=True)") == "True"


def test_click_shelf_button_creates_a_sphere(ui: MayaApp) -> None:
    ui.run_script(SCRIPTS / "shelf_button.py")
    found = ui.text("qt_find_anywhere", describe="qtmcp shelf sphere")
    ref = re.search(r"\[ref=([^\]]+)\]", found)
    assert ref
    assert cmds(ui, "objExists('qtmcpShelfSphere')") == "False"
    try:
        ui.text("qt_click", ref=ref.group(1))

        assert cmds(ui, "objExists('qtmcpShelfSphere')") == "True"
    finally:
        ui.py_exec(
            "import maya.cmds as c; c.deleteUI('qtmcpShelfBtn');"
            "c.objExists('qtmcpShelfSphere') and c.delete('qtmcpShelfSphere')"
        )


def test_click_with_position_hits_the_right_part_of_a_widget(ui: MayaApp) -> None:
    ref = widget(ui, "qtmcpButton")

    ui.text("qt_click", ref=ref, position=[5, 5])

    assert panel_state(ui)["clicks"] == 1


def test_click_unknown_ref_says_so(ui: MayaApp) -> None:
    assert "w999999" in error_of(ui, "qt_click", ref="w999999")


# -------------------------------------------------------------------- type


def test_type_into_text_field_then_return_fires_the_command(ui: MayaApp) -> None:
    ref = widget(ui, "qtmcpText")

    assert ui.text("qt_type", ref=ref, text="hello maya", clear_first=True) == "Typed."
    ui.text("qt_keys", ref=ref, keys="Return")

    assert cmds(ui, "textField('qtmcpText', query=True, text=True)") == "hello maya"
    assert panel_state(ui)["text"] == "hello maya"


def test_type_appends_unless_clear_first(ui: MayaApp) -> None:
    ref = widget(ui, "qtmcpText")
    ui.text("qt_type", ref=ref, text="abc", clear_first=True)

    ui.text("qt_type", ref=ref, text="def")

    assert cmds(ui, "textField('qtmcpText', query=True, text=True)") == "abcdef"


def test_type_into_int_and_float_fields(ui: MayaApp) -> None:
    int_ref = widget(ui, "qtmcpIntField")
    float_ref = widget(ui, "qtmcpFloatField")

    ui.text("qt_type", ref=int_ref, text="37", clear_first=True)
    ui.text("qt_keys", ref=int_ref, keys="Return")
    ui.text("qt_type", ref=float_ref, text="2.5", clear_first=True)
    ui.text("qt_keys", ref=float_ref, keys="Return")

    assert cmds(ui, "intField('qtmcpIntField', query=True, value=True)") == "37"
    assert cmds(ui, "floatField('qtmcpFloatField', query=True, value=True)") == "2.5"
    state = extra_state(ui)
    assert state["int"] == 37
    assert state["float"] == 2.5


def test_type_through_the_clipboard_into_a_scroll_field(ui: MayaApp) -> None:
    ref = widget(ui, "qtmcpNotes")

    ui.text("qt_type", ref=ref, text="one\ntwo\nthree", clear_first=True, use_clipboard=True)

    assert cmds(ui, "scrollField('qtmcpNotes', query=True, text=True)") == "one\ntwo\nthree"


# ---------------------------------------------------------------- set_value


def slider_bounds(ui: MayaApp, slider: str) -> tuple[int, int]:
    details = ui.text("qt_widget_details", ref=slider)
    low = re.search(r"^\s+minimum: (-?\d+)", details, re.MULTILINE)
    high = re.search(r"^\s+maximum: (-?\d+)", details, re.MULTILINE)
    assert low and high, details
    return int(low.group(1)), int(high.group(1))


def test_set_value_moves_the_qt_slider_of_a_float_slider_group(ui: MayaApp) -> None:
    slider = ref_in(ui, widget(ui, "qtmcpSlider"), class_name="QSlider")
    low, high = slider_bounds(ui, slider)

    out = ui.text("qt_set_value", ref=slider, value=high)

    assert f"-> {high}" in out
    assert "OK" in ui.text(
        "qt_expect", ref=slider, kind="property", property_name="value", expected=high
    )
    ui.text("qt_set_value", ref=slider, value=low)
    assert "OK" in ui.text(
        "qt_expect", ref=slider, kind="property", property_name="value", expected=low
    )


def test_typing_into_the_slider_field_moves_the_cube(ui: MayaApp) -> None:
    field = ref_in(ui, widget(ui, "qtmcpSlider"), class_name="QLineEdit")

    ui.text("qt_type", ref=field, text="5", clear_first=True)
    ui.text("qt_keys", ref=field, keys="Return")

    assert float(cmds(ui, "floatSliderGrp('qtmcpSlider', query=True, value=True)")) == 5.0
    assert translate_x(ui) == pytest.approx(5.0)


def test_set_value_step_moves_a_slider_relatively(ui: MayaApp) -> None:
    slider = ref_in(ui, widget(ui, "qtmcpInt"), class_name="QSlider")

    single = re.search(r"^\s+singleStep: (\d+)", ui.text("qt_widget_details", ref=slider), re.M)
    assert single
    out = ui.text("qt_set_value", ref=slider, step=2)

    match = re.search(r"(-?\d+) -> (-?\d+)", out)
    assert match, out
    assert int(match.group(2)) == int(match.group(1)) + 2 * int(single.group(1))


def test_set_value_on_int_slider_group_sets_its_slider_and_field(ui: MayaApp) -> None:
    slider = ref_in(ui, widget(ui, "qtmcpInt"), class_name="QSlider")
    assert slider_bounds(ui, slider) == (0, 20)

    ui.text("qt_set_value", ref=slider, value=12)

    assert "OK" in ui.text(
        "qt_expect", ref=slider, kind="property", property_name="value", expected=12
    )
    field = ref_in(ui, widget(ui, "qtmcpInt"), class_name="QLineEdit")
    ui.text("qt_type", ref=field, text="15", clear_first=True)
    ui.text("qt_keys", ref=field, keys="Return")
    assert cmds(ui, "intSliderGrp('qtmcpInt', query=True, value=True)") == "15"


def test_set_value_on_option_menu_by_text_and_index(ui: MayaApp) -> None:
    combo = widget(ui, "qtmcpMenu", "QComboBox")

    by_text = ui.text("qt_set_value", ref=combo, value="gamma")
    assert cmds(ui, "optionMenu('qtmcpMenu', query=True, value=True)") == "gamma"
    assert panel_state(ui)["menu"] == "gamma"
    by_index = ui.text("qt_set_value", ref=combo, value=1)

    assert "gamma" in by_text
    assert "beta" in by_index
    assert cmds(ui, "optionMenu('qtmcpMenu', query=True, select=True)") == "2"
    assert panel_state(ui)["menu"] == "beta"


def test_set_value_on_option_menu_rejects_an_unknown_item(ui: MayaApp) -> None:
    message = error_of(ui, "qt_set_value", ref=widget(ui, "qtmcpMenu", "QComboBox"), value="nope")

    assert "nope" in message
    assert cmds(ui, "optionMenu('qtmcpMenu', query=True, value=True)") == "alpha"


def test_set_value_on_check_box(ui: MayaApp) -> None:
    ref = widget(ui, "qtmcpCheck")

    out = ui.text("qt_set_value", ref=ref, value=True)

    assert "False -> True" in out
    assert cmds(ui, "checkBox('qtmcpCheck', query=True, value=True)") == "True"
    assert panel_state(ui)["check"] is True


def test_set_value_on_spin_boxes_and_dial(ui: MayaApp) -> None:
    ui.text("qt_set_value", ref=widget(ui, "qtmcpSpin"), value=7)
    ui.text("qt_set_value", ref=widget(ui, "qtmcpDSpin"), value=-2.5)
    ui.text("qt_set_value", ref=widget(ui, "qtmcpDial"), value=30)
    ui.text("qt_set_value", ref=widget(ui, "qtmcpSpin"), step=3)

    state = extra_state(ui)
    assert state["spin"] == 10
    assert state["dspin"] == -2.5
    assert state["dial"] == 30


def test_set_value_clamps_a_spin_box_to_its_range(ui: MayaApp) -> None:
    ui.text("qt_set_value", ref=widget(ui, "qtmcpSpin"), value=500)

    assert extra_state(ui)["spin"] == 100


def test_set_value_without_value_or_step_is_an_error(ui: MayaApp) -> None:
    assert "value or step" in error_of(ui, "qt_set_value", ref=widget(ui, "qtmcpSpin"))


def test_set_value_on_a_push_button_is_refused_clearly(ui: MayaApp) -> None:
    message = error_of(ui, "qt_set_value", ref=widget(ui, "qtmcpButton"), value=1)

    assert "QPushButton" in message or "set_value" in message


# ------------------------------------------------- property / slot / signal


def test_set_property_text_is_seen_by_cmds(ui: MayaApp) -> None:
    ref = widget(ui, "qtmcpText")

    out = ui.text("qt_set_property", ref=ref, property_name="text", value="via property")

    assert "Set text" in out
    assert cmds(ui, "textField('qtmcpText', query=True, text=True)") == "via property"


def test_set_property_enabled_disables_the_cmds_control(ui: MayaApp) -> None:
    ui.text("qt_set_property", ref=widget(ui, "qtmcpCheck"), property_name="enabled", value=False)

    assert cmds(ui, "checkBox('qtmcpCheck', query=True, enable=True)") == "False"


def test_set_property_unknown_name_says_it_made_a_dynamic_property(ui: MayaApp) -> None:
    out = ui.text("qt_set_property", ref=widget(ui, "qtmcpText"), property_name="nope", value=1)

    assert "dynamic property" in out


def test_set_property_wrong_type_is_an_error(ui: MayaApp) -> None:
    message = error_of(
        ui, "qt_set_property", ref=widget(ui, "qtmcpText"), property_name="maxLength", value="x"
    )

    assert "maxLength" in message


def test_invoke_slot_with_arguments_and_return_value(ui: MayaApp) -> None:
    window = widget(ui, "qtmcpQtWindow")
    receiver = object_ref(ui, window, "qtmcpReceiver")

    ui.text("qt_invoke_slot", ref=receiver, method_name="remember", args=[5])
    pair = ui.text("qt_invoke_slot", ref=receiver, method_name="pair", args=["a", 2])
    answer = ui.text("qt_invoke_slot", ref=receiver, method_name="answer")
    spin = ui.text("qt_invoke_slot", ref=widget(ui, "qtmcpSpin"), method_name="setValue", args=[9])

    assert extra_state(ui)["slot"] == [5, ["a", 2]]
    assert "success" in pair
    assert answer.endswith("42")
    assert "success" in spin
    assert extra_state(ui)["spin"] == 9


def test_invoke_slot_on_a_cmds_field_changes_its_text(ui: MayaApp) -> None:
    ui.text("qt_invoke_slot", ref=widget(ui, "qtmcpText"), method_name="setText", args=["viaslot"])

    assert cmds(ui, "textField('qtmcpText', query=True, text=True)") == "viaslot"


def test_invoke_slot_unknown_method_is_an_error(ui: MayaApp) -> None:
    message = error_of(ui, "qt_invoke_slot", ref=widget(ui, "qtmcpText"), method_name="nope")

    assert "nope" in message


def test_emit_signal_runs_the_connected_slots(ui: MayaApp) -> None:
    window = widget(ui, "qtmcpQtWindow")
    receiver = object_ref(ui, window, "qtmcpReceiver")

    out = json.loads(ui.text("qt_emit_signal", ref=receiver, signal="shout", args=["hi"]))
    ui.text("qt_emit_signal", ref=widget(ui, "qtmcpQtButton"), signal="clicked")
    ui.text("qt_emit_signal", ref=widget(ui, "qtmcpText"), signal="textEdited", args=["sig"])

    assert out["emitted"] == "shout"
    state = extra_state(ui)
    assert state["slot"] == ["hi"]
    assert state["qt_clicks"] == 1


def test_emit_signal_return_pressed_fires_the_cmds_enter_command(ui: MayaApp) -> None:
    ref = widget(ui, "qtmcpText")
    ui.text("qt_set_property", ref=ref, property_name="text", value="entered")

    ui.text("qt_emit_signal", ref=ref, signal="returnPressed")

    assert panel_state(ui)["text"] == "entered"


def test_emit_unknown_signal_is_an_error(ui: MayaApp) -> None:
    message = error_of(ui, "qt_emit_signal", ref=widget(ui, "qtmcpText"), signal="nope")

    assert "nope" in message


def test_trigger_action_by_text_and_index(ui: MayaApp) -> None:
    menu = widget(ui, "qtmcpToolMenu", "QMenu")

    by_text = ui.text("qt_trigger_action", ref=menu, action_text="Do Thing")
    assert extra_state(ui)["action"] == 1
    ui.text("qt_trigger_action", ref=menu, action_index=1)

    assert "Do Thing" in by_text
    assert extra_state(ui)["action"] == 101


def test_trigger_action_unknown_text_is_an_error(ui: MayaApp) -> None:
    menu = widget(ui, "qtmcpToolMenu", "QMenu")

    message = error_of(ui, "qt_trigger_action", ref=menu, action_text="Missing")

    assert "Missing" in message
    assert extra_state(ui)["action"] == 0


# -------------------------------------------------------------------- focus


def test_focus_set_reports_the_widget(ui: MayaApp) -> None:
    out = ui.text("qt_focus", action="set", ref=widget(ui, "qtmcpText"))

    assert "QLineEdit" in out
    assert "qtmcpText" in out
    assert "Active window: qtmcp panel" in out


def test_focus_get_and_walk(ui: MayaApp) -> None:
    got = ui.text("qt_focus", action="get")
    walked = ui.text("qt_focus", action="next", steps=3)
    back = ui.text("qt_focus", action="prev", steps=3)

    assert got.startswith("Focus: ")
    assert walked.count("  -> ") == 3
    assert back.count("  -> ") == 3


# -------------------------------------------------------------------- batch


def test_batch_runs_several_steps_in_one_round_trip(ui: MayaApp) -> None:
    button = widget(ui, "qtmcpButton")
    field = widget(ui, "qtmcpText")
    check = widget(ui, "qtmcpCheck")
    steps = [
        {"method": "click", "params": {"ref": button}},
        {"method": "click", "params": {"ref": button}},
        {"method": "click", "params": {"ref": check}},
        {"method": "set_property", "params": {"ref": field, "property_name": "text", "value": "b"}},
        {"method": "get_text", "params": {"ref": field}},
        {"method": "wait", "params": {"ms": 50}},
    ]

    out = ui.text("qt_batch", steps=steps)

    assert "6/6 steps completed" in out
    state = panel_state(ui)
    assert state["clicks"] == 2
    assert state["check"] is True
    assert cmds(ui, "textField('qtmcpText', query=True, text=True)") == "b"


def test_batch_reports_the_failing_step(ui: MayaApp) -> None:
    button = widget(ui, "qtmcpButton")
    steps = [
        {"method": "click", "params": {"ref": button}},
        {"method": "click", "params": {"ref": "w999999"}},
        {"method": "click", "params": {"ref": button}},
    ]

    result = ui.call("qt_batch", steps=steps)

    out = text_of(result)
    assert "[1]" in out
    assert "w999999" in out
    assert panel_state(ui)["clicks"] in (1, 2)


# ---------------------------------------------------------------- clipboard


def test_clipboard_set_and_read_matches_qt(ui: MayaApp) -> None:
    out = json.loads(ui.text("qt_clipboard", text="line one\nline two \u00e9"))
    read = json.loads(ui.text("qt_clipboard"))

    assert out["text"] == "line one\nline two \u00e9"
    assert read == out
    qt_text = ui.py(
        "__import__('PySide6.QtWidgets', fromlist=['x']).QApplication.clipboard().text()"
    )
    assert qt_text == "line one\nline two \u00e9"


def test_clipboard_text_pastes_into_a_cmds_field(ui: MayaApp) -> None:
    ui.text("qt_clipboard", text="pasted text")
    ref = widget(ui, "qtmcpText")
    ui.text("qt_keys", ref=ref, keys="ctrl+a")

    ui.text("qt_keys", ref=ref, method="paste", text="pasted text")

    assert cmds(ui, "textField('qtmcpText', query=True, text=True)").endswith("pasted text")


# ----------------------------------------------------------- wait and expect


def after(ui: MayaApp, milliseconds: int, statements: str) -> None:
    """Run ``statements`` in Maya after a delay (so a wait tool has something to wait for)."""
    ui.py_exec(
        "from PySide6 import QtCore, QtWidgets; import __main__;"
        f"__main__.qtmcp_timer = QtCore.QTimer.singleShot({milliseconds}, lambda: ({statements}))"
    )


def test_wait_for_widget_visible(ui: MayaApp) -> None:
    ui.py_exec(
        "from PySide6 import QtWidgets; import __main__;"
        "w = QtWidgets.QLabel('late'); w.setObjectName('qtmcpLate'); __main__.qtmcp_late = w"
    )
    after(ui, 700, "__main__.qtmcp_late.show()")

    out = ui.text(
        "qt_wait_for", condition="widget_visible", object_name="qtmcpLate", timeout_ms=8000
    )

    assert out.startswith("Condition met")
    ui.py_exec("import __main__; __main__.qtmcp_late.close(); __main__.qtmcp_late = None")


def test_wait_for_times_out_with_a_clear_error(ui: MayaApp) -> None:
    message = error_of(
        ui, "qt_wait_for", condition="widget_visible", object_name="neverShown", timeout_ms=400
    )

    assert "Timed out after 400ms" in message


def test_wait_for_property_equals(ui: MayaApp) -> None:
    spin = widget(ui, "qtmcpSpin")
    after(
        ui, 600, "__main__.qtmcp_qt_window.findChild(QtWidgets.QSpinBox, 'qtmcpSpin').setValue(33)"
    )

    ui.text(
        "qt_wait_for",
        condition="property_equals",
        ref=spin,
        property_name="value",
        value=33,
        timeout_ms=8000,
    )

    assert extra_state(ui)["spin"] == 33


def test_wait_for_window_count_changed_when_a_window_is_hidden(ui: MayaApp) -> None:
    after(ui, 600, "__main__.qtmcp_qt_window.hide()")

    out = ui.text("qt_wait_for", condition="window_count_changed", timeout_ms=8000)

    assert out.startswith("Condition met")


def test_wait_for_window_count_changed_when_a_cmds_window_opens(ui: MayaApp) -> None:
    after(
        ui,
        600,
        "__import__('maya.cmds', fromlist=['x']).window('qtmcpLateWin', title='late win'),"
        "__import__('maya.cmds', fromlist=['x']).showWindow('qtmcpLateWin')",
    )

    out = ui.text("qt_wait_for", condition="window_count_changed", timeout_ms=8000)

    assert out.startswith("Condition met")
    ui.py_exec("import maya.cmds as c; c.deleteUI('qtmcpLateWin')")


def test_expect_text_checked_enabled_visible(ui: MayaApp) -> None:
    button = widget(ui, "qtmcpButton")
    check = widget(ui, "qtmcpCheck")
    ui.text("qt_click", ref=check)

    assert "OK" in ui.text("qt_expect", ref=button, kind="text", expected="Count Click")
    assert "OK" in ui.text("qt_expect", ref=button, kind="text", expected="Click", mode="contains")
    assert "OK" in ui.text("qt_expect", ref=check, kind="checked", expected=True)
    assert "OK" in ui.text("qt_expect", ref=button, kind="enabled")
    assert "OK" in ui.text("qt_expect", ref=button, kind="visible")
    assert "OK" in ui.text("qt_expect", ref=button, kind="enabled", expected=False, negate=True)


def test_expect_mismatch_shows_expected_and_actual(ui: MayaApp) -> None:
    message = error_of(
        ui, "qt_expect", ref=widget(ui, "qtmcpButton"), kind="text", expected="Something Else"
    )

    assert "Something Else" in message
    assert "Count Click" in message


def test_expect_property_and_geometry(ui: MayaApp) -> None:
    button = widget(ui, "qtmcpButton")

    assert "OK" in ui.text(
        "qt_expect", ref=button, kind="property", property_name="toolTip", expected="counts clicks"
    )
    width = int(cmds(ui, "button('qtmcpButton', query=True, width=True)"))
    assert "OK" in ui.text(
        "qt_expect", ref=button, kind="geometry", expected={"width": width}, tolerance=1
    )


def test_expect_waits_for_a_later_change(ui: MayaApp) -> None:
    field = widget(ui, "qtmcpText")
    after(
        ui,
        600,
        "__import__('maya.cmds', fromlist=['x']).textField('qtmcpText', e=True, text='later')",
    )

    out = ui.text("qt_expect", ref=field, kind="text", expected="later", timeout_ms=8000)

    assert "OK" in out
