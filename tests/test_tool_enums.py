"""The string choices in the tool schemas match what the probe accepts.

The server (which never imports Qt) lists allowed values as ``Literal`` types; the probe
validates against its own tuples. If one side gains a value, these tests fail until the
other follows.
"""

from __future__ import annotations

import inspect
from collections.abc import Sequence
from typing import Literal, get_args, get_origin, get_type_hints

import pytest

from qtpy_mcp.probe._targets import INPUT_MODES
from qtpy_mcp.probe.dragdrop import DRAG_KINDS, DRAG_MODES, DROP_ACTIONS
from qtpy_mcp.probe.environment import PALETTES
from qtpy_mcp.probe.expectations import EXPECT_KINDS, EXPECT_MODES, WAIT_CONDITIONS
from qtpy_mcp.probe.finder import EXPAND_MODES
from qtpy_mcp.probe.interactor import _BUTTON_MAP
from qtpy_mcp.probe.keyboard import FOCUS_ACTIONS, KEY_ACTIONS, TEXT_METHODS
from qtpy_mcp.probe.mouse import MOUSE_ACTIONS
from qtpy_mcp.probe.trace import VALID_PHASES
from qtpy_mcp.probe.window_control import DOCK_ACTIONS, WINDOW_ACTIONS
from qtpy_mcp.server import mcp_server


def _choices(tool: str, parameter: str) -> set[str]:
    """The ``Literal`` values of ``tool``'s ``parameter`` (``| None`` allowed)."""
    function = getattr(mcp_server, tool)
    annotation = get_type_hints(function)[parameter]
    candidates = [annotation, *get_args(annotation)]
    literals = [c for c in candidates if get_origin(c) is Literal]
    assert literals, f"{tool}({parameter}) is not a Literal: {inspect.signature(function)}"
    return {value for literal in literals for value in get_args(literal)}


@pytest.mark.parametrize(
    ("tool", "parameter", "probe_values"),
    [
        ("qt_mouse", "action", MOUSE_ACTIONS),
        ("qt_mouse", "button", tuple(_BUTTON_MAP)),
        ("qt_click", "button", tuple(_BUTTON_MAP)),
        ("qt_drag", "button", tuple(_BUTTON_MAP)),
        ("qt_mouse", "input_mode", INPUT_MODES),
        ("qt_scroll", "input_mode", INPUT_MODES),
        ("qt_drag", "input_mode", INPUT_MODES),
        ("qt_keys", "input_mode", INPUT_MODES),
        ("qt_drag", "kind", DRAG_KINDS),
        ("qt_drag", "mode", DRAG_MODES),
        ("qt_drop", "action", DROP_ACTIONS),
        ("qt_keys", "action", KEY_ACTIONS),
        ("qt_keys", "method", TEXT_METHODS),
        ("qt_focus", "action", FOCUS_ACTIONS),
        ("qt_window", "action", WINDOW_ACTIONS),
        ("qt_dock", "action", DOCK_ACTIONS),
        ("qt_environment", "palette", PALETTES),
        ("qt_screenshot", "expand", EXPAND_MODES),
        ("qt_record_gif", "expand", EXPAND_MODES),
        ("qt_record_start", "expand", EXPAND_MODES),
        ("qt_expect", "kind", EXPECT_KINDS),
        ("qt_expect", "mode", EXPECT_MODES),
        ("qt_wait_until", "condition", WAIT_CONDITIONS),
        ("qt_trace", "phase", VALID_PHASES),
    ],
)
def test_schema_choices_match_the_probe(
    tool: str, parameter: str, probe_values: Sequence[str]
) -> None:
    assert _choices(tool, parameter) == set(probe_values)


@pytest.mark.parametrize("area", ["left", "right", "top", "bottom"])
def test_dock_areas(area: str) -> None:
    assert area in _choices("qt_dock", "area")


def test_drop_position_accepts_what_the_probe_checks() -> None:
    assert _choices("qt_drop", "drop_position") == {"on", "before", "after"}
    assert _choices("qt_drag", "drop_position") == {"on", "before", "after"}
