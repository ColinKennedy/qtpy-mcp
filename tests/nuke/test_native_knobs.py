"""Nuke's own Properties panel: its knobs are real Qt widgets, driven through the tools.

Each test ends in a value read from Nuke itself (the knob), or the reverse: a knob set from
Python is read back out of the widget.
"""

from __future__ import annotations

import re
import time
from collections.abc import Iterator

import pytest

from tests.nuke.conftest import NukeApp


def eventually(check: object, seconds: float = 6.0) -> bool:
    """Poll ``check`` until it is true or the time runs out."""
    assert callable(check)
    deadline = time.monotonic() + seconds

    while time.monotonic() < deadline:
        if check():
            return True

        time.sleep(0.2)

    return False


def select_first_panel_tab(app: NukeApp) -> None:
    """Show the first tab of the open Properties panel (an earlier test may have left another)."""
    out = app.text("qt_find_widget", object_name="qt_tabwidget_tabbar", visible_only=True)

    for ref in re.findall(r"\[ref=(w\d+)\]", out):
        app.text("qt_set_property", ref=ref, property_name="currentIndex", value=0)


@pytest.fixture
def grade(nuke: NukeApp) -> Iterator[str]:
    """A Grade node whose Properties panel is open; removed afterwards."""
    nuke.py_exec(
        "[nuke.delete(n) for n in nuke.allNodes('Grade')]; "
        "g = nuke.nodes.Grade(); g.setName('native_grade'); g.showControlPanel()"
    )
    select_first_panel_tab(nuke)
    assert eventually(lambda: "Found" in nuke.text("qt_find_widget", object_name="reverse"))

    yield "native_grade"
    nuke.py_exec("[nuke.delete(n) for n in nuke.allNodes('Grade')]")


def _knob(app: NukeApp, name: str) -> str:
    """Return a knob value of the test Grade node."""
    return app.py(f"nuke.toNode('native_grade')['{name}'].value()")


def _field_refs(app: NukeApp, text: str) -> list[str]:
    """Refs of the float entry fields (QLineEdit) currently showing exactly ``text``."""
    out = app.text("qt_find_widget", class_name="QLineEdit")
    pattern = r"\[ref=(w\d+)\][^\n]*text=\"" + re.escape(text) + r"\""

    return re.findall(pattern, out)


def test_properties_panel_widgets_are_found(nuke: NukeApp, grade: str) -> None:
    """Properties panel widgets are found."""
    fields = nuke.text("qt_find_widget", object_name="KnobDoubleSpinBox")
    boxes = nuke.text("qt_find_widget", class_name="QCheckBox")

    assert "QLineEdit" in fields
    assert "black clamp" in boxes


def test_clicking_a_checkbox_sets_the_knob(nuke: NukeApp, grade: str) -> None:
    """Clicking a checkbox sets the knob."""
    assert "False" == _knob(nuke, "reverse")

    nuke.text("qt_click", ref=nuke.ref(object_name="reverse"))

    assert eventually(lambda: _knob(nuke, "reverse") == "True")
    nuke.text("qt_expect", ref=nuke.ref(object_name="reverse"), kind="checked", expected=True)


def test_set_value_toggles_a_checkbox_both_ways(nuke: NukeApp, grade: str) -> None:
    """Set value toggles a checkbox both ways."""
    box = nuke.ref(object_name="black_clamp")
    nuke.text("qt_set_value", ref=box, value=False)
    assert eventually(lambda: _knob(nuke, "black_clamp") == "False")

    nuke.text("qt_set_value", ref=box, value=True)

    assert eventually(lambda: _knob(nuke, "black_clamp") == "True")


def test_python_knob_change_shows_in_the_checkbox(nuke: NukeApp, grade: str) -> None:
    """Python knob change shows in the checkbox."""
    nuke.py("nuke.toNode('native_grade')['white_clamp'].setValue(True)")

    nuke.text(
        "qt_expect", ref=nuke.ref(object_name="white_clamp"), kind="checked", expected=True,
        timeout_ms=4000,
    )  # fmt: skip


def test_python_knob_change_shows_in_the_float_field(nuke: NukeApp, grade: str) -> None:
    """Python knob change shows in the float field."""
    nuke.py("nuke.toNode('native_grade')['multiply'].setValue(2.5)")

    assert eventually(lambda: bool(_field_refs(nuke, "2.5")))


def test_typing_in_a_float_field_sets_the_knob(nuke: NukeApp, grade: str) -> None:
    """Typing in a float field sets the knob."""
    nuke.py("nuke.toNode('native_grade')['multiply'].setValue(2.5)")
    assert eventually(lambda: bool(_field_refs(nuke, "2.5")))
    field = _field_refs(nuke, "2.5")[0]

    nuke.text("qt_type", ref=field, text="3.75", clear_first=True)
    nuke.text("qt_keys", ref=field, keys="Return")

    assert eventually(lambda: float(_knob(nuke, "multiply")) == 3.75)


def test_the_node_name_field_renames_the_node(nuke: NukeApp, grade: str) -> None:
    """The node name field renames the node."""
    field = _field_refs(nuke, "native_grade")
    assert field, "the name field of the panel"

    nuke.text("qt_type", ref=field[0], text="renamed_grade", clear_first=True)
    nuke.text("qt_keys", ref=field[0], keys="Return")

    assert eventually(lambda: nuke.py("nuke.allNodes('Grade')[0].name()") == "renamed_grade")
    nuke.py("nuke.allNodes('Grade')[0].setName('native_grade')")


def test_panel_tabs_switch(nuke: NukeApp, grade: str) -> None:
    """Panel tabs switch."""
    out = nuke.text("qt_find_widget", object_name="qt_tabwidget_tabbar", visible_only=True)
    bar = re.search(r"\[ref=(w\d+)\]", out)
    assert bar, out
    ref = bar.group(1)
    assert "currentIndex: 0" in nuke.text("qt_widget_details", ref=ref)

    nuke.text("qt_mouse", ref=ref, action="click", tab=1)

    assert eventually(lambda: "currentIndex: 1" in nuke.text("qt_widget_details", ref=ref))
