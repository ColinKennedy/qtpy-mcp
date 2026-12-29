"""Regressions found by driving Anki: Python item models and keys sent while a popup is open."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from qtpy_mcp.probe._qt import QT_BINDING, QtCore, QtWidgets, native
from qtpy_mcp.probe.inputs import InputController
from qtpy_mcp.probe.itemviews import ItemViewActions
from qtpy_mcp.probe.ref_registry import RefRegistry

QApplication = QtWidgets.QApplication


class _VariantModel(QtCore.QAbstractListModel):
    """A list model written in Python whose ``data()`` returns wrapped values."""

    def __init__(self, items: list[str], parent: QtCore.QObject) -> None:
        super().__init__(parent)
        self._items = items

    def rowCount(  # type: ignore[override]
        self, parent: QtCore.QModelIndex = QtCore.QModelIndex()
    ) -> int:
        return 0 if parent.isValid() else len(self._items)

    def data(  # type: ignore[override]
        self, index: QtCore.QModelIndex, role: int = 0
    ) -> object:
        if not index.isValid() or role != QtCore.Qt.ItemDataRole.DisplayRole:
            return None

        return _wrap(self._items[index.row()])


def _wrap(text: str) -> object:
    """What a PyQt Python model may return from ``data()``: a ``QVariant`` (Anki does this).

    PySide has no such wrapper; its models return the plain value, so wrapping is a no-op there.
    """
    if QT_BINDING.startswith("PyQt"):
        return native("QtCore").QVariant(text)

    return text


@pytest.fixture
def variant_view(qapp: QApplication) -> Iterator[QtWidgets.QListView]:
    """Show a list view backed by a Python model."""
    view = QtWidgets.QListView()
    model = _VariantModel(["Default", "Cloze", "Basic"], view)
    view.setModel(model)
    view.show()
    qapp.processEvents()

    yield view
    view.close()


def test_item_view_reads_text_from_python_model(
    registry: RefRegistry, variant_view: QtWidgets.QListView
) -> None:
    """The cell text is the string, not ``<...QVariant object at 0x...>``."""
    actions = ItemViewActions(registry)
    ref = registry.register(variant_view)

    read = actions.item_view(action="read", ref=ref)

    assert ["Default", "Cloze", "Basic"] == [row["text"] for row in read["rows"]]


def test_item_view_finds_and_selects_by_text_in_python_model(
    registry: RefRegistry, variant_view: QtWidgets.QListView
) -> None:
    """A Python model row can be found and selected by its text."""
    actions = ItemViewActions(registry)
    ref = registry.register(variant_view)

    found = actions.item_view(action="find", ref=ref, text="Cloze")
    selected = actions.item_view(action="select", ref=ref, text="Basic")

    assert [1] == found["matches"][0]["path"]
    assert [2] == selected["current"]


@pytest.fixture
def dialog_with_popup(qapp: QApplication) -> Iterator[tuple[QtWidgets.QDialog, QtWidgets.QMenu]]:
    """Show a dialog that has an open popup menu."""
    dialog = QtWidgets.QDialog()
    layout = QtWidgets.QVBoxLayout(dialog)
    layout.addWidget(QtWidgets.QLineEdit())
    dialog.show()
    qapp.processEvents()
    dialog.findChild(QtWidgets.QLineEdit).setFocus()
    menu = QtWidgets.QMenu(dialog)
    menu.addAction("Rename")
    menu.popup(dialog.mapToGlobal(QtCore.QPoint(5, 5)))
    qapp.processEvents()

    yield dialog, menu
    menu.close()
    dialog.close()


def test_keys_without_ref_go_to_the_open_popup(
    registry: RefRegistry,
    qapp: QApplication,
    dialog_with_popup: tuple[QtWidgets.QDialog, QtWidgets.QMenu],
) -> None:
    """Escape closes the menu and leaves the dialog behind it open, as a real key press does."""
    dialog, menu = dialog_with_popup
    assert QApplication.activePopupWidget() is menu

    InputController(registry).keyboard.keys(keys="Escape")
    qapp.processEvents()

    assert not menu.isVisible()
    assert dialog.isVisible()
