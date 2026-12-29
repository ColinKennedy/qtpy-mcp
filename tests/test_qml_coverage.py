"""Audit: every registered MCP tool must declare how it treats QML (Quick) refs.

``AGENTS.md`` on the in-flight QML branches says a tool must either handle ``QQuickItem`` /
``QQuickWindow`` refs or reject them with a documented error. This test enforces that:

* adding a tool without a row in ``DECLARATIONS`` fails ``test_every_tool_is_declared``;
* removing a tool leaves a stale row, which fails the same test;
* a row that says ``NOT_REF_BASED`` must really have no ref-like parameter;
* a row that says ``HANDLES`` or ``REJECTS`` must name a proving test, either a bare name in
  ``tests/test_qml_current_behaviour.py`` or ``"<file>.py::<name>"`` in another test file, and
  that test must exist;
* ``UNSUPPORTED`` rows are strict expected failures, so a new gap shows up as a visible
  checklist item (``pytest -rx``). Fix the tool, add the proving test, change the row.

Every registered tool is currently ``HANDLES``, ``REJECTS`` or ``NOT_REF_BASED``. See
``docs/QML_STATUS.md`` for the limits that remain inside ``HANDLES``.
"""

from __future__ import annotations

import ast
import enum
from pathlib import Path
from typing import NamedTuple

import pytest
from mcp import Client

from qtpy_mcp.server import capabilities, mcp_server
from tests.fakes import run

BEHAVIOUR_FILE = Path(__file__).parent / "test_qml_current_behaviour.py"

# Parameter names that carry a reference to a UI object.
_REF_LIKE = ("ref", "source", "target")


class Status(enum.Enum):
    """How a tool treats Qt Quick refs."""

    HANDLES = "handles Quick refs"
    REJECTS = "rejects Quick refs with a documented error"
    NOT_REF_BASED = "not ref-based"
    UNSUPPORTED = "unsupported yet"


# Uses, or must run after, a definition above it, so it cannot move up.
H, R, N, U = (  # colint: ignore[STY-004]
    Status.HANDLES,
    Status.REJECTS,
    Status.NOT_REF_BASED,
    Status.UNSUPPORTED,
)


class Declaration(NamedTuple):
    """A tool's Qt Quick support and the test proving it."""

    status: Status
    note: str
    # Proof (HANDLES/REJECTS): a test in BEHAVIOUR_FILE, or "<file>.py::<name>" in tests/.
    test: str | None = None


# Uses, or must run after, a definition above it, so it cannot move up.
DECLARATIONS: dict[str, Declaration] = {  # colint: ignore[STY-004]
    "qt_attach": Declaration(N, "attaches to a process"),
    "qt_list_instances": Declaration(N, "lists running apps"),
    "qt_select_instance": Declaration(N, "picks an app"),
    "qt_launch": Declaration(N, "starts an app; qml is a file path, not a UI reference"),
    "qt_close": Declaration(N, "closes an app by instance id"),
    "qt_codegen": Declaration(N, "records agent tool calls as ref-free locators, never refs"),
    "qt_messages": Declaration(N, "Qt log messages"),
    "qt_thread_check": Declaration(N, "thread diagnostics"),
    "qt_settings": Declaration(N, "QSettings"),
    "qt_clipboard": Declaration(N, "clipboard"),
    "qt_host": Declaration(N, "DCC host commands"),
    "qt_stub": Declaration(
        N, "stubs QFileDialog/network only; QML dialogs are Quick popups, driven by qt_dialog"
    ),
    "qt_batch": Declaration(N, "forwards steps to the per-method rows below"),
    "qt_environment": Declaration(
        N, "app-wide, takes no ref; palette reaches live Quick items, font only new ones"
    ),
    "qt_animations": Declaration(
        H, "QML animations listed and finished", "test_qml_input.py::test_animation_list_and_finish"
    ),
    "qt_list_windows": Declaration(
        H, "Quick windows are listed", "test_qml_core.py::test_find_widget_list_windows_object_tree"
    ),
    "qt_find_anywhere": Declaration(
        H,
        "same semantic search as qt_find_widget",
        "test_qml_core.py::test_find_by_object_name_class_text_and_id",
    ),
    "qt_layout_check": Declaration(
        H,
        "scans Quick windows: clipped_by_window, text_truncated",
        "test_qml_tool_gaps.py::test_layout_check_scans_quick_windows",
    ),
    "qt_active_popup": Declaration(
        H, "reports QML popups", "test_qml_core.py::test_active_popup_reports_qml_popup"
    ),
    "qt_accessibility_audit": Declaration(
        H, "audits QML controls", "test_qml_core.py::test_accessibility_audits_qml"
    ),
    "qt_snapshot": Declaration(
        H,
        "Quick windows appear in the tree",
        "test_qml_core.py::test_snapshot_lists_quick_window_items",
    ),
    "qt_find_widget": Declaration(
        H,
        "matches objectName, id, class, text",
        "test_qml_core.py::test_find_widget_list_windows_object_tree",
    ),
    "qt_generate_locator": Declaration(
        H,
        "object_name, qml_id, text or tree_path for a Quick item",
        "test_qml_parity.py::test_locator_for_a_quick_item_round_trips",
    ),
    "qt_object_tree": Declaration(
        H, "plain QObject walk; Quick items appear", "test_object_tree_walks_from_a_quick_item"
    ),
    "qt_widget_details": Declaration(
        H,
        "Quick item and window details (PySide6; PyQt6 crash: see QML_STATUS.md)",
        "test_qml_core.py::test_widget_details_for_item_and_window",
    ),
    "qt_qml": Declaration(H, "basic QQuickItem tree", "test_qt_qml_lists_the_item_tree"),
    "qt_qml_property": Declaration(
        H, "get/set/list/signals/methods/call", "test_qml_core.py::test_qml_property_tool"
    ),
    "qt_set_property": Declaration(
        H, "generic QObject property write", "test_set_property_writes_a_quick_item_property"
    ),
    "qt_screenshot": Declaration(
        H,
        "items, windows, QQuickWidget",
        "test_capture_qml.py::test_screenshot_quick_item_is_cropped_and_correct",
    ),
    "qt_visual_diff": Declaration(
        H, "baselines a Quick item", "test_capture_qml.py::test_visual_diff_quick_item"
    ),
    "qt_record": Declaration(
        H,
        "frames from a Quick item; the default target is the Quick window",
        "test_capture_qml.py::test_gif_frames_from_quick_item_show_animation",
    ),
    "qt_trace": Declaration(
        H,
        "captures a screenshot and tree of a Quick window",
        "test_qml_tool_gaps.py::test_trace_captures_a_quick_window",
    ),
    "qt_highlight": Declaration(
        H, "boxes a Quick item", "test_capture_qml.py::test_highlight_quick_item_boxes_the_item"
    ),
    "qt_timing": Declaration(
        H,
        "paint time is the next frameSwapped",
        "test_qml_tool_gaps.py::test_paint_time_measures_a_quick_frame",
    ),
    "qt_click": Declaration(
        H, "real pointer events with actionability checks", "test_qml_input.py::test_click_button"
    ),
    "qt_get_text": Declaration(
        H, "reads Text/TextInput content", "test_qml_input.py::test_get_text_on_item_without_text"
    ),
    "qt_type": Declaration(
        H, "types into a focused Quick item", "test_qml_input.py::test_type_text_and_clear"
    ),
    "qt_keys": Declaration(H, "chords and focus", "test_qml_input.py::test_keys_chord_and_focus"),
    "qt_mouse": Declaration(
        H,
        "click, double-click, hover, context menu",
        "test_qml_input.py::test_double_click_and_hover",
    ),
    "qt_scroll": Declaration(H, "Flickable wheel/drag", "test_qml_input.py::test_scroll_flickable"),
    "qt_drop": Declaration(
        H, "external data dropped on a DropArea", "test_drop_reaches_a_quick_drop_area"
    ),
    "qt_drag": Declaration(
        H,
        "drag by pointer events; input_mode='os' for QML items is a known gap",
        "test_qml_input.py::test_drag_slider_handle_and_delta",
    ),
    "qt_focus": Declaration(
        H, "sets and reads active focus", "test_qml_input.py::test_keys_chord_and_focus"
    ),
    "qt_invoke_slot": Declaration(
        H,
        "calls QML functions and invokables",
        "test_qml_tool_gaps.py::test_invoke_slot_calls_a_qml_function",
    ),
    "qt_trigger_action": Declaration(
        H,
        "Action items and controls with an action",
        "test_qml_parity.py::test_trigger_action_on_menu_action_and_control",
    ),
    "qt_menu_items": Declaration(
        H,
        "lists the entries of a QML Menu",
        "test_qml_parity.py::test_menu_items_lists_a_qml_menu",
    ),
    "qt_menu": Declaration(
        H,
        "walks MenuBar/Menu/Action paths",
        "test_qml_parity.py::test_menu_path_walks_a_menu_bar",
    ),
    "qt_set_value": Declaration(
        H,
        "CheckBox, Switch, Slider, SpinBox, ComboBox",
        "test_qml_input.py::test_checkbox_switch_set_value",
    ),
    "qt_item_view": Declaration(
        H, "ListView/TableView delegates", "test_qml_input.py::test_list_view_delegates"
    ),
    "qt_container": Declaration(H, "TabBar and friends", "test_qml_input.py::test_tabbar"),
    "qt_dialog": Declaration(
        H, "Popup/Dialog accept and reject", "test_qml_input.py::test_dialog_popup_accept_and_wait"
    ),
    "qt_dock": Declaration(
        R,
        "QMainWindow docks only; error points at qt_window",
        "test_qml_tool_gaps.py::test_dock_rejects_a_quick_ref",
    ),
    "qt_read_hint": Declaration(
        H,
        "tooltip reads ToolTip.text; kind=status has no QML equivalent",
        "test_qml_parity.py::test_tooltip_is_read_from_a_quick_item",
    ),
    "qt_wait_for": Declaration(
        H,
        "property and visibility conditions",
        "test_qml_input.py::test_wait_for_property_and_visible",
    ),
    "qt_wait_until": Declaration(
        H, "window and signal conditions", "test_qml_input.py::test_wait_until_window_and_signal"
    ),
    "qt_expect": Declaration(
        H, "assertion kinds on Quick items", "test_qml_input.py::test_expect_kinds_and_failure"
    ),
    "qt_signals": Declaration(
        H, "lists QML signals", "test_qml_tool_gaps.py::test_signals_lists_qml_signals"
    ),
    "qt_signal_spy": Declaration(
        H, "spies on QML signals", "test_qml_input.py::test_spy_and_emit_qml_signal"
    ),
    "qt_emit_signal": Declaration(
        H, "emits QML signals", "test_qml_input.py::test_spy_and_emit_qml_signal"
    ),
    "qt_neighbors": Declaration(
        H, "geometry-based", "test_qml_core.py::test_spatial_neighbors_relative_layout"
    ),
    "qt_describe_layout": Declaration(
        H, "geometry-based", "test_qml_core.py::test_spatial_neighbors_relative_layout"
    ),
    "qt_check_visible": Declaration(
        H, "occlusion between items", "test_qml_core.py::test_occlusion_detects_covering_item"
    ),
    "qt_window": Declaration(
        H,
        "get/resize/move/maximize/... on the QWindow",
        "test_qml_tool_gaps.py::test_window_get_and_resize_a_quick_window",
    ),
    "qt_resize_sweep": Declaration(
        H,
        "reports items the window cuts off",
        "test_qml_tool_gaps.py::test_resize_sweep_reports_items_the_window_cuts_off",
    ),
    "qt_find_min_size": Declaration(
        H,
        "binary search over clipped_by_window",
        "test_qml_tool_gaps.py::test_find_min_size_on_a_quick_window",
    ),
    "qt_graphics": Declaration(
        R,
        "QGraphicsView only; error points at qt_click/qt_drag",
        "test_qml_tool_gaps.py::test_widget_only_tools_reject_quick_refs_with_a_pointer",
    ),
    "qt_scene_snapshot": Declaration(
        R,
        "QGraphicsView only; error points at qt_snapshot",
        "test_qml_tool_gaps.py::test_widget_only_tools_reject_quick_refs_with_a_pointer",
    ),
    "qt_vtk_scene_info": Declaration(
        R,
        "VTK widgets only; error points at qt_screenshot",
        "test_qml_tool_gaps.py::test_widget_only_tools_reject_quick_refs_with_a_pointer",
    ),
    "qt_vtk_screenshot": Declaration(
        R,
        "VTK widgets only; error points at qt_screenshot",
        "test_qml_tool_gaps.py::test_widget_only_tools_reject_quick_refs_with_a_pointer",
    ),
}


def _registered_tools() -> dict[str, frozenset[str]]:
    """Tool name -> parameter names, read from the live MCP server with every group but eval on."""
    before = capabilities.current_config()
    capabilities.apply(capabilities.CapabilitiesConfig(groups=capabilities._ALL_BUT_EVAL))

    async def main() -> dict[str, frozenset[str]]:
        """Run the client calls and return what the test checks."""
        async with Client(mcp_server.mcp) as client:
            tools = (await client.list_tools()).tools

            return {t.name: frozenset(t.input_schema.get("properties") or {}) for t in tools}

    try:
        return run(main)
    finally:
        capabilities.apply(before)


# Uses, or must run after, a definition above it, so it cannot move up.
TOOLS = _registered_tools()  # colint: ignore[STY-004]


def _tests_in(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))

    return {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}


def _split_proof(proof: str) -> tuple[str, Path]:
    """The test name and file that ``proof`` points at."""
    file_name, _, name = proof.rpartition("::")
    path = BEHAVIOUR_FILE if not file_name else BEHAVIOUR_FILE.parent / file_name

    return name, path


def _proof_exists(proof: str) -> bool:
    """``name`` (in BEHAVIOUR_FILE) or ``file.py::name`` (in tests/) names a real test."""
    name, path = _split_proof(proof)

    return path.is_file() and name in _tests_in(path)


def _is_ref_like(param: str) -> bool:
    return any(part in param for part in _REF_LIKE)


def test_every_tool_is_declared() -> None:
    """Every tool is declared."""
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
    """Not ref based tools take no ref."""
    ref_params = sorted(p for p in TOOLS[tool] if _is_ref_like(p))
    assert not ref_params, f"{tool} is declared not ref-based but takes {ref_params}"


@pytest.mark.parametrize("tool", sorted(t for t, d in DECLARATIONS.items() if d.status in (H, R)))
def test_declared_support_has_a_proving_test(tool: str) -> None:
    """Declared support has a proving test."""
    proof = DECLARATIONS[tool].test
    assert proof is not None, f"{tool} claims {DECLARATIONS[tool].status.value} without a proof"
    assert _proof_exists(proof), f"{tool}: proof test {proof} not found"


@pytest.mark.parametrize("tool", sorted(t for t, d in DECLARATIONS.items() if d.test is not None))
def test_named_tests_exist(tool: str) -> None:
    """Named tests exist."""
    test = DECLARATIONS[tool].test
    assert test is not None
    assert _proof_exists(test)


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
