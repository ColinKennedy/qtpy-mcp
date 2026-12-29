"""Rows change under a named item while an item view action runs."""

from pathlib import Path

import pytest

from qtpy_mcp.probe._qt import QT_BINDING, QtCore, QtGui, QtWidgets, native
from qtpy_mcp.probe.itemviews import ItemViewActions
from qtpy_mcp.probe.ref_registry import RefRegistry
from tests.qml_core_support import has_quick

pytestmark = [
    pytest.mark.qt,
    pytest.mark.skipif(QT_BINDING != "PySide6" or not has_quick(), reason="requires PySide6 Quick"),
]


class Mutation(QtCore.QObject):
    """Changes the proxy model when applied."""

    def __init__(self, proxy: QtCore.QSortFilterProxyModel, remove: bool) -> None:
        """Remember what to change."""
        super().__init__()
        self.proxy = proxy
        self.calls = 0
        self.remove = remove

    @QtCore.Slot()
    def apply(self) -> None:
        """Change the model, counting the calls."""
        self.calls += 1

        if self.remove:
            source = self.proxy.sourceModel()
            assert source is not None
            assert source.removeRow(80)
        else:
            self.proxy.sort(0, QtCore.Qt.SortOrder.DescendingOrder)


@pytest.mark.parametrize("change", ["sort", "remove", "insert"])
def test_select_named_record_during_model_change(qapp: QtWidgets.QApplication, change: str) -> None:
    """Select named record during model change."""
    owner = QtCore.QObject()
    source = QtGui.QStandardItemModel(owner)

    for number in range(120):
        source.appendRow(QtGui.QStandardItem(f"record-{number:03d}"))

    proxy = QtCore.QSortFilterProxyModel(owner)
    proxy.setSourceModel(source)
    proxy.sort(0)
    mutation = Mutation(proxy, change == "remove")
    view = native("QtQuick").QQuickView()
    view.rootContext().setContextProperty("recordModel", proxy)
    view.rootContext().setContextProperty("mutation", mutation)
    path = Path(__file__).parent / "fixtures" / "qml" / "stress_model_select.qml"
    view.setSource(QtCore.QUrl.fromLocalFile(str(path)))
    root = view.rootObject()
    assert root is not None, view.errors()
    view.show()
    qapp.processEvents()
    refs = RefRegistry()
    actor = ItemViewActions(refs)
    records = refs.register(root.findChild(QtCore.QObject, "records"))

    try:
        if change == "insert":
            proxy.sort(0, QtCore.Qt.SortOrder.DescendingOrder)
            actor.item_view(records, "select", text="record-080")
            assert "record-080" == root.property("clickedKey")
            source.insertRow(0, QtGui.QStandardItem("record-added"))
            assert root.setProperty("clickedKey", "")
        else:
            assert root.setProperty("armed", True)

        if change == "remove":
            with pytest.raises(ValueError, match="no longer contains"):
                actor.item_view(records, "select", text="record-080")

            assert "" == root.property("clickedKey")
        else:
            actor.item_view(records, "select", text="record-080")
            assert "record-080" == root.property("clickedKey")

        assert mutation.calls == int(change != "insert")
    finally:
        refs.clear()
        view.close()
        view.deleteLater()
        qapp.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
