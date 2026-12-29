"""Items with NaN, infinite or enormous geometry must not break whole-scene inspection.

``height: Infinity`` is legal QML. ``round(float('inf'))`` raises ``OverflowError``, which used
to fail the entire ``snapshot`` and ``layout_check`` for one odd item.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from qtpy_mcp.json_types import JSON
from qtpy_mcp.probe import Probe, _quick
from qtpy_mcp.probe._qt import QtWidgets
from tests.qml_core_support import has_quick, load_view, pump

pytestmark = [
    pytest.mark.qt,
    pytest.mark.skipif(not has_quick(), reason="binding has no QtQuick/QtQml/QtQuickWidgets"),
]


@pytest.fixture
def probe(qapp: QtWidgets.QApplication) -> Iterator[Probe]:
    """A probe on a degenerate-geometry scene."""
    p = Probe(qapp)
    view = load_view("degenerate_geometry.qml")

    yield p
    view.close()
    view.deleteLater()
    p.shutdown()
    p.setParent(None)
    p.deleteLater()
    pump(20)


def _call(probe: Probe, method: str, **params: JSON) -> object:
    return probe._dispatch_guarded(method, params)


def _expect_non_finite_rounding() -> None:
    """Expect non finite rounding."""
    assert _quick.finite_round(float("nan")) == 0
    assert _quick.finite_round(float("inf")) == 2**30
    assert _quick.finite_round(float("-inf")) == -(2**30)


def test_finite_round_handles_non_finite_values() -> None:
    """Finite round handles non finite values."""
    _expect_non_finite_rounding()
    assert _quick.finite_round(1e300) == 2**30
    assert _quick.finite_round(2.6) == 3


def test_snapshot_lists_every_item_including_the_degenerate_ones(probe: Probe) -> None:
    """Snapshot lists every item including the degenerate ones."""
    snap = _call(probe, "snapshot", max_depth=6)
    text = str(snap)

    for name in ("infiniteHeight", "nanWidth", "negativeInfinity", "huge", "okButton"):
        assert name in text, name


def test_layout_check_survives_and_scans_the_whole_scene(probe: Probe) -> None:
    """Layout check survives and scans the whole scene."""
    result = _call(probe, "layout_check")
    assert result["scanned"] >= 5


@pytest.mark.parametrize(
    "method", ["object_tree", "describe_layout", "qml_items", "accessibility_audit"]
)
def test_other_whole_scene_tools_survive(probe: Probe, method: str) -> None:
    """Other whole scene tools survive."""
    _call(probe, method)


def test_find_and_details_work_on_a_degenerate_item(probe: Probe) -> None:
    """Find and details work on a degenerate item."""
    found = _call(probe, "find_widget", object_name="infiniteHeight")
    ref = found["widgets"][0]["ref"]
    details = _call(probe, "widget_details", ref=ref)
    assert details["objectName"] == "infiniteHeight"
    _call(probe, "neighbors", ref=ref)
    _call(probe, "occlusion", ref=ref, grid=3)


def test_annotated_screenshot_survives(probe: Probe) -> None:
    """Annotated screenshot survives."""
    _call(probe, "screenshot_annotated")
