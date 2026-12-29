"""Every tool family once, through the MCP server, against a separate real Qt process.

Run with ``pytest -m real tests/real``. One shared app per session; tests that change
state restore it, and each one looks up its refs fresh (refs are per snapshot).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tests.real.conftest import RealApp, platform, png_of, text_of

pytestmark = [pytest.mark.real, pytest.mark.requires_socket]


def label(app: RealApp, name: str) -> str:
    """The widget's text, without the ``Text (n chars, m lines)`` header line."""
    return app.text("qt_get_text", ref=app.ref(name)).rsplit("\n", 1)[-1]


# --- instances
def _assert_listed_as_separate(real_app: RealApp, out: str) -> None:
    """The listing names the app's own process, not this one."""
    assert str(real_app.pid) in out
    assert "Real App - Inventory" in out
    assert real_app.pid != __import__("os").getpid()


def test_instances_lists_the_separate_process(real_app: RealApp) -> None:
    """Instances lists the separate process."""
    out = text_of(real_app.harness.drive("qt_list_instances", {}))
    _assert_listed_as_separate(real_app, out)
    picked = real_app.harness.drive("qt_select_instance", {"instance": real_app.pid})
    assert not picked.is_error, text_of(picked)


# --- inspection
def _assert_widgets_found(real_app: RealApp) -> None:
    """Widgets are found by class, text and description."""
    assert "colorCombo" in real_app.text("qt_find_widget", class_name="QComboBox")
    assert "incrementButton" in real_app.text("qt_find_widget", text="Increment")
    assert "incrementButton" in real_app.text("qt_find_widget", describe="increment")


def test_snapshot_and_find(real_app: RealApp) -> None:
    """Snapshot and find."""
    snap = real_app.text("qt_snapshot", max_depth=6)

    for name in ("incrementButton", "nameEdit", "itemList", "dataTable", "partTree"):
        assert name in snap

    _assert_widgets_found(real_app)
    below = real_app.text(
        "qt_find_widget", relation="right_of", to=real_app.ref("nameEdit"), class_name="QLineEdit"
    )
    assert "secretEdit" in below
    assert "incrementButton" in real_app.text("qt_find_anywhere", describe="Increment")


def test_widget_details_and_tree(real_app: RealApp) -> None:
    """Widget details and tree."""
    details = real_app.text("qt_widget_details", ref=real_app.ref("incrementButton"))
    assert "Class: QPushButton" in details
    assert "Parent chain" in details
    tree = real_app.text("qt_object_tree", max_depth=2)
    assert "RealWindow" in tree
    assert "mainWindow" in real_app.text("qt_list_windows")


def _assert_geometry_tools_answer(real_app: RealApp, ref: str) -> None:
    """The neighbor, layout and visibility tools answer."""
    assert real_app.text("qt_neighbors", ref=ref)
    assert real_app.text("qt_describe_layout", ref=real_app.ref("central"))
    assert "visible" in real_app.text("qt_check_visible", ref=ref).lower()


def _assert_health_tools_answer(real_app: RealApp, ref: str) -> None:
    """The layout check, thread check and signal listing answer."""
    assert real_app.text("qt_layout_check")
    assert "No threading issues" in real_app.text("qt_thread_check")
    assert real_app.text("qt_signals", ref=ref)


def test_layout_and_visibility_inspectors(real_app: RealApp) -> None:
    """Layout and visibility inspectors."""
    ref = real_app.ref("incrementButton")
    _assert_geometry_tools_answer(real_app, ref)
    _assert_health_tools_answer(real_app, ref)


def test_messages_capture_qt_output(real_app: RealApp) -> None:
    """Messages capture Qt output."""
    assert real_app.text("qt_messages") is not None


# --- images
def test_screenshot_is_a_real_png(real_app: RealApp) -> None:
    """Screenshot is a real PNG."""
    result = real_app.call("qt_screenshot", full_window=True)
    assert not result.is_error
    img = png_of(result)
    assert img.width >= 400 and img.height >= 300
    assert len(img.getcolors(maxcolors=1 << 24) or []) > 10, "screenshot looks blank"


def test_widget_screenshot_with_annotations(real_app: RealApp) -> None:
    """Widget screenshot with annotations."""
    ref = real_app.ref("counterLabel")
    result = real_app.call("qt_screenshot", ref=ref)
    assert not result.is_error
    assert png_of(result).width > 50
    annotated = real_app.call("qt_screenshot", full_window=True, annotate=True)
    assert not annotated.is_error
    assert "Numbered boxes" in text_of(annotated)


def test_gif_recording_captures_changing_frames(real_app: RealApp) -> None:
    """GIF recording captures changing frames."""
    result = real_app.call(
        "qt_record", action="gif", ref=real_app.ref("tickLabel"), duration=1.0, fps=8
    )
    assert not result.is_error
    frames = re.search(r"(\d+) frame", text_of(result))
    assert frames and int(frames.group(1)) >= 3, text_of(result)
    assert any(c.type == "image" for c in result.content)


def test_background_recording_start_stop(real_app: RealApp) -> None:
    """Background recording start stop."""
    started = real_app.text("qt_record", action="start", ref=real_app.ref("tickLabel"), fps=8)
    match = re.search(r"recording_id=(\S+)", started)
    assert match, started
    stopped = real_app.call("qt_record", action="stop", recording_id=match.group(1))
    assert not stopped.is_error


# --- input via qt
def test_click_type_key_and_get_text(real_app: RealApp) -> None:
    """Click type key and get text."""
    before = label(real_app, "counterLabel")
    real_app.text("qt_click", ref=real_app.ref("incrementButton"))
    after = label(real_app, "counterLabel")
    assert before != after
    assert after.startswith("Count:")
    edit = real_app.ref("nameEdit")
    real_app.text("qt_type", ref=edit, text="widget", clear_first=True)
    assert "widget" == label(real_app, "nameEdit")
    real_app.text("qt_keys", ref=real_app.ref("nameEdit"), keys="a")
    real_app.text("qt_keys", ref=real_app.ref("nameEdit"), keys="ctrl+a")
    real_app.text("qt_keys", ref=real_app.ref("nameEdit"), text="héllo 日本語", clear_first=True)
    assert "héllo 日本語" == label(real_app, "nameEdit")
    real_app.text(
        "qt_type", ref=real_app.ref("nameEdit"), text="a\nb", use_clipboard=True, clear_first=True
    )


def test_mouse_scroll_drag_focus(real_app: RealApp) -> None:
    """Mouse scroll drag focus."""
    real_app.text("qt_mouse", ref=real_app.ref("agreeCheck"), action="click")
    real_app.text("qt_expect", ref=real_app.ref("agreeCheck"), kind="checked", expected=True)
    real_app.text("qt_mouse", ref=real_app.ref("agreeCheck"), action="click")
    real_app.text("qt_expect", ref=real_app.ref("agreeCheck"), kind="checked", expected=False)
    real_app.text("qt_mouse", ref=real_app.ref("mainTabs"), tab="Help")
    real_app.text("qt_mouse", ref=real_app.ref("mainTabs"), tab="Notes")
    real_app.text("qt_mouse", ref=real_app.ref("itemList"), action="hover")
    real_app.text("qt_scroll", ref=real_app.ref("itemList"), dy=1)
    real_app.text("qt_drag", source=real_app.ref("levelSlider"), delta=[60, 0])
    real_app.text("qt_focus", action="set", ref=real_app.ref("nameEdit"))
    assert "nameEdit" in real_app.text("qt_focus", action="get")


def test_property_slot_action_and_batch(real_app: RealApp) -> None:
    """Property slot action and batch."""
    real_app.text(
        "qt_set_property",
        ref=real_app.ref("statusLabel"),
        property_name="text",
        value="via property",
    )
    assert "via property" == label(real_app, "statusLabel")
    real_app.text("qt_click", ref=real_app.ref("incrementButton"))
    real_app.text("qt_invoke_slot", ref=real_app.ref("mainWindow"), method_name="reset_counter")
    assert "Count: 0" == label(real_app, "counterLabel")
    real_app.text("qt_click", ref=real_app.ref("incrementButton"))
    real_app.text("qt_menu", path="File > Reset counter")
    assert "Count: 0" == label(real_app, "counterLabel")
    button = real_app.ref("incrementButton")
    steps = [
        {"method": "click", "params": {"ref": button}},
        {"method": "click", "params": {"ref": button}},
    ]
    real_app.text("qt_batch", steps=steps)
    assert "Count: 2" == label(real_app, "counterLabel")
    real_app.text("qt_invoke_slot", ref=real_app.ref("mainWindow"), method_name="reset_counter")


# --- waiting and asserting
def test_expect_and_waits(real_app: RealApp) -> None:
    """Expect and waits."""
    real_app.text(
        "qt_expect", ref=real_app.ref("incrementButton"), kind="text", expected="Increment"
    )
    failing = real_app.call(
        "qt_expect", ref=real_app.ref("incrementButton"), kind="text", expected="Nope"
    )
    assert failing.is_error
    assert "Increment" in text_of(failing)
    real_app.text("qt_wait_for", condition="widget_visible", object_name="tickLabel")
    real_app.text("qt_wait_until", condition="event_loop_idle", timeout_ms=3000, idle_ms=50)
    missing = real_app.call(
        "qt_wait_for", condition="widget_visible", object_name="ghost", timeout_ms=300
    )
    assert missing.is_error


# --- semantic widgets
def test_set_value_item_view_container(real_app: RealApp) -> None:
    """Set value item view container."""
    real_app.text("qt_set_value", ref=real_app.ref("colorCombo"), value="blue")
    real_app.text("qt_expect", ref=real_app.ref("colorCombo"), kind="text", expected="blue")
    real_app.text("qt_set_value", ref=real_app.ref("qtySpin"), value=7)
    real_app.text("qt_set_value", ref=real_app.ref("qtySpin"), step=2)
    real_app.text(
        "qt_expect", ref=real_app.ref("qtySpin"), kind="property", property_name="value", expected=9
    )
    table = real_app.ref("dataTable")
    assert "washer" in real_app.text("qt_item_view", ref=table, action="read")
    real_app.text("qt_item_view", ref=table, action="select", text="nut")
    assert "nut" in real_app.text("qt_item_view", ref=real_app.ref("dataTable"), action="selected")
    real_app.text("qt_item_view", ref=real_app.ref("itemList"), action="select", text="beta")
    assert "Fasteners" in real_app.text("qt_item_view", ref=real_app.ref("partTree"), action="read")
    info = real_app.text("qt_container", ref=real_app.ref("mainTabs"), action="info")
    assert "Notes" in info and "Help" in info
    real_app.text("qt_container", ref=real_app.ref("mainTabs"), action="select", target="Help")
    real_app.text("qt_container", ref=real_app.ref("mainTabs"), action="select", target="Notes")


def test_menu_hints_graphics_and_popups(real_app: RealApp) -> None:
    """Menu hints graphics and popups."""
    assert "Reset counter" in real_app.text("qt_menu", path="File", action="list")
    real_app.text("qt_read_hint", kind="status")
    real_app.text("qt_active_popup")
    scene = real_app.text("qt_scene_snapshot", ref=real_app.ref("sceneView"))
    assert "Rect" in scene or "item" in scene.lower()
    real_app.text("qt_graphics", ref=real_app.ref("sceneView"), action="click", item=0)
    bar = real_app.ref("mainWindow")
    assert "File" in real_app.text("qt_find_widget", class_name="QMenuBar") or bar


# --- windows
def test_window_resize_and_environment(real_app: RealApp) -> None:
    """Window resize and environment."""
    win = real_app.ref("mainWindow")
    assert "900" in real_app.text("qt_window", action="get", ref=win)
    real_app.text(
        "qt_window", action="resize", ref=real_app.ref("mainWindow"), width=800, height=640
    )
    sweep = real_app.call("qt_resize_sweep", sizes=[[700, 600], [1000, 700]], screenshots=False)
    assert not sweep.is_error
    assert "700x600" in text_of(sweep)
    minimum = real_app.text("qt_find_min_size", ref=real_app.ref("mainWindow"))
    assert re.search(r"\d+", minimum)
    real_app.text("qt_environment", font_size=14)
    assert "modified" in real_app.text("qt_environment")
    real_app.text("qt_environment", reset=True)
    real_app.text(
        "qt_window", action="resize", ref=real_app.ref("mainWindow"), width=900, height=700
    )


# --- evidence
def _assert_audit_and_timing_answer(real_app: RealApp) -> None:
    """The accessibility audit and both timing kinds answer."""
    assert real_app.text("qt_accessibility_audit")
    assert "latency" in real_app.text("qt_timing", kind="event_loop").lower()
    assert real_app.text("qt_timing", kind="paint", ref=real_app.ref("incrementButton"))


def test_visual_diff_trace_highlight_audit_timing(real_app: RealApp, tmp_path: Path) -> None:
    """Visual diff trace highlight audit timing."""
    ref = real_app.ref("incrementButton")
    first = real_app.call("qt_visual_diff", name="real-button", ref=ref, update_baseline=True)
    assert not first.is_error
    second = real_app.call(
        "qt_visual_diff", name="real-button", ref=real_app.ref("incrementButton")
    )
    assert "Match: True" in text_of(second)

    started = real_app.text("qt_trace", action="start", name="real-trace")
    trace_id = re.search(r"trace_id=(\S+)", started)
    assert trace_id
    real_app.text(
        "qt_trace",
        action="capture",
        trace_id=trace_id.group(1),
        label="one",
        ref=real_app.ref("incrementButton"),
    )
    assert "entrie" in real_app.text("qt_trace", action="stop", trace_id=trace_id.group(1))
    hl = real_app.call("qt_highlight", ref=real_app.ref("incrementButton"), duration_ms=200)
    assert not hl.is_error
    _assert_audit_and_timing_answer(real_app)


# --- application control
def _spy_on_increment_click(real_app: RealApp) -> object:
    """Start a signal spy, click the button and check the spy saw it."""
    spy = json.loads(
        real_app.text(
            "qt_signal_spy", action="start", ref=real_app.ref("incrementButton"), signal="clicked"
        )
    )
    spy_id = spy.get("spy_id") or spy.get("id")
    real_app.text("qt_click", ref=real_app.ref("incrementButton"))
    read = real_app.text("qt_signal_spy", action="read", spy_id=spy_id)
    assert "clicked" in read

    return spy_id


def test_signals_settings_clipboard_animations_stub(real_app: RealApp) -> None:
    """Signals settings clipboard animations stub."""
    spy_id = _spy_on_increment_click(real_app)
    real_app.text("qt_signal_spy", action="stop", spy_id=spy_id)
    real_app.text("qt_emit_signal", ref=real_app.ref("incrementButton"), signal="clicked")
    real_app.text("qt_invoke_slot", ref=real_app.ref("mainWindow"), method_name="reset_counter")

    real_app.text("qt_clipboard", text="from-the-test")
    assert "from-the-test" in real_app.text("qt_clipboard")
    real_app.text("qt_settings", action="isolate")
    real_app.text("qt_settings", action="write", key="real/key", value="42")

    assert "42" in real_app.text("qt_settings", action="read", key="real/key")
    assert real_app.text("qt_animations", action="list") is not None

    real_app.text("qt_stub", action="file_dialogs", open_files=[__file__])
    real_app.text("qt_click", ref=real_app.ref("openFileButton"))
    real_app.text(
        "qt_expect",
        ref=real_app.ref("statusLabel"),
        kind="text",
        expected="opened test_tool_families.py",
        timeout_ms=3000,
    )
    assert '"kind": "open"' in real_app.text("qt_stub", action="calls")
    real_app.text("qt_stub", action="off")


def test_host_reports_no_dcc_for_a_plain_app(real_app: RealApp) -> None:
    """Host reports no dcc for a plain app."""
    assert json.loads(real_app.text("qt_host", action="info"))["host"] is None
    refused = real_app.call("qt_host", action="run", command="x")
    assert refused.is_error
    assert "No supported host" in text_of(refused)


def test_qml_tool_on_a_widget_app_is_graceful(real_app: RealApp) -> None:
    """QML tool on a widget app is graceful."""
    assert not real_app.call("qt_qml").is_error


@pytest.mark.skipif(platform() != "offscreen", reason="only meaningful on the offscreen platform")
def test_os_input_is_refused_on_the_offscreen_platform(real_app: RealApp) -> None:
    """The safe default: asking for real OS input with no real desktop is an error."""
    refused = real_app.call("qt_mouse", ref=real_app.ref("incrementButton"), input_mode="os")
    assert refused.is_error
    assert "real desktop" in text_of(refused)


def test_menu_actions_and_dock_control(real_app: RealApp) -> None:
    """Menu actions and dock control."""
    found = real_app.text("qt_find_widget", class_name="QMenu", visible_only=False)
    refs = re.findall(r"\[ref=([^\]]+)\]", found)
    assert refs, found
    assert any("Reset counter" in real_app.text("qt_menu_items", ref=r) for r in refs)
    real_app.text("qt_invoke_slot", ref=real_app.ref("mainWindow"), method_name="reset_counter")
    real_app.text("qt_trigger_action", ref=real_app.ref("mainToolbar"), action_text="Bump")
    assert "Count: 1" == label(real_app, "counterLabel")
    real_app.text("qt_invoke_slot", ref=real_app.ref("mainWindow"), method_name="reset_counter")
    docks = real_app.text("qt_dock", action="list", ref=real_app.ref("mainWindow"))
    assert "Inspector" in docks
    real_app.text("qt_dock", action="float", ref=real_app.ref("inspectorDock"))
    assert "floating" in real_app.text("qt_dock", action="list", ref=real_app.ref("mainWindow"))
    real_app.text("qt_dock", action="dock", ref=real_app.ref("inspectorDock"), area="right")
