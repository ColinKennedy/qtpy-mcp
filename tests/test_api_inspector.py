"""Tests for the ApiInspector (signal connection auditor)."""

import pytest

from qtpy_mcp.probe._qt import QtWidgets as _QtWidgets
from qtpy_mcp.probe.api_inspector import ApiInspector


@pytest.fixture
def api_inspector(registry):
    """Provide an API inspector over the registry."""
    return ApiInspector(registry)


def test_signals_on_button(qapp, sample_window, api_inspector, registry):
    """Signals on button."""
    QPushButton = _QtWidgets.QPushButton

    btn = sample_window.findChild(QPushButton, "IncrementButton")
    assert btn is not None
    ref = registry.register(btn, prefix="w")

    result = api_inspector.signals(ref)
    assert "QPushButton" == result["class"]
    assert "IncrementButton" == result["object_name"]

    # QPushButton has clicked signal
    sig_names = [s["name"] for s in result["signals"]]
    assert "clicked" in sig_names

    # clicked should be connected (sample_app connects it)
    clicked = next(s for s in result["signals"] if s["name"] == "clicked")
    assert clicked["connected"] is True
    assert clicked["receiver_count"] >= 1


def test_signals_unconnected(qapp, api_inspector, registry):
    """Signals unconnected."""
    QPushButton = _QtWidgets.QPushButton

    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    btn = QPushButton("Lonely")
    btn.setObjectName("LonelyButton")
    ref = registry.register(btn, prefix="w")

    result = api_inspector.signals(ref)
    clicked = next(s for s in result["signals"] if s["name"] == "clicked")
    assert clicked["connected"] is False
    assert 0 == clicked["receiver_count"]


def test_signals_after_disconnect(qapp, api_inspector, registry):
    """Signals after disconnect."""
    QPushButton = _QtWidgets.QPushButton

    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    btn = QPushButton("Toggle")
    ref = registry.register(btn, prefix="w")

    handler = lambda: None  # noqa: E731
    btn.clicked.connect(handler)
    r1 = api_inspector.signals(ref)
    clicked1 = next(s for s in r1["signals"] if s["name"] == "clicked")
    assert clicked1["connected"] is True

    btn.clicked.disconnect(handler)
    r2 = api_inspector.signals(ref)
    clicked2 = next(s for s in r2["signals"] if s["name"] == "clicked")
    assert clicked2["connected"] is False


# wanna-split: ignore[WS201]
def test_signals_non_qobject_raises(qapp, api_inspector, registry):
    """Passing a non-QObject ref should raise ValueError."""
    QTreeWidgetItem = _QtWidgets.QTreeWidgetItem

    item = QTreeWidgetItem(["test"])
    ref = registry.register(item, prefix="i")

    with pytest.raises(ValueError, match="not a QObject"):
        api_inspector.signals(ref)


# wanna-split: ignore[WS201]
def test_signals_lists_all_signals(qapp, api_inspector, registry):
    """A QLineEdit should have textChanged, returnPressed, etc."""
    QLineEdit = _QtWidgets.QLineEdit

    edit = QLineEdit()
    ref = registry.register(edit, prefix="w")

    result = api_inspector.signals(ref)
    sig_names = [s["name"] for s in result["signals"]]
    assert "textChanged" in sig_names
    assert "returnPressed" in sig_names
