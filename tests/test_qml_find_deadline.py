"""A semantic search over a huge QML scene stops at its time budget and says so."""

import pytest

from qtpy_mcp.probe import finder
from qtpy_mcp.probe._qt import QT_BINDING, QtWidgets
from qtpy_mcp.probe.finder import SemanticFinder
from qtpy_mcp.probe.ref_registry import RefRegistry
from tests.qml_core_support import has_quick, load_view, pump

pytestmark = [
    pytest.mark.qt,
    pytest.mark.skipif(not has_quick() or QT_BINDING == "PySide2", reason="requires Qt Quick"),
]


def test_find_reports_truncation_when_the_budget_is_spent(
    qapp: QtWidgets.QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Find reports truncation when the budget is spent."""
    view = load_view("core_main.qml")
    pump(200)
    assert view.isVisible()
    search = SemanticFinder(RefRegistry())
    complete = search.find(class_name="Rectangle")
    assert complete["count"] >= 1
    assert "truncated" not in complete
    monkeypatch.setattr(finder, "_SEARCH_BUDGET_SECONDS", -1.0)
    partial = search.find(class_name="Rectangle")
    assert partial["truncated"] is True
    assert partial["count"] < complete["count"]
    monkeypatch.undo()
    assert "truncated" not in search.find(class_name="Rectangle")
