"""The remaining tools against Nuke's own Qt widgets: each either works or says clearly why not.

Nuke's node graph and viewer are OpenGL, not Qt item views, so the graphics and VTK tools are
expected to refuse them with a clear message; everything else must work.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable

from mcp.types import CallToolResult

from tests.nuke.conftest import NukeApp
from tests.nuke.test_native_knobs import grade  # noqa: F401  fixture
from tests.real.conftest import text_of


def eventually(check: Callable[[], bool], seconds: float = 8.0) -> bool:
    """Poll ``check`` until it is true or the time runs out."""
    deadline = time.monotonic() + seconds

    while time.monotonic() < deadline:
        if check():
            return True

        time.sleep(0.2)

    return False


def _visible_ref(app: NukeApp, **query: str) -> str:
    """Return the ref of the visible widget matching ``query``."""
    out = app.text("qt_find_widget", visible_only=True, **query)
    match = re.search(r"\[ref=([^\]]+)\]", out)
    assert match, out

    return match.group(1)


def test_accessibility_audit_runs_on_nuke(nuke: NukeApp) -> None:
    """Accessibility audit runs on Nuke."""
    assert nuke.text("qt_accessibility_audit")


def test_thread_check_reports_threads(nuke: NukeApp) -> None:
    """Thread check reports threads."""
    assert "thread" in nuke.text("qt_thread_check").lower()


def test_animations_can_be_listed_and_advanced(nuke: NukeApp) -> None:
    """Animations can be listed and advanced."""
    nuke.text("qt_animations", action="list")
    nuke.text("qt_animations", action="advance", ms=50)


def test_messages_returns_the_console(nuke: NukeApp) -> None:
    """Messages returns the console."""
    assert nuke.call("qt_messages", level="info").is_error is False


def test_settings_can_be_read(nuke: NukeApp) -> None:
    """Settings can be read."""
    assert nuke.call("qt_settings", action="read").is_error is False


def test_timing_the_event_loop_and_a_repaint(nuke: NukeApp) -> None:
    """Timing the event loop and a repaint."""
    assert "Event-loop latency" in nuke.text("qt_timing", kind="event_loop")
    bar = nuke.ref(class_name="QMenuBar")

    assert not nuke.call("qt_timing", kind="paint", ref=bar).is_error


def test_trace_start_capture_stop(nuke: NukeApp) -> None:
    """Trace start capture stop."""
    started = nuke.text("qt_trace", action="start", name="nuke-trace")
    trace_id = re.search(r"trace_id=(\S+)", started)
    assert trace_id

    capture = nuke.call("qt_trace", action="capture", trace_id=trace_id.group(1), label="menu")
    stopped = nuke.call("qt_trace", action="stop", trace_id=trace_id.group(1))

    assert not capture.is_error, text_of(capture)
    assert not stopped.is_error, text_of(stopped)


def test_highlight_a_native_widget(nuke: NukeApp) -> None:
    """Highlight a native widget."""
    result = nuke.call("qt_highlight", ref=nuke.ref(class_name="QMenuBar"), duration_ms=300)

    assert not result.is_error, text_of(result)


def test_highlight_without_capture(nuke: NukeApp) -> None:
    """Highlight without capture."""
    result = nuke.call(
        "qt_highlight", ref=nuke.ref(class_name="QMenuBar"), capture=False, duration_ms=300
    )

    assert not result.is_error, text_of(result)


def test_wait_for_a_property_and_a_widget(nuke: NukeApp, grade: str) -> None:  # noqa: F811
    """Wait for a property and a widget."""
    nuke.py("nuke.toNode('native_grade')['white_clamp'].setValue(True)")
    box = nuke.ref(object_name="white_clamp")

    nuke.text(
        "qt_wait_for",
        condition="property_equals",
        ref=box,
        property_name="checked",
        value=True,
        timeout_ms=4000,
    )
    nuke.text("qt_wait_for", condition="widget_visible", object_name="white_clamp", timeout_ms=4000)


def test_wait_until_idle(nuke: NukeApp) -> None:
    """Wait until idle."""
    nuke.text("qt_wait_until", condition="event_loop_idle", timeout_ms=5000)


def test_wait_until_a_window_appears(nuke: NukeApp) -> None:
    """Wait until a window appears."""
    nuke.py_exec(
        "from " + _qt(nuke) + " import QtCore, QtWidgets\n"
        "def _open():\n"
        "    import __main__\n"
        "    w = QtWidgets.QWidget(); w.setWindowTitle('inventory-window'); w.show()\n"
        "    __main__.qtpy_inventory_window = w\n"
        "QtCore.QTimer.singleShot(800, _open)"
    )

    nuke.text(
        "qt_wait_until",
        condition="window_appears",
        window_title="inventory-window",
        timeout_ms=8000,
    )

    nuke.py_exec("import __main__; __main__.qtpy_inventory_window.close()")


def _qt(app: NukeApp) -> str:
    has_6 = app.py("__import__('importlib.util').util.find_spec('PySide6') is not None")

    return "PySide6" if has_6 == "True" else "PySide2"


def test_focus_get_set_and_walk(nuke: NukeApp, grade: str) -> None:  # noqa: F811
    """Focus get set and walk."""
    field = nuke.ref(class_name="QLineEdit", text="native_grade")

    nuke.text("qt_focus", action="set", ref=field)

    assert "QLineEdit" in nuke.text("qt_focus", action="get")
    assert nuke.text("qt_focus", action="next", steps=2)


def test_key_press_to_a_field(nuke: NukeApp, grade: str) -> None:  # noqa: F811
    """Key press to a field."""
    field = nuke.ref(class_name="QLineEdit", text="native_grade")

    result = nuke.call("qt_keys", keys="End", ref=field)

    assert not result.is_error, text_of(result)


def test_signals_listing_and_emit(nuke: NukeApp, grade: str) -> None:  # noqa: F811
    """Signals listing and emit."""
    box = nuke.ref(object_name="reverse")

    listing = nuke.text("qt_signals", ref=box)
    emitted = nuke.call("qt_emit_signal", ref=box, signal="toggled", args=[True])

    assert "toggled" in listing
    assert not emitted.is_error, text_of(emitted)


def test_container_info_and_select_on_the_panel_tabs(nuke: NukeApp, grade: str) -> None:  # noqa: F811
    """Container info and select on the panel tabs."""
    bar = _visible_ref(nuke, object_name="qt_tabwidget_tabbar")

    info = nuke.text("qt_container", ref=bar, action="info")
    nuke.text("qt_container", ref=bar, action="select", target="Node")

    try:
        assert "Grade" in info
        assert eventually(lambda: "currentIndex: 1" in nuke.text("qt_widget_details", ref=bar))
    finally:
        nuke.text("qt_container", ref=bar, action="select", target=0)


def test_dock_lists_what_the_main_window_has(nuke: NukeApp) -> None:
    """Dock lists what the main window has."""
    result = nuke.call("qt_dock", action="list", ref=nuke.ref(object_name="NukeMainWindow"))

    assert not result.is_error, text_of(result)


def test_menu_items_of_a_real_menu(nuke: NukeApp) -> None:
    """Menu items of a real menu."""
    found = nuke.text("qt_find_widget", class_name="QMenu", visible_only=False)
    menu = re.search(r"\[ref=([^\]]+)\]", found)
    assert menu, found

    assert nuke.text("qt_menu_items", ref=menu.group(1))


def test_item_view_refuses_a_non_view_with_a_reason(nuke: NukeApp) -> None:
    """Item view refuses a non view with a reason."""
    result = nuke.call("qt_item_view", ref=nuke.ref(class_name="QMenuBar"), action="count")

    assert result.is_error
    assert text_of(result)


def test_graphics_and_vtk_tools_refuse_widgets_that_are_not_theirs(nuke: NukeApp) -> None:
    """Graphics and VTK tools refuse widgets that are not theirs."""
    bar = nuke.ref(class_name="QMenuBar")

    for tool in ("qt_scene_snapshot", "qt_vtk_scene_info"):
        result = nuke.call(tool, ref=bar)
        assert result.is_error, tool
        assert text_of(result), tool

    assert nuke.call("qt_graphics", ref=bar, action="click", item=0).is_error


def test_vtk_screenshot_grabs_any_widget_without_vtk(nuke: NukeApp) -> None:
    """``qt_vtk_screenshot`` tries ``QWidget.grab()`` first, so it works in Nuke (no pyvista)."""
    result = nuke.call("qt_vtk_screenshot", ref=nuke.ref(class_name="QMenuBar"))

    assert not result.is_error, text_of(result)
    assert re.search(r"Size: \d+x\d+", text_of(result)), text_of(result)


def test_stub_file_dialogs_and_network(nuke: NukeApp) -> None:
    """Stub file dialogs and network."""
    files = nuke.call("qt_stub", action="file_dialogs", open_files=["C:/does/not/exist.nk"])
    network = nuke.call(
        "qt_stub",
        action="network",
        network_rules=[{"url_contains": "x", "status": 200, "body": "ok"}],
    )
    cleared = nuke.call("qt_stub", action="off")

    for result in (files, network, cleared):
        assert not result.is_error, text_of(result)


def test_environment_changes_and_resets(nuke: NukeApp) -> None:
    """Environment changes and resets."""
    changed = nuke.call("qt_environment", font_size=14.0)
    reset = nuke.call("qt_environment", reset=True)

    assert not changed.is_error, text_of(changed)
    assert not reset.is_error, text_of(reset)


def _batch_two_clicks(nuke: NukeApp) -> CallToolResult:
    """Click the invert-mask checkbox twice in one batch."""
    box = nuke.ref(object_name="invert_mask")
    steps = [
        {"method": "click", "params": {"ref": box}},
        {"method": "click", "params": {"ref": box}, "wait_ms": 50},
    ]

    return nuke.call("qt_batch", steps=steps)


def test_batch_runs_steps_in_one_round_trip(nuke: NukeApp, grade: str) -> None:  # noqa: F811
    """Batch runs steps in one round trip."""
    result = _batch_two_clicks(nuke)

    assert not result.is_error, text_of(result)
    assert "False" == nuke.py("nuke.toNode('native_grade')['invert_mask'].value()")


def test_recording_started_and_stopped_with_an_interaction(nuke: NukeApp, grade: str) -> None:  # noqa: F811
    """Recording started and stopped with an interaction."""
    started = nuke.text(
        "qt_record", action="start", fps=4.0, max_seconds=10.0, ref=nuke.ref(class_name="QMenuBar")
    )
    found = re.search(r"recording_id=(\S+)", started)
    assert found, started
    recording = found.group(1)
    nuke.text("qt_menu", path="Edit > Select All", action="trigger")
    time.sleep(1)

    stopped = nuke.call("qt_record", action="stop", recording_id=recording)

    assert not stopped.is_error, text_of(stopped)
    assert "GIF" in text_of(stopped)


def test_eval_is_refused_without_the_capability(nuke: NukeApp) -> None:
    """Eval is refused without the capability."""
    result = nuke.call("qt_eval", code="1 + 1")

    assert result.is_error
    assert "eval" in text_of(result).lower()


def test_instances_are_listed_and_selectable(nuke: NukeApp) -> None:
    """Instances are listed and selectable."""
    assert str(nuke.pid) in nuke.harness.drive("qt_list_instances", {}).content[0].text
    selected = nuke.harness.drive("qt_select_instance", {"instance": nuke.pid})

    assert not selected.is_error, text_of(selected)
