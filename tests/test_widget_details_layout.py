"""Tests for the layout fields added to widget_details."""

from qtpy_mcp.probe._qt import QtWidgets as _QtWidgets

QLabel = _QtWidgets.QLabel
QVBoxLayout = _QtWidgets.QVBoxLayout
QWidget = _QtWidgets.QWidget

from qtpy_mcp.probe._qt import QtWidgets
from qtpy_mcp.probe.introspector import Introspector
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.reply_types import WidgetDetailsReply


def _show_labelled_widget() -> QtWidgets.QWidget:
    """Show labelled widget."""
    w = QWidget()
    w.setObjectName("LayoutTestWidget")
    layout = QVBoxLayout()
    w.setLayout(layout)
    layout.addWidget(QLabel("test"))
    w.show()

    return w


def _expect_size_hint(details: WidgetDetailsReply) -> None:
    """Expect size hint."""
    assert "size_hint" in details
    assert isinstance(details["size_hint"], tuple)
    assert len(details["size_hint"]) == 2


def _expect_policy_and_layout(details: WidgetDetailsReply) -> None:
    """Expect policy and layout."""
    assert "size_policy" in details
    assert "x" in details["size_policy"]  # e.g. "PreferredxPreferred"

    assert details["layout"] == "QVBoxLayout"


def _expect_margins(details: WidgetDetailsReply) -> None:
    """Expect margins."""
    assert "margins" in details
    assert isinstance(details["margins"], tuple)
    assert len(details["margins"]) == 4


def test_widget_details_has_layout_fields(qapp):
    """widget_details should include size_hint, size_policy, layout, margins."""
    registry = RefRegistry()
    introspector = Introspector(registry)

    w = _show_labelled_widget()
    qapp.processEvents()

    ref = registry.register(w, prefix="w")
    details = introspector.widget_details(ref)

    _expect_size_hint(details)

    _expect_policy_and_layout(details)

    _expect_margins(details)

    w.close()
    qapp.processEvents()


def test_widget_details_no_layout(qapp):
    """A widget without a layout should show layout: 'none'."""
    registry = RefRegistry()
    introspector = Introspector(registry)

    w = QWidget()
    w.setObjectName("NoLayoutWidget")
    w.show()
    qapp.processEvents()

    ref = registry.register(w, prefix="w")
    details = introspector.widget_details(ref)

    assert details["layout"] == "none"

    w.close()
    qapp.processEvents()


def test_widget_details_min_size_hint(qapp):
    """QLabel should have a valid minimumSizeHint."""
    registry = RefRegistry()
    introspector = Introspector(registry)

    label = QLabel("Hello World")
    label.setObjectName("HintLabel")
    label.show()
    qapp.processEvents()

    ref = registry.register(label, prefix="w")
    details = introspector.widget_details(ref)

    assert "min_size_hint" in details
    assert isinstance(details["min_size_hint"], tuple)

    label.close()
    qapp.processEvents()
