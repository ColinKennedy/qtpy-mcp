"""Audit: every registered MCP tool must declare how it treats QML (Quick) refs.

``AGENTS.md`` on the in-flight QML branches says a tool must either handle ``QQuickItem`` /
``QQuickWindow`` refs or reject them with a documented error. This test enforces that:

* adding a tool without a row in ``DECLARATIONS`` fails ``test_every_tool_is_declared``;
* removing a tool leaves a stale row, which fails the same test;
* a row that says ``NOT_REF_BASED`` must really have no ref-like parameter;
* a row that says ``HANDLES`` or ``REJECTS`` must name a test (in
  ``tests/test_qml_current_behaviour.py``) that proves it, and that test must exist;
* ``UNSUPPORTED`` rows are strict expected failures, so they show up as a visible checklist
  (``pytest -rx``). Fix the tool, add the proving test, change the row: the xfail then
  disappears on its own.

Status on ``main`` is seeded honestly: only rows with a passing proof say ``HANDLES``.
Everything else is ``UNSUPPORTED``, either with a ``test`` that demonstrates the gap or with
a note that it has not been checked on a Quick window yet. See ``docs/QML_STATUS.md``.
"""

from __future__ import annotations

import ast
import enum
from pathlib import Path
from typing import NamedTuple

import pytest
from mcp import Client

from qtpy_mcp.server import mcp_server
from tests.fakes import run


class Status(enum.Enum):
    HANDLES = "handles Quick refs"
    REJECTS = "rejects Quick refs with a documented error"
    NOT_REF_BASED = "not ref-based"
    UNSUPPORTED = "unsupported yet"


class Declaration(NamedTuple):
    status: Status
    note: str
    test: str | None = None  # test function in BEHAVIOUR_FILE: proof (HANDLES/REJECTS) or gap


BEHAVIOUR_FILE = Path(__file__).parent / "test_qml_current_behaviour.py"

H, R, N, U = Status.HANDLES, Status.REJECTS, Status.NOT_REF_BASED, Status.UNSUPPORTED

_UNVERIFIED = "not yet checked on a Quick window"
_SCREENSHOTTER = "built on the QWidget-only screenshotter (read from code, not run)"
_WIDGET_WALK = "walks QWidgets; Quick windows are not top-level widgets (read from code, not run)"

DECLARATIONS: dict[str, Declaration] = {
    # Connection and instance management: no UI object involved.
    "qt_attach": Declaration(N, "attaches to a process"),
    "qt_list_instances": Declaration(N, "lists running apps"),
    "qt_select_instance": Declaration(N, "picks an app"),
    "qt_launch": Declaration(N, "starts an app; qml is a file path, not a UI reference"),
    "qt_close": Declaration(N, "closes an app by instance id"),
    "qt_record_stop": Declaration(N, "takes a recording id"),
    "qt_codegen": Declaration(N, "records agent tool calls as ref-free locators, never refs"),
    "qt_messages": Declaration(N, "Qt log messages"),
    "qt_thread_check": Declaration(N, "thread diagnostics"),
    "qt_settings": Declaration(N, "QSettings"),
    "qt_clipboard": Declaration(N, "clipboard"),
    "qt_host": Declaration(N, "DCC host commands"),
    "qt_stub": Declaration(
        U, "native dialogs opened from QML are not stubbed (plan gap, " + _UNVERIFIED + ")"
    ),
    "qt_batch": Declaration(U, "forwards refs to probe methods: follows the per-method rows"),
    "qt_animations": Declaration(U, "QAbstractAnimation based; QML animations " + _UNVERIFIED),
    "qt_environment": Declaration(U, "DPI/palette on Quick windows " + _UNVERIFIED),
    # No ref parameter, but they scan the widget world and so miss Quick windows.
    "qt_list_windows": Declaration(
        U, "lists top-level widgets only", "test_list_windows_includes_the_quick_window"
    ),
    "qt_find_anywhere": Declaration(U, _WIDGET_WALK),
    "qt_layout_check": Declaration(U, _WIDGET_WALK),
    "qt_active_popup": Declaration(U, _UNVERIFIED),
    "qt_accessibility_audit": Declaration(U, _WIDGET_WALK),
    # Tree and discovery.
    "qt_snapshot": Declaration(
        U, "returns an empty tree for a Quick window", "test_snapshot_lists_the_quick_window"
    ),
    "qt_find_widget": Declaration(
        U,
        "does not search Quick items",
        "test_find_widget_finds_a_quick_item_by_object_name",
    ),
    "qt_generate_locator": Declaration(U, "walks QWidgets; Quick items are not supported yet"),
    "qt_object_tree": Declaration(
        H, "plain QObject walk; Quick items appear", "test_object_tree_walks_from_a_quick_item"
    ),
    "qt_widget_details": Declaration(
        U,
        "works on PySide6 but crashes the process on PyQt6 (heap corruption seen in CI)",
        "test_widget_details_reads_a_quick_item",
    ),
    "qt_qml": Declaration(H, "basic QQuickItem tree", "test_qt_qml_lists_the_item_tree"),
    "qt_qml_property": Declaration(U, _UNVERIFIED),
    "qt_set_property": Declaration(
        H, "generic QObject property write", "test_set_property_writes_a_quick_item_property"
    ),
    # Capture and evidence.
    "qt_screenshot": Declaration(U, "QWidget.grab only", "test_screenshot_captures_a_quick_item"),
    "qt_visual_diff": Declaration(
        U, "needs the screenshotter", "test_visual_diff_baselines_a_quick_item"
    ),
    "qt_record_gif": Declaration(U, _SCREENSHOTTER),
    "qt_record_start": Declaration(U, _SCREENSHOTTER),
    "qt_trace": Declaration(U, _SCREENSHOTTER),
    "qt_highlight": Declaration(U, _SCREENSHOTTER),
    "qt_timing": Declaration(U, _UNVERIFIED),
    # Input and widget actions.
    "qt_click": Declaration(U, "QWidget only", "test_click_reaches_a_quick_item"),
    "qt_get_text": Declaration(U, "QWidget text only", "test_get_text_reads_a_quick_text_item"),
    "qt_type": Declaration(U, _UNVERIFIED),
    "qt_key_press": Declaration(U, _UNVERIFIED),
    "qt_keys": Declaration(U, _UNVERIFIED),
    "qt_mouse": Declaration(U, _UNVERIFIED),
    "qt_scroll": Declaration(U, _UNVERIFIED),
    "qt_drag": Declaration(U, "os-input drag of QML items is a known gap; " + _UNVERIFIED),
    "qt_drop": Declaration(
        H, "external data dropped on a DropArea", "test_drop_reaches_a_quick_drop_area"
    ),
    "qt_focus": Declaration(U, _UNVERIFIED),
    "qt_invoke_slot": Declaration(U, _UNVERIFIED),
    "qt_trigger_action": Declaration(U, _UNVERIFIED),
    "qt_menu_items": Declaration(U, _UNVERIFIED),
    "qt_menu": Declaration(U, _UNVERIFIED),
    "qt_set_value": Declaration(U, _UNVERIFIED),
    "qt_item_view": Declaration(U, _UNVERIFIED),
    "qt_container": Declaration(U, _UNVERIFIED),
    "qt_dialog": Declaration(U, _UNVERIFIED),
    "qt_dock": Declaration(U, _UNVERIFIED),
    "qt_read_hint": Declaration(U, _UNVERIFIED),
    # Waiting, signals, assertions.
    "qt_wait_for": Declaration(U, _UNVERIFIED),
    "qt_wait_until": Declaration(U, _UNVERIFIED),
    "qt_expect": Declaration(U, _UNVERIFIED),
    "qt_signals": Declaration(U, _UNVERIFIED),
    "qt_signal_spy": Declaration(U, _UNVERIFIED),
    "qt_emit_signal": Declaration(U, _UNVERIFIED),
    # Spatial and window control.
    "qt_neighbors": Declaration(U, _UNVERIFIED),
    "qt_describe_layout": Declaration(U, _UNVERIFIED),
    "qt_check_visible": Declaration(U, _UNVERIFIED),
    "qt_window": Declaration(U, _UNVERIFIED),
    "qt_resize_sweep": Declaration(U, _UNVERIFIED),
    "qt_find_min_size": Declaration(U, _UNVERIFIED),
    # Other scene types: not QML, but they take refs and must say what a Quick ref does.
    "qt_graphics": Declaration(U, "QGraphicsView actions; " + _UNVERIFIED),
    "qt_scene_snapshot": Declaration(
        U, "raises 'not a QGraphicsView' for other refs; no documented Quick error yet"
    ),
    "qt_vtk_scene_info": Declaration(U, _UNVERIFIED),
    "qt_vtk_screenshot": Declaration(U, _UNVERIFIED),
}

# Parameter names that carry a reference to a UI object.
_REF_LIKE = ("ref", "source", "target")


def _registered_tools() -> dict[str, frozenset[str]]:
    """Tool name -> parameter names, read from the live MCP server."""

    async def main() -> dict[str, frozenset[str]]:
        async with Client(mcp_server.mcp) as client:
            tools = (await client.list_tools()).tools
            return {t.name: frozenset(t.input_schema.get("properties") or {}) for t in tools}

    return run(main)


def _behaviour_tests() -> set[str]:
    tree = ast.parse(BEHAVIOUR_FILE.read_text(encoding="utf-8"))
    return {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}


def _is_ref_like(param: str) -> bool:
    return any(part in param for part in _REF_LIKE)


TOOLS = _registered_tools()


def test_every_tool_is_declared() -> None:
    undeclared = sorted(set(TOOLS) - set(DECLARATIONS))
    stale = sorted(set(DECLARATIONS) - set(TOOLS))
    assert not undeclared, (
        f"New MCP tool(s) {undeclared} have no QML declaration. Add a row to DECLARATIONS "
        "in tests/test_qml_coverage.py: handles Quick refs, rejects them with a documented "
        "error, is not ref-based, or is unsupported yet (AGENTS.md QML rule)."
    )
    assert not stale, f"DECLARATIONS lists tools that no longer exist: {stale}"


@pytest.mark.parametrize("tool", sorted(t for t, d in DECLARATIONS.items() if d.status is N))
def test_not_ref_based_tools_take_no_ref(tool: str) -> None:
    ref_params = sorted(p for p in TOOLS[tool] if _is_ref_like(p))
    assert not ref_params, f"{tool} is declared not ref-based but takes {ref_params}"


@pytest.mark.parametrize("tool", sorted(t for t, d in DECLARATIONS.items() if d.status in (H, R)))
def test_declared_support_has_a_proving_test(tool: str) -> None:
    proof = DECLARATIONS[tool].test
    assert proof is not None, f"{tool} claims {DECLARATIONS[tool].status.value} without a proof"
    assert proof in _behaviour_tests(), f"{tool}: proof test {proof} not found"


@pytest.mark.parametrize("tool", sorted(t for t, d in DECLARATIONS.items() if d.test is not None))
def test_named_tests_exist(tool: str) -> None:
    assert DECLARATIONS[tool].test in _behaviour_tests()


def _status_param(tool: str) -> object:
    decl = DECLARATIONS[tool]
    marks = []
    if decl.status is U:
        marks.append(pytest.mark.xfail(strict=True, reason=f"{tool}: {decl.note}"))
    return pytest.param(tool, marks=marks, id=tool)


@pytest.mark.parametrize("tool", [_status_param(t) for t in sorted(DECLARATIONS)])
def test_tool_has_a_quick_story(tool: str) -> None:
    """The checklist: expected failure until the tool handles or rejects Quick refs."""
    assert DECLARATIONS[tool].status is not U
