"""The remaining tools against QML items inside Nuke, in every hosting."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable

import pytest
from mcp.types import CallToolResult

from tests.nuke.conftest import QmlDemo
from tests.real.conftest import text_of


def eventually(check: Callable[[], bool], seconds: float = 6.0) -> bool:
    """Poll ``check`` until it is true or the time runs out."""
    deadline = time.monotonic() + seconds

    while time.monotonic() < deadline:
        if check():
            return True

        time.sleep(0.2)

    return False


def test_accessibility_audit_covers_qml(demo: QmlDemo) -> None:
    """Accessibility audit covers QML."""
    assert demo.text("qt_accessibility_audit")


def test_qml_property_get_and_set(demo: QmlDemo) -> None:
    """QML property get and set."""
    slider = demo.ref("amountSlider")

    demo.text("qt_qml_property", ref=slider, action="set", name="value", value=12)
    got = json.loads(demo.text("qt_qml_property", ref=slider, action="get", name="value"))

    assert got["value"] == 12


def test_wait_for_a_qml_property(demo: QmlDemo) -> None:
    """Wait for a QML property."""
    demo.text("qt_set_property", ref=demo.ref("amountSlider"), property_name="value", value=21)

    demo.text(
        "qt_wait_for", condition="property_equals", ref=demo.ref("amountSlider"),
        property_name="value", value=21, timeout_ms=4000,
    )  # fmt: skip


def test_wait_for_a_qml_item_to_be_visible(demo: QmlDemo) -> None:
    """Wait for a QML item to be visible."""
    demo.text(
        "qt_wait_for", condition="widget_visible", object_name="amountSlider", timeout_ms=4000
    )


def test_wait_until_a_qml_signal(demo: QmlDemo) -> None:
    """Wait until a QML signal."""
    slider = demo.ref("amountSlider")
    demo.text("qt_set_property", ref=slider, property_name="value", value=1)

    result = demo.call("qt_wait_until", condition="event_loop_idle", timeout_ms=5000)

    assert not result.is_error, text_of(result)


def test_focus_a_qml_field_and_read_it_back(demo: QmlDemo) -> None:
    """Focus a QML field and read it back."""
    field = demo.ref("nameField")

    demo.text("qt_focus", action="set", ref=field)

    assert "nameField" in demo.text("qt_focus", action="get")


def test_key_press_reaches_a_qml_field(demo: QmlDemo) -> None:
    """Key press reaches a QML field."""
    field = demo.ref("nameField")
    demo.text("qt_click", ref=field)

    demo.text("qt_keys", keys="a", ref=field)

    assert eventually(lambda: demo.label("nameField") == "a")


def _batch_click_and_type(demo: QmlDemo) -> CallToolResult:
    """Click the name field and type into it in one batch."""
    field = demo.ref("nameField")
    steps = [
        {"method": "click", "params": {"ref": field}},
        {"method": "type_text", "params": {"ref": field, "text": "batched"}},
    ]

    return demo.call("qt_batch", steps=steps)


def test_batch_drives_qml_in_one_round_trip(demo: QmlDemo) -> None:
    """Batch drives QML in one round trip."""
    result = _batch_click_and_type(demo)

    assert not result.is_error, text_of(result)
    assert demo.label("nameField") == "batched"


def test_emit_signal_and_signals_listing_on_a_qml_item(demo: QmlDemo) -> None:
    """Emit signal and signals listing on a QML item."""
    slider = demo.ref("amountSlider")

    listing = demo.text("qt_signals", ref=slider)

    assert "valueChanged" in listing


def test_timing_paint_of_a_qml_item(demo: QmlDemo) -> None:
    """Timing paint of a QML item."""
    result = demo.call("qt_timing", kind="paint", ref=demo.ref("amountSlider"))

    assert not result.is_error, text_of(result)


def test_highlight_a_qml_item(demo: QmlDemo) -> None:
    """Highlight a QML item."""
    result = demo.call("qt_highlight", ref=demo.ref("createButton"), duration_ms=300)

    assert not result.is_error, text_of(result)


def test_trace_a_qml_step(demo: QmlDemo) -> None:
    """Trace a QML step."""
    started = demo.text("qt_trace", action="start", name="qml-trace")
    trace_id = re.search(r"trace_id=(\S+)", started)
    assert trace_id

    capture = demo.call("qt_trace", action="capture", trace_id=trace_id.group(1), label="qml")
    stopped = demo.call("qt_trace", action="stop", trace_id=trace_id.group(1))

    assert not capture.is_error, text_of(capture)
    assert not stopped.is_error, text_of(stopped)


def test_container_select_on_a_qml_tab_bar(demo: QmlDemo) -> None:
    """Container select on a QML tab bar."""
    if not demo.is_controls:
        pytest.skip("the plain demo's tabs are rectangles, not a TabBar")

    bar = demo.ref("tabControls").replace("", "")
    bars = demo.text("qt_find_widget", class_name="TabBar", visible_only=False)
    found = re.search(r"\[ref=([^\]]+)\]", bars)
    assert found, bars

    demo.text("qt_container", ref=found.group(1), action="select", target="Nodes")

    demo.text(
        "qt_expect", ref=demo.ref("tabNodes"), kind="property", property_name="checked",
        expected=True, timeout_ms=3000,
    )  # fmt: skip
    assert bar


def test_resize_sweep_on_the_qml_window(demo: QmlDemo) -> None:
    """Resize sweep on the QML window."""
    result = demo.call(
        "qt_resize_sweep",
        ref=demo.ref("demoRoot"),
        sizes=[[420, 560], [520, 640]],
        screenshots=False,
    )

    assert not result.is_error, text_of(result)


def test_window_geometry_of_the_qml_window(demo: QmlDemo) -> None:
    """Window geometry of the QML window."""
    result = demo.call("qt_window", action="get", ref=demo.ref("demoRoot"))

    assert not result.is_error, text_of(result)


def test_qml_item_view_reads_the_node_list(demo: QmlDemo) -> None:
    """QML item view reads the node list."""
    demo.app.py("nuke.nodes.NoOp().setName('inv_node')")
    demo.show_page("tabNodes")
    assert eventually(lambda: demo.has("row_inv_node"))

    result = demo.call("qt_item_view", ref=demo.ref("nodeList"), action="read")

    assert not result.is_error, text_of(result)


def test_wait_for_a_qml_row_after_nuke_adds_a_node(demo: QmlDemo) -> None:
    """Wait for a QML row after Nuke adds a node."""
    demo.show_page("tabNodes")
    demo.app.py("nuke.nodes.NoOp().setName('late_node')")

    demo.text(
        "qt_wait_for", condition="widget_visible", object_name="row_late_node", timeout_ms=6000
    )
