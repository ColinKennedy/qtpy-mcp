"""Spatial understanding against real widgets (needs a Qt binding; offscreen)."""

from __future__ import annotations

import base64
from collections.abc import Iterator
from typing import TYPE_CHECKING

import pytest

from qtpy_mcp.probe import Probe
from qtpy_mcp.probe._qt import QtWidgets
from qtpy_mcp.probe.finder import SemanticFinder
from qtpy_mcp.probe.introspector import Introspector
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.screenshotter import Screenshotter
from qtpy_mcp.probe.spatial import SpatialInspector
from qtpy_mcp.reply_types import (
    AnnotatedScreenshotReply,
    DescribeLayoutReply,
    LegendEntry,
    NeighborsReply,
    OcclusionReply,
    ScoredWidget,
)

if TYPE_CHECKING:
    from qtpy_mcp.probe.ref_registry import RefRegistry
    from qtpy_mcp.probe.spatial import SpatialInspector


pytestmark = pytest.mark.qt


@pytest.fixture
def ui(qapp: QtWidgets.QApplication) -> Iterator[dict[str, QtWidgets.QWidget]]:
    """A small form, with its widgets by name."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    win = QtWidgets.QWidget()
    win.setWindowTitle("Spatial Test")
    grid = QtWidgets.QGridLayout(win)
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    name_label = QtWidgets.QLabel("Name:")
    name_edit = QtWidgets.QLineEdit()
    name_edit.setObjectName("nameEdit")
    name_label.setBuddy(name_edit)
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    mail_label = QtWidgets.QLabel("Email:")
    mail_edit = QtWidgets.QLineEdit()
    mail_edit.setObjectName("mailEdit")
    mail_label.setBuddy(mail_edit)
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    ok = QtWidgets.QPushButton("OK")
    ok.setObjectName("okButton")
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    cancel = QtWidgets.QPushButton("Cancel")
    cancel.setObjectName("cancelButton")
    grid.addWidget(name_label, 0, 0)
    grid.addWidget(name_edit, 0, 1)
    grid.addWidget(mail_label, 1, 0)
    grid.addWidget(mail_edit, 1, 1)
    grid.addWidget(ok, 2, 0)
    grid.addWidget(cancel, 2, 1)
    win.resize(400, 200)
    win.show()
    qapp.processEvents()

    yield {
        "win": win,
        "name_label": name_label,
        "name_edit": name_edit,
        "mail_edit": mail_edit,
        "ok": ok,
        "cancel": cancel,
    }
    win.close()
    qapp.processEvents()


def _spatial() -> tuple[SpatialInspector, RefRegistry]:

    reg = RefRegistry()

    return SpatialInspector(reg, SemanticFinder(reg)), reg


def _plain_png(widget: QtWidgets.QWidget) -> str:

    reg = RefRegistry()

    return str(Screenshotter(reg).screenshot(ref=reg.register(widget))["image"])


def _find_ok_button() -> ScoredWidget:
    """The finder's entry for the OK button."""
    return SemanticFinder(RefRegistry()).find(object_name="okButton")["widgets"][0]


def _expect_button_rects(
    hit: ScoredWidget, ok: QtWidgets.QWidget, ui: dict[str, QtWidgets.QWidget]
) -> None:
    """Expect button rects."""
    assert hit["window_rect"]["x"] == ok.mapTo(ui["win"], ok.rect().topLeft()).x()
    assert hit["window_rect"]["width"] == ok.width()
    assert hit["screen_rect"]["y"] == ok.mapToGlobal(ok.rect().topLeft()).y()


def test_rect_fields_in_summary(ui: dict[str, QtWidgets.QWidget]) -> None:
    """Rect fields in summary."""
    hit = _find_ok_button()
    ok = ui["ok"]
    _expect_button_rects(hit, ok, ui)


def test_widget_details_and_snapshot_have_rects(ui: dict[str, QtWidgets.QWidget]) -> None:
    """Widget details and snapshot have rects."""
    reg = RefRegistry()
    intro = Introspector(reg)
    snap = intro.snapshot()["tree"]
    assert "@" in snap.splitlines()[0]
    details = intro.widget_details(reg.register(ui["ok"]))
    assert {"x", "y", "width", "height"} == set(details["window_rect"])
    assert "screen_rect" in details


def test_below_and_above(ui: dict[str, QtWidgets.QWidget]) -> None:
    """Below and above."""
    sp, reg = _spatial()
    below = sp.find_relative("below", reg.register(ui["name_edit"]))["widgets"]
    assert "mailEdit" == below[0]["objectName"]
    assert below[0]["gap"] >= 0 and below[0]["aligned"]
    above = sp.find_relative("above", reg.register(ui["ok"]))["widgets"]
    assert above[0]["text"] in ("Name:", "Email:")
    assert all(w["gap"] >= 0 for w in above)


def test_left_right_with_class_filter_and_description(ui: dict[str, QtWidgets.QWidget]) -> None:
    """Left right with class filter and description."""
    sp, _ = _spatial()
    out = sp.find_relative("right_of", "Name:", class_name="QLineEdit")
    assert "nameEdit" == out["widgets"][0]["objectName"]
    left = sp.find_relative("left_of", "nameEdit", class_name="QLabel")
    assert "Name:" == left["widgets"][0]["text"]


def test_contains_inside_overlaps_nearest(ui: dict[str, QtWidgets.QWidget]) -> None:
    """Contains inside overlaps nearest."""
    sp, reg = _spatial()
    ref = reg.register(ui["ok"])
    assert "QWidget" == sp.find_relative("contains", ref)["widgets"][0]["class"]
    assert sp.find_relative("inside", reg.register(ui["win"]))["count"] >= 6
    assert 0 == sp.find_relative("overlaps", ref)["count"]
    ui["cancel"].move(ui["ok"].x() + 5, ui["ok"].y())
    assert "cancelButton" == sp.find_relative("overlaps", ref)["widgets"][0]["objectName"]
    near = sp.find_relative("nearest", reg.register(ui["name_edit"]))["widgets"]
    assert near[0]["gap"] <= near[-1]["gap"]


def test_bad_relation_and_missing_reference(ui: dict[str, QtWidgets.QWidget]) -> None:
    """Bad relation and missing reference."""
    sp, _ = _spatial()

    with pytest.raises(ValueError, match="relation"):
        sp.find_relative("sideways", "w1")

    with pytest.raises(ValueError, match="No widget matched"):
        sp.find_relative("below", "zzzzqqqq nothing like this")


def _expect_vertical_neighbors(n: NeighborsReply) -> None:
    """Expect vertical neighbors."""
    assert "nameEdit" == n["above"]["objectName"]
    assert "cancelButton" == n["below"]["objectName"]
    assert n["right_of"] is None


def test_neighbors_have_gaps(ui: dict[str, QtWidgets.QWidget]) -> None:
    """Neighbors have gaps."""
    sp, reg = _spatial()
    n = sp.neighbors(reg.register(ui["mail_edit"]))
    _expect_vertical_neighbors(n)
    assert "Email:" == n["left_of"]["text"]
    expected = ui["mail_edit"].y() - (ui["name_edit"].y() + ui["name_edit"].height())
    assert n["above"]["gap"] == expected


def _expect_layout_text(text: str) -> None:
    """Expect layout text."""
    assert "Row 1" in text and "Row 3" in text
    assert "Columns" in text
    assert "Label -> buddy" in text and "'Name:'" in text


def _expect_tab_order_and_buddies(out: DescribeLayoutReply, sp: SpatialInspector) -> None:
    """Expect tab order and buddies."""
    assert len(out["tab_order"]) >= 4
    assert 2 == len(out["buddies"])
    assert 3 == sp.describe_layout(window_title="spatial")["rows"]


def test_describe_layout(ui: dict[str, QtWidgets.QWidget]) -> None:
    """Describe layout."""
    sp, reg = _spatial()
    out = sp.describe_layout(ref=reg.register(ui["ok"]))
    text = out["text"]
    assert 3 == out["rows"]
    _expect_layout_text(text)
    _expect_tab_order_and_buddies(out, sp)

    with pytest.raises(ValueError, match="No visible window"):
        sp.describe_layout(window_title="nope")


def _expect_mostly_covered(covered: OcclusionReply) -> None:
    """Expect mostly covered."""
    assert covered["covered_fraction"] > 0.9
    assert covered["visible_fraction"] < 0.1
    assert "QFrame" == covered["occluders"][0]["class"]


def test_occlusion(ui: dict[str, QtWidgets.QWidget]) -> None:
    """Occlusion."""
    sp, reg = _spatial()
    ref = reg.register(ui["ok"])
    clear = sp.occlusion(ref)
    assert clear["visible"] and clear["fully_visible"]

    cover = QtWidgets.QFrame(ui["win"])
    cover.setGeometry(ui["ok"].geometry())
    cover.show()
    cover.raise_()
    covered = sp.occlusion(ref)
    _expect_mostly_covered(covered)
    cover.deleteLater()

    ui["ok"].hide()
    assert sp.occlusion(ref)["visible"] is False


def test_occlusion_caps_a_huge_grid_instead_of_freezing_the_gui(
    ui: dict[str, QtWidgets.QWidget],
) -> None:
    """Occlusion caps a huge grid instead of freezing the GUI."""
    sp, reg = _spatial()
    ref = reg.register(ui["ok"])

    info = sp.occlusion(ref, grid=10**9)

    assert info["visible"] and info["fully_visible"]


def test_occlusion_clipped_by_parent(ui: dict[str, QtWidgets.QWidget]) -> None:
    """Occlusion clipped by parent."""
    sp, reg = _spatial()
    ref = reg.register(ui["ok"])
    ui["ok"].move(ui["win"].width() - 10, ui["ok"].y())  # mostly outside the window
    out = sp.occlusion(ref)
    assert out["clipped_fraction"] > 0.5
    assert not out["fully_visible"]


def _expect_annotated_png(out: AnnotatedScreenshotReply, plain: str) -> None:
    """Expect annotated png."""
    assert "png" == out["format"]
    assert b"\x89PNG" == base64.b64decode(out["image"])[:4]
    assert out["image"] != plain


def _expect_legend_order(legend: list[LegendEntry]) -> None:
    """Expect legend order."""
    assert [e["n"] for e in legend] == list(range(1, len(legend) + 1))
    assert {e["objectName"] for e in legend} >= {"nameEdit", "okButton"}
    assert "Name:" == legend[0]["text"]  # reading order: first row first


def test_annotated_screenshot(ui: dict[str, QtWidgets.QWidget]) -> None:
    """Annotated screenshot."""
    sp, reg = _spatial()
    plain = _plain_png(ui["win"])
    out = sp.screenshot_annotated(ref=reg.register(ui["win"]))
    _expect_annotated_png(out, plain)
    legend = out["legend"]
    _expect_legend_order(legend)
    assert "cancelButton" == legend[-1]["objectName"]

    for e in legend:
        assert reg.resolve(e["ref"]) is not None


def _expect_spatial_dispatch(probe: Probe, ref: str) -> None:
    """Expect spatial dispatch."""
    assert "above" in probe._dispatch("neighbors", {"ref": ref})
    assert "text" in probe._dispatch("describe_layout", {})
    assert "visible" in probe._dispatch("occlusion", {"ref": ref})


def test_probe_dispatch(ui: dict[str, QtWidgets.QWidget], qapp: QtWidgets.QApplication) -> None:
    """Probe dispatch."""
    probe = Probe(qapp, 0)
    found = probe._dispatch("find_relative", {"relation": "below", "to": "Name:"})
    ref = found["reference"]["ref"]
    assert found["count"] >= 1
    _expect_spatial_dispatch(probe, ref)
    assert probe._dispatch("screenshot_annotated", {})["legend"]
    probe.setParent(None)
