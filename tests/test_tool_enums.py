"""The string choices in the tool schemas match what the probe accepts.

The server (which never imports Qt) lists allowed values as ``Literal`` types; the probe
validates against its own tuples. If one side gains a value, these tests fail until the
other follows.
"""

from __future__ import annotations

import inspect
from collections.abc import Sequence
from types import FunctionType
from typing import Literal, get_args, get_origin, get_type_hints

import pytest

from qtpy_mcp.probe._targets import _INPUT_MODES
from qtpy_mcp.probe.dragdrop import _DRAG_KINDS, _DRAG_MODES, _DROP_ACTIONS
from qtpy_mcp.probe.environment import _PALETTES
from qtpy_mcp.probe.expectations import _EXPECT_KINDS, _EXPECT_MODES, _WAIT_CONDITIONS
from qtpy_mcp.probe.finder import _EXPAND_MODES
from qtpy_mcp.probe.interactor import BUTTON_MAP
from qtpy_mcp.probe.keyboard import _FOCUS_ACTIONS, _KEY_ACTIONS, _TEXT_METHODS
from qtpy_mcp.probe.mouse import _MOUSE_ACTIONS
from qtpy_mcp.probe.trace import _VALID_PHASES
from qtpy_mcp.probe.window_control import _DOCK_ACTIONS, _WINDOW_ACTIONS
from qtpy_mcp.server import mcp_server


def _literal_choices(function: FunctionType, parameter: str) -> list[object]:
    """The ``Literal`` types in ``parameter``'s annotation."""
    annotation = get_type_hints(function)[parameter]
    candidates = [annotation, *get_args(annotation)]

    return [c for c in candidates if get_origin(c) is Literal]


def _choices(tool: str, parameter: str) -> set[str]:
    """The ``Literal`` values of ``tool``'s ``parameter`` (``| None`` allowed)."""
    function = getattr(mcp_server, tool)
    literals = _literal_choices(function, parameter)
    assert literals, f"{tool}({parameter}) is not a Literal: {inspect.signature(function)}"

    return {value for literal in literals for value in get_args(literal)}


@pytest.mark.parametrize(
    ("tool", "parameter", "probe_values"),
    [
        ("qt_mouse", "action", _MOUSE_ACTIONS),
        ("qt_mouse", "button", tuple(BUTTON_MAP)),
        ("qt_click", "button", tuple(BUTTON_MAP)),
        ("qt_drag", "button", tuple(BUTTON_MAP)),
        ("qt_mouse", "input_mode", _INPUT_MODES),
        ("qt_scroll", "input_mode", _INPUT_MODES),
        ("qt_drag", "input_mode", _INPUT_MODES),
        ("qt_keys", "input_mode", _INPUT_MODES),
        ("qt_drag", "kind", _DRAG_KINDS),
        ("qt_drag", "mode", _DRAG_MODES),
        ("qt_drop", "action", _DROP_ACTIONS),
        ("qt_keys", "action", _KEY_ACTIONS),
        ("qt_keys", "method", _TEXT_METHODS),
        ("qt_focus", "action", _FOCUS_ACTIONS),
        ("qt_window", "action", _WINDOW_ACTIONS),
        ("qt_dock", "action", _DOCK_ACTIONS),
        ("qt_environment", "palette", _PALETTES),
        ("qt_screenshot", "expand", _EXPAND_MODES),
        ("qt_record", "expand", _EXPAND_MODES),
        ("qt_expect", "kind", _EXPECT_KINDS),
        ("qt_expect", "mode", _EXPECT_MODES),
        ("qt_wait_until", "condition", _WAIT_CONDITIONS),
        ("qt_trace", "phase", _VALID_PHASES),
    ],
)
def test_schema_choices_match_the_probe(
    tool: str, parameter: str, probe_values: Sequence[str]
) -> None:
    """Schema choices match the probe."""
    assert _choices(tool, parameter) == set(probe_values)


@pytest.mark.parametrize("area", ["left", "right", "top", "bottom"])
def test_dock_areas(area: str) -> None:
    """Dock areas."""
    assert area in _choices("qt_dock", "area")


def test_drop_position_accepts_what_the_probe_checks() -> None:
    """Drop position accepts what the probe checks."""
    assert {"on", "before", "after"} == _choices("qt_drop", "drop_position")
    assert {"on", "before", "after"} == _choices("qt_drag", "drop_position")
