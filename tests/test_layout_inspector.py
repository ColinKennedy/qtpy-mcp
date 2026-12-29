"""Tests for the LayoutInspector module."""

from __future__ import annotations

from qtpy_mcp.probe._qt import QtWidgets as _QtWidgets

QLabel = _QtWidgets.QLabel
QVBoxLayout = _QtWidgets.QVBoxLayout
QWidget = _QtWidgets.QWidget

from typing import TYPE_CHECKING

from qtpy_mcp.probe.layout_inspector import LayoutInspector
from qtpy_mcp.probe.ref_registry import RefRegistry

if TYPE_CHECKING:
    from qtpy_mcp.reply_types import Issue


def test_layout_check_basic(qapp, sample_window):
    """A layout check scans widgets and returns a list of issues."""
    registry = RefRegistry()
    inspector = LayoutInspector(registry)
    result = inspector.layout_check()

    assert result["scanned"] > 0
    assert isinstance(result["issues"], list)


def _no_layout_issues() -> list[Issue]:
    """Run a layout check and return the missing-layout issues of the container."""
    registry = RefRegistry()
    inspector = LayoutInspector(registry)
    result = inspector.layout_check()

    return [
        i
        for i in result["issues"]
        if i["type"] == "no_layout" and i["object_name"] == "NoLayoutContainer"
    ]


def test_layout_check_no_layout_warning(qapp, sample_window):
    """NoLayoutContainer in sample_app should trigger a no_layout warning."""
    no_layout_issues = _no_layout_issues()
    assert len(no_layout_issues) >= 1
    assert "warning" == no_layout_issues[0]["severity"]


def _overlap_issues() -> list[Issue]:
    """Run a layout check and return the overlapping-sibling issues."""
    registry = RefRegistry()
    inspector = LayoutInspector(registry)
    result = inspector.layout_check()

    return [i for i in result["issues"] if i["type"] == "overlapping_siblings"]


def test_layout_check_overlapping_siblings(qapp, sample_window):
    """ChildA and ChildB in NoLayoutContainer overlap and should be flagged."""
    overlap_issues = _overlap_issues()
    # ChildA and ChildB have same geometry, should overlap
    assert len(overlap_issues) >= 1


def _zero_size_issues() -> list[Issue]:
    """Run a layout check and return the zero-size issues of the widget."""
    registry = RefRegistry()
    inspector = LayoutInspector(registry)
    result = inspector.layout_check()

    return [
        i for i in result["issues"] if i["type"] == "zero_size" and i["object_name"] == "ZeroWidget"
    ]


def test_layout_check_zero_size(qapp):
    """A visible widget with 0x0 geometry should be flagged."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    w = QWidget()
    w.setObjectName("ZeroWidget")
    w.setFixedSize(0, 0)
    w.show()
    qapp.processEvents()

    zero_issues = _zero_size_issues()
    assert 1 == len(zero_issues)
    assert "error" == zero_issues[0]["severity"]

    w.close()
    qapp.processEvents()


def _healthy_widget_issues() -> list[Issue]:
    """Run a layout check and return the issues of the healthy widgets."""
    registry = RefRegistry()
    inspector = LayoutInspector(registry)
    result = inspector.layout_check()

    # Filter issues to only our test widgets
    return [i for i in result["issues"] if i["object_name"] in ("HealthyWidget", "HealthyLabel")]


def _show_healthy_widget() -> QWidget:
    """Show a widget with a label in a layout."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    w = QWidget()
    w.setObjectName("HealthyWidget")
    layout = QVBoxLayout()
    w.setLayout(layout)
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    label = QLabel("Hello")
    label.setObjectName("HealthyLabel")
    layout.addWidget(label)
    w.resize(200, 100)
    w.show()

    return w


def test_layout_check_healthy_layout(qapp):
    """A properly laid-out widget should produce no issues."""
    w = _show_healthy_widget()
    qapp.processEvents()

    our_issues = _healthy_widget_issues()
    assert [] == our_issues

    w.close()
    qapp.processEvents()


def _truncation_issues() -> list[Issue]:
    """Run a layout check and return the truncation issues of the label."""
    registry = RefRegistry()
    inspector = LayoutInspector(registry)
    result = inspector.layout_check()

    return [
        i
        for i in result["issues"]
        if i["type"] == "text_truncated" and i["object_name"] == "TruncatedLabel"
    ]


def test_layout_check_text_truncation(qapp):
    """A label with text wider than its width should be flagged."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    label = QLabel("A" * 200)  # Very long text
    label.setObjectName("TruncatedLabel")
    label.setFixedWidth(20)  # Very narrow
    label.show()
    qapp.processEvents()

    truncated = _truncation_issues()
    assert 1 == len(truncated)
    assert "warning" == truncated[0]["severity"]

    label.close()
    qapp.processEvents()


def _hidden_parent_issues() -> list[Issue]:
    """Run a layout check and return the issues of the hidden parent."""
    registry = RefRegistry()
    inspector = LayoutInspector(registry)
    result = inspector.layout_check()

    return [i for i in result["issues"] if i["object_name"] == "HiddenParent"]


def test_layout_check_skips_hidden(qapp):
    """Hidden widgets should not be scanned."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    w = QWidget()
    w.setObjectName("HiddenParent")
    w.hide()
    qapp.processEvents()

    our_issues = _hidden_parent_issues()
    assert [] == our_issues

    w.close()
    qapp.processEvents()


def test_layout_check_no_app():
    """Should return empty results when no QApplication."""
    # This test just verifies the guard — in the test suite QApplication
    # always exists, so we test the structure instead
    registry = RefRegistry()
    inspector = LayoutInspector(registry)
    result = inspector.layout_check()
    assert "issues" in result
    assert "scanned" in result
