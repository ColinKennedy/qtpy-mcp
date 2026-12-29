"""Whole-scene tools on big scenes: no quadratic work, and a budget instead of a stall.

A 70k-item scene took 4 to 17 s per call and froze the host's UI; a 1000-deep chain made
``neighbors`` quadratic. The scaling checks count calls or compare the time of N and 4N items
(never an absolute number of seconds), so a slow CI machine does not flake them. The budget
checks set the time budget to "already spent" and expect a partial reply marked ``truncated``.
"""

from __future__ import annotations

import sys
import time
import traceback
from collections.abc import Callable, Iterator

import pytest

from qtpy_mcp.probe import _limits, spatial
from qtpy_mcp.probe import layout_inspector as layout_module
from qtpy_mcp.probe._qt import QtWidgets
from qtpy_mcp.probe._quick_protocols import _QuickViewLike
from qtpy_mcp.probe.finder import SemanticFinder
from qtpy_mcp.probe.introspector import Introspector
from qtpy_mcp.probe.layout_inspector import LayoutInspector
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.spatial import SpatialInspector
from qtpy_mcp.reply_types import (
    AnnotatedScreenshotReply,
    FindRelativeReply,
    IssuesReply,
    NeighborsReply,
    SnapshotReply,
)
from qtpy_mcp.server.mcp_server import _SCAN_CUT_NOTE, _format_widgets
from tests.qml_core_support import has_quick, load_view, pump

pytestmark = [
    pytest.mark.qt,
    pytest.mark.skipif(not has_quick(), reason="binding has no QtQuick/QtQml/QtQuickWidgets"),
]

CHAIN = 300
DEEP = 250  # deep enough to need more frames than the headroom, below the 300 level cut
CELLS = 400


@pytest.fixture
def view(qapp: QtWidgets.QApplication) -> Iterator[_QuickViewLike]:
    """A shown ``QQuickView``, closed after the test."""
    v: _QuickViewLike = load_view("big_scene.qml")

    yield v
    v.close()
    v.deleteLater()
    pump(20)


def _build(view: _QuickViewLike, **properties: object) -> None:
    root = view.rootObject()
    assert root is not None

    for name, value in properties.items():
        root.setProperty(name, value)

    pump(150)


def _spatial(registry: RefRegistry) -> SpatialInspector:
    return SpatialInspector(registry, SemanticFinder(registry))


def _ref_of(registry: RefRegistry, object_name: str) -> str:
    found = Introspector(registry).find_widget(object_name=object_name, max_results=1)
    assert 1 == found["count"]

    return found["widgets"][0]["ref"]


def _expect_only_references(found: FindRelativeReply, near: NeighborsReply, ref: str) -> None:
    """Expect only references."""
    assert found["reference"]["ref"] == ref
    # Ancestors and descendants of the reference are never "near" it: the chain has no others.
    assert [] == found["widgets"]
    assert near["reference"]["ref"] == ref


# ------------------------------------------------------------------ scaling
def test_relations_on_a_deep_chain_ask_for_ancestors_once(
    view: _QuickViewLike, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``_ancestors`` walks to the root: calling it per candidate made a deep chain quadratic."""
    _build(view, chainDepth=CHAIN)
    registry = RefRegistry()
    inspector = _spatial(registry)
    ref = _ref_of(registry, "chain3")
    calls: list[int] = []
    original = spatial._ancestors

    def counting(widget: object) -> set[int]:
        """Count the call, then run the real function."""
        calls.append(1)

        return original(widget)

    monkeypatch.setattr(spatial, "_ancestors", counting)

    found = inspector.find_relative("nearest", ref)
    near = inspector.neighbors(ref)

    assert len(calls) <= 2, f"{len(calls)} _ancestors calls for {CHAIN} items"
    _expect_only_references(found, near, ref)
    assert "truncated" not in found
    assert "truncated" not in near


def _expect_right_neighbor(reply: NeighborsReply) -> None:
    """Expect right neighbor."""
    assert reply["right_of"] is not None
    assert "cell6" == reply["right_of"]["objectName"]
    assert reply["left_of"] is not None


def test_neighbors_scans_the_scene_once_for_all_four_directions(
    view: _QuickViewLike, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Neighbors scans the scene once for all four directions."""
    _build(view, flatCount=CELLS)
    registry = RefRegistry()
    inspector = _spatial(registry)
    ref = _ref_of(registry, "cell5")
    scans: list[int] = []
    original = SpatialInspector._scan_relative

    def counting(self: SpatialInspector, *args: object, **kwargs: object) -> object:
        """Count the call, then run the real function."""
        scans.append(1)

        return original(self, *args, **kwargs)

    monkeypatch.setattr(SpatialInspector, "_scan_relative", counting)

    reply = inspector.neighbors(ref)

    assert 1 == len(scans)
    _expect_right_neighbor(reply)
    assert "cell4" == reply["left_of"]["objectName"]


def _column(count: int) -> list[tuple[object, tuple[int, int, int, int]]]:
    """``count`` items stacked in one column: each is a row of its own."""
    return [(object(), (0, i * 10, 8, 8)) for i in range(count)]


def _best_of(runs: int, fn: Callable[[], object]) -> float:
    best = float("inf")

    for _ in range(runs):
        start = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - start)

    return best


def test_row_grouping_of_a_tall_column_scales_linearly() -> None:
    """Reading order compared each item with every row so far: rows x items for a long list."""
    small, large = _column(1500), _column(6000)

    t_small = _best_of(3, lambda: spatial._group_rows(small))
    t_large = _best_of(3, lambda: spatial._group_rows(large))

    # 4x the items: about 4x the time when linear, 16x when quadratic.
    assert t_large / max(t_small, 0.002) < 10, f"{t_small:.4f}s -> {t_large:.4f}s for 4x items"


def test_row_grouping_keeps_items_that_share_a_row_together() -> None:
    """Row grouping keeps items that share a row together."""
    items = [
        (object(), (0, 0, 10, 10)),
        (object(), (20, 2, 10, 10)),
        (object(), (0, 40, 10, 10)),
        (object(), (30, 42, 10, 10)),
    ]

    rows = spatial._group_rows(items)

    assert [[0, 20], [0, 30]] == [[r[0] for _w, r in row] for row in rows]


# ------------------------------------------------------------------- budgets
@pytest.fixture
def spent_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every whole-scene walk starts with its time already used up."""
    monkeypatch.setattr(_limits, "_SCAN_BUDGET_SECONDS", -1.0)


def _expect_truncated_snapshot(complete: SnapshotReply, partial: SnapshotReply) -> None:
    """Expect truncated snapshot."""
    assert partial["truncated"] is True
    assert partial["widget_count"] < complete["widget_count"]
    assert "time budget" in partial["tree"].splitlines()[-1]


def test_snapshot_stops_at_its_budget_and_says_so(view: _QuickViewLike) -> None:
    """Snapshot stops at its budget and says so."""
    _build(view, flatCount=CELLS)
    registry = RefRegistry()
    introspector = Introspector(registry)
    complete = introspector.snapshot(max_depth=10)
    assert "truncated" not in complete
    assert complete["widget_count"] > CELLS

    original = _limits._SCAN_BUDGET_SECONDS
    _limits._SCAN_BUDGET_SECONDS = -1.0

    try:
        partial = introspector.snapshot(max_depth=10)
    finally:
        _limits._SCAN_BUDGET_SECONDS = original

    _expect_truncated_snapshot(complete, partial)


def test_find_widget_stops_at_its_budget_and_says_so(view: _QuickViewLike) -> None:
    """Find widget stops at its budget and says so."""
    _build(view, flatCount=CELLS)
    introspector = Introspector(RefRegistry())
    assert "truncated" not in introspector.find_widget(object_name="nothing_has_this_name")

    original = _limits._SCAN_BUDGET_SECONDS
    _limits._SCAN_BUDGET_SECONDS = -1.0

    try:
        partial = introspector.find_widget(object_name="cell399")
    finally:
        _limits._SCAN_BUDGET_SECONDS = original

    assert partial["truncated"] is True
    assert 0 == partial["count"]


def _expect_truncated_relations(
    complete: FindRelativeReply, near: NeighborsReply, partial: FindRelativeReply
) -> None:
    """Expect truncated relations."""
    assert partial["truncated"] is True
    assert partial["count"] < complete["count"]
    assert near["truncated"] is True


def test_relations_stop_at_their_budget_and_say_so(view: _QuickViewLike) -> None:
    """Relations stop at their budget and say so."""
    _build(view, flatCount=CELLS)
    registry = RefRegistry()
    inspector = _spatial(registry)
    ref = _ref_of(registry, "cell5")
    complete = inspector.find_relative("nearest", ref, max_results=500)

    original = _limits._SCAN_BUDGET_SECONDS
    _limits._SCAN_BUDGET_SECONDS = -1.0

    try:
        partial = inspector.find_relative("nearest", ref, max_results=500)
        near = inspector.neighbors(ref)
    finally:
        _limits._SCAN_BUDGET_SECONDS = original

    _expect_truncated_relations(complete, near, partial)


def _expect_truncated_legend(
    complete: AnnotatedScreenshotReply, partial: AnnotatedScreenshotReply
) -> None:
    """Expect truncated legend."""
    assert partial["truncated"] is True
    assert len(partial["legend"]) < len(complete["legend"])
    assert partial["image"]


def test_annotated_screenshot_stops_at_its_budget_and_says_so(view: _QuickViewLike) -> None:
    """Annotated screenshot stops at its budget and says so."""
    _build(view, flatCount=CELLS)
    inspector = _spatial(RefRegistry())
    complete = inspector.screenshot_annotated()
    assert "truncated" not in complete

    original = _limits._SCAN_BUDGET_SECONDS
    _limits._SCAN_BUDGET_SECONDS = -1.0

    try:
        partial = inspector.screenshot_annotated()
    finally:
        _limits._SCAN_BUDGET_SECONDS = original

    _expect_truncated_legend(complete, partial)


def _expect_capped_issues(registry: RefRegistry, reply: IssuesReply) -> None:
    """Expect capped issues."""
    assert reply["truncated"] is True
    assert 25 == len(reply["issues"])
    assert len(registry) <= 40  # the refs of the issues, not one per item scanned


def test_layout_check_caps_its_issues_and_registers_a_ref_only_for_each(
    view: _QuickViewLike, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Most cells stick out of the window: a huge scene made a multi-MB reply and a ref each."""
    _build(view, spill=595, flatCount=CELLS)
    registry = RefRegistry()
    monkeypatch.setattr(layout_module, "MAX_ISSUES", 25)

    reply = LayoutInspector(registry).layout_check()

    _expect_capped_issues(registry, reply)
    assert reply["scanned"] < CELLS


def test_layout_check_reports_every_issue_below_the_cap(view: _QuickViewLike) -> None:
    """Layout check reports every issue below the cap."""
    _build(view, spill=595, flatCount=30)

    reply = LayoutInspector(RefRegistry()).layout_check()

    assert "truncated" not in reply
    assert len(reply["issues"]) >= 30


def test_layout_check_stops_at_its_time_budget(view: _QuickViewLike, spent_budget: None) -> None:
    """Layout check stops at its time budget."""
    _build(view, spill=595, flatCount=CELLS)

    reply = LayoutInspector(RefRegistry()).layout_check()

    assert reply["truncated"] is True
    assert len(reply["issues"]) < CELLS


def test_the_tool_text_tells_the_reader_the_scan_was_cut() -> None:
    """The tool text tells the reader the scan was cut."""
    cut = _format_widgets({"widgets": [], "count": 0, "truncated": True})
    whole = _format_widgets({"widgets": [], "count": 0})

    assert _SCAN_CUT_NOTE in cut
    assert _SCAN_CUT_NOTE not in whole


# --------------------------------------------------------- stack and recursion
def _with_stack_headroom(frames: int, fn: Callable[[], object]) -> object:
    """Run ``fn`` with only about ``frames`` Python frames left before the recursion limit."""
    used = len(traceback.extract_stack())
    spare = sys.getrecursionlimit() - used - frames

    def descend(n: int) -> object:
        """Recurse ``n`` frames deep, then run the call."""
        return descend(n - 1) if n > 0 else fn()

    return descend(spare)


def _expect_complete_deep_snapshot(snapshot: object, tree: object) -> None:
    """Expect complete deep snapshot."""
    assert isinstance(snapshot, dict)
    assert isinstance(tree, dict)
    assert f'"chain{DEEP - 1}"' in snapshot["tree"]


def test_snapshot_of_a_deep_scene_needs_no_deep_python_stack(view: _QuickViewLike) -> None:
    """A deep scene must not need a deep Python stack.

    A recursive walk used one frame per level: a snapshot called from a host's deep stack
    (a DCC callback chain) failed with a RecursionError even though the tree was cut at 300.
    """
    _build(view, chainDepth=DEEP)
    introspector = Introspector(RefRegistry())

    snapshot = _with_stack_headroom(100, lambda: introspector.snapshot(max_depth=500))
    tree = _with_stack_headroom(100, lambda: introspector.object_tree(max_depth=500))

    _expect_complete_deep_snapshot(snapshot, tree)
    assert f'"chain{DEEP - 1}"' in tree["tree"]


def test_snapshot_of_a_deep_widget_tree_needs_no_deep_python_stack(
    qapp: QtWidgets.QApplication,
) -> None:
    """Snapshot of a deep widget tree needs no deep python stack."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    top = QtWidgets.QWidget()
    parent = top

    for _ in range(250):
        # NOTE: test fixture widget; a tooltip would change what the tools under test see.
        parent = QtWidgets.QWidget(parent)

    top.show()

    try:
        introspector = Introspector(RefRegistry())
        reply = _with_stack_headroom(100, lambda: introspector.snapshot(max_depth=300))
    finally:
        top.close()
        top.deleteLater()

    assert isinstance(reply, dict)
    assert reply["widget_count"] >= 250


def test_snapshot_lists_the_items_of_a_very_deep_tree_widget(
    qapp: QtWidgets.QApplication,
) -> None:
    """``QTreeWidget`` items were read recursively: 1500 nested levels raised a RecursionError."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    tree = QtWidgets.QTreeWidget()
    item = QtWidgets.QTreeWidgetItem(tree, ["root"])

    for i in range(1500):
        item = QtWidgets.QTreeWidgetItem(item, [str(i)])

    tree.resize(300, 300)
    tree.show()

    try:
        reply = Introspector(RefRegistry()).snapshot(max_depth=10)
    finally:
        tree.close()
        tree.deleteLater()

    assert 1501 == reply["tree"].count("QTreeWidgetItem")
