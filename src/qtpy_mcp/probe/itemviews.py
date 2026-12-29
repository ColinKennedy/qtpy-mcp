"""Item views (list, table, tree): find rows, select, expand, edit, sort, read model data."""

from __future__ import annotations

from typing import TYPE_CHECKING

from qtpy_mcp.json_types import JSON
from qtpy_mcp.probe import _quick_input, _quick_widgets
from qtpy_mcp.probe._qt import QtCore, QtWidgets, optional, scoped
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.reply_types import (
    ItemViewReply,
    RowInfo,
    ViewCountReply,
    ViewEditReply,
    ViewExpandAllReply,
    ViewExpandReply,
    ViewReadReply,
    ViewSelectedReply,
    ViewSortReply,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

_QApplication = QtWidgets.QApplication
_QAbstractItemView = QtWidgets.QAbstractItemView
_QTreeView = QtWidgets.QTreeView
_QTableView = QtWidgets.QTableView
_QModelIndex = QtCore.QModelIndex
_Qt = scoped(QtCore.Qt)
_QItemSelectionModel = scoped(QtCore.QItemSelectionModel)

_DEFAULT_LIMIT = 100
_MAX_SCAN = 20000


_Model = QtCore.QAbstractItemModel
_Index = QtCore.QModelIndex


class ItemViewActions:
    """One entry point, ``item_view``, with an ``action`` option, for any QAbstractItemView."""

    def __init__(self, registry: RefRegistry) -> None:
        """Resolve refs through the given registry."""
        self._registry = registry
        self._quick = _quick_input.QuickInput(registry)

    def item_view(
        self,
        ref: str,
        action: str = "read",
        text: str | None = None,
        texts: list[str] | None = None,
        row: int | None = None,
        path: list[int] | None = None,
        column: int | None = None,
        exact: bool = False,
        value: object = None,
        mode: str = "replace",
        order: str = "asc",
        limit: int = _DEFAULT_LIMIT,
        all: bool = False,  # noqa: A002
    ) -> ItemViewReply:
        """Act on a list/table/tree view.

        ``action``:
          * ``count``: top-level rows, total rows, columns.
          * ``read``: model data (up to ``limit`` rows) with headers.
          * ``find``: rows whose text matches ``text`` (contains; ``exact=True`` for equals),
            optionally restricted to ``column``.
          * ``select``: select the rows addressed by ``text``/``texts``/``row``/``path``;
            ``mode`` is ``replace`` (default), ``add`` or ``toggle``.
          * ``selected``: current selection.
          * ``expand`` / ``collapse``: tree rows (``all=True`` for every row).
          * ``edit``: set the cell's data to ``value``.
          * ``sort``: sort by ``column`` (``order`` asc|desc).

        A row is addressed by ``path``, a list of row numbers from the root
        (``[1, 0]`` = first child of the second top-level row), or by ``row`` for
        top-level rows.
        """
        if self._quick.wants(ref):
            return _quick_widgets.item_view(
                self._quick, self._registry, self._quick.resolve(ref), action, text, row,
                column, exact, value, limit,
            )  # fmt: skip

        view = self._view(ref)
        model = _require_model(view)

        if action == "count":
            return self._count(model)

        if action == "read":
            return self._read(model, limit)

        if action == "find":
            # An empty string is a value of its own here, not the same as None.
            if text is None:  # colint: ignore[API-006]
                raise ValueError("find needs text")

            hits = self._find(model, text, exact, column)

            return {"count": len(hits), "matches": [self._describe(model, i) for i in hits[:limit]]}

        if action == "selected":
            return self._selected(view)

        if action == "sort":
            return self._sort(view, model, column or 0, order)

        if action in ("expand", "collapse"):
            return self._expand(view, model, action, text, texts, row, path, column, exact, all)

        targets = self._targets(model, text, texts, row, path, column, exact)

        if action == "select":
            return self._select(view, targets, mode)

        if action == "edit":
            return self._edit(model, targets, value, column)

        raise ValueError(
            f"Unknown action {action!r} "
            "(count, read, find, select, selected, expand, collapse, edit, sort)"
        )

    # ---------------------------------------------------------------- plumbing

    def _view(self, ref: str) -> _QAbstractItemView:
        obj = self._registry.resolve_or_raise(ref)

        if not isinstance(obj, _QAbstractItemView):
            raise ValueError(f"Ref {ref} ({type(obj).__name__}) is not an item view")

        return obj

    @staticmethod
    def _children(model: _Model, parent: _Index) -> list[_Index]:
        if model.canFetchMore(parent):
            model.fetchMore(parent)

        return [model.index(r, 0, parent) for r in range(model.rowCount(parent))]

    def _walk(self, model: _Model) -> list[_Index]:
        """Every row (column-0 index), depth first."""
        out: list[_Index] = []
        stack = list(reversed(self._children(model, _QModelIndex())))

        while stack and len(out) < _MAX_SCAN:
            index = stack.pop()
            out.append(index)
            stack.extend(reversed(self._children(model, index)))

        return out

    @staticmethod
    def _row_path(index: _Index) -> list[int]:
        rows: list[int] = []

        while index.isValid():
            rows.append(index.row())
            index = index.parent()

        return rows[::-1]

    def _describe(self, model: _Model, index: _Index) -> RowInfo:
        cells = _row_cells(index, model)

        return {"path": self._row_path(index), "cells": cells, "text": cells[0] if cells else None}

    def _index_at(self, model: _Model, path: list[int], column: int = 0) -> _Index:
        parent = _QModelIndex()

        for depth, r in enumerate(path):
            if r < 0 or r >= model.rowCount(parent):
                raise ValueError(f"Row {r} out of range at depth {depth} (path {path})")

            index = model.index(r, column if depth == len(path) - 1 else 0, parent)
            parent = index

        return parent

    def _find(self, model: _Model, text: str, exact: bool, column: int | None) -> list[_Index]:
        wanted = text.casefold()
        hits: list[_Index] = []

        for index in self._walk(model):
            parent = index.parent()
            columns = [column] if column is not None else range(_column_count(model, parent))

            for c in columns:
                cell = _plain(
                    model.index(index.row(), c, parent).data(_Qt.ItemDataRole.DisplayRole)
                )
                label = "" if cell is None else str(cell).casefold()

                if (label == wanted) if exact else (wanted in label):
                    hits.append(index)

                    break

        return hits

    def _targets(
        self,
        model: _Model,
        text: str | None,
        texts: list[str] | None,
        row: int | None,
        path: list[int] | None,
        column: int | None,
        exact: bool,
    ) -> list[_Index]:
        col = column or 0

        # An empty container is a value of its own here, not the same as None.
        if path is not None:  # colint: ignore[API-006]
            return [self._index_at(model, list(path), col)]

        # Zero is a valid value here, not the same as None.
        if row is not None:  # colint: ignore[API-006]
            return [self._index_at(model, [row], col)]

        wanted = _wanted_texts(text, texts)

        out: list[_Index] = []

        for item in wanted:
            hits = self._find(model, item, exact, column)

            if not hits:
                raise ValueError(f"No row matching {item!r}")

            out.append(hits[0])

        return out

    # ----------------------------------------------------------------- actions

    def _count(self, model: _Model) -> ViewCountReply:
        total = len(self._walk(model))

        return {
            "rows": model.rowCount(_QModelIndex()),
            "total_rows": total,
            "columns": _column_count(model, _QModelIndex()),
        }

    def _read(self, model: _Model, limit: int) -> ViewReadReply:
        columns = _column_count(model, _QModelIndex())
        headers = [
            _plain(model.headerData(c, _Qt.Orientation.Horizontal, _Qt.ItemDataRole.DisplayRole))
            for c in range(columns)
        ]
        rows = self._walk(model)

        return {
            "headers": headers,
            "total_rows": len(rows),
            "truncated": len(rows) > limit,
            "rows": [self._describe(model, i) for i in rows[:limit]],
        }

    def _first_columns(
        self, model: QtCore.QAbstractItemModel, sel: QtCore.QItemSelectionModel | None
    ) -> list[QtCore.QModelIndex]:
        """Return the first-column index of each selected row once."""
        seen: list[_Index] = []
        keys: set[tuple[int, ...]] = set()

        for index in sel.selectedIndexes() if sel is not None else []:
            first = model.index(index.row(), 0, index.parent())
            key = tuple(self._row_path(first))

            if key not in keys:
                keys.add(key)
                seen.append(first)

        return seen

    def _selected_rows(
        self, model: QtCore.QAbstractItemModel, view: QtWidgets.QAbstractItemView
    ) -> list[QtCore.QModelIndex]:
        """Return one index for each selected row."""
        sel = optional(view.selectionModel())

        return self._first_columns(model, sel)

    def _selected(self, view: _QAbstractItemView) -> ViewSelectedReply:
        model = _require_live_model(view)

        seen = self._selected_rows(model, view)

        current = view.currentIndex()

        return {
            "count": len(seen),
            "rows": [self._describe(model, i) for i in seen],
            "current": self._row_path(current) if current.isValid() else None,
        }

    def _select(
        self, view: _QAbstractItemView, targets: list[_Index], mode: str
    ) -> ViewSelectedReply:
        if mode not in ("replace", "add", "toggle"):
            raise ValueError("mode must be replace, add or toggle")

        sel = _apply_selection(mode, targets, view)

        sel.setCurrentIndex(targets[-1], _QItemSelectionModel.SelectionFlag.NoUpdate)
        view.scrollTo(targets[-1])
        _QApplication.processEvents()

        return self._selected(view)

    def _expand(
        self,
        view: _QAbstractItemView,
        model: _Model,
        action: str,
        text: str | None,
        texts: list[str] | None,
        row: int | None,
        path: list[int] | None,
        column: int | None,
        exact: bool,
        everything: bool,
    ) -> ViewExpandAllReply | ViewExpandReply:
        if not isinstance(view, _QTreeView):
            raise ValueError("expand/collapse needs a tree view")

        if everything:
            view.expandAll() if action == "expand" else view.collapseAll()
            _QApplication.processEvents()

            return {"ok": True, "all": True}

        targets = self._targets(model, text, texts, row, path, column, exact)

        for index in targets:
            if action == "expand":
                view.expand(index)
            else:
                view.collapse(index)

        _QApplication.processEvents()

        return {
            "ok": True,
            "rows": [
                {"path": self._row_path(i), "expanded": bool(view.isExpanded(i))} for i in targets
            ],
        }

    def _edit(
        self, model: _Model, targets: list[_Index], value: object, column: int | None
    ) -> ViewEditReply:
        if value is None:
            raise ValueError("edit needs value")

        index = targets[0]

        if not (model.flags(index) & _Qt.ItemFlag.ItemIsEditable):
            raise ValueError("Cell is not editable")

        old = index.data(_Qt.ItemDataRole.EditRole)

        if not model.setData(index, value, _Qt.ItemDataRole.EditRole):
            raise ValueError("Model rejected the value")

        _QApplication.processEvents()

        return {
            "ok": True,
            "path": self._row_path(index),
            "column": index.column(),
            "old": _plain(old),
            "new": _plain(index.data(_Qt.ItemDataRole.EditRole)),
        }

    def _sort(
        self, view: _QAbstractItemView, model: _Model, column: int, order: str
    ) -> ViewSortReply:
        if order not in ("asc", "desc"):
            raise ValueError("order must be asc or desc")

        qt_order = _Qt.SortOrder.AscendingOrder if order == "asc" else _Qt.SortOrder.DescendingOrder

        if column < 0 or column >= _column_count(model, _QModelIndex()):
            raise ValueError(f"column {column} out of range")

        if isinstance(view, (_QTreeView, _QTableView)):
            view.sortByColumn(column, qt_order)
        else:
            model.sort(column, qt_order)

        _QApplication.processEvents()
        first = [
            _plain(model.index(r, column).data(_Qt.ItemDataRole.DisplayRole))
            for r in range(min(5, model.rowCount(_QModelIndex())))
        ]

        return {"ok": True, "column": column, "order": order, "first_values": first}


def _plain(value: object) -> JSON:
    # PyQt wraps a Python model's ``data()``/``headerData()`` result in ``QVariant`` when it is read
    # without going through Qt (a QVariant is a PyQt-only compatibility type; PySide returns the
    # value itself). Unwrap it so the text is readable.
    if type(value).__name__ == "QVariant" and hasattr(value, "value"):
        unwrap = getattr(value, "value", None)

        if callable(unwrap):
            value = unwrap()

    if isinstance(value, (bool, int, float, str)) or value is None:
        return value

    return str(value)


def _column_count(model: _Model, parent: _Index | None = None) -> int:
    """``model.columnCount()``, safe for QAbstractListModel subclasses.

    In those (e.g. QListWidget's model) PySide6 treats the always-1 ``columnCount`` override as
    """
    try:
        return int(model.columnCount(parent if parent is not None else _QModelIndex()))
    except TypeError:
        return 1


def _require_model(view: QtWidgets.QAbstractItemView) -> QtCore.QAbstractItemModel:
    """Return the view's model, rejecting a view without one."""
    model = view.model()

    if model is None:
        raise ValueError("View has no model")

    return model


def _row_cells(
    index: QtCore.QModelIndex, model: QtCore.QAbstractItemModel
) -> list[int | float | Sequence[JSON] | Mapping[str, JSON] | None]:
    """Read the display values of one row."""
    parent = index.parent()
    columns = _column_count(model, parent)

    return [
        _plain(model.index(index.row(), c, parent).data(_Qt.ItemDataRole.DisplayRole))
        for c in range(columns)
    ]


def _wanted_texts(text: str | None, texts: list[str] | None) -> list[str]:
    """Return the row texts to address."""
    wanted = list(texts or ([text] if text is not None else []))

    if not wanted:
        raise ValueError("Address a row with text, texts, row or path")

    return wanted


def _require_live_model(view: QtWidgets.QAbstractItemView) -> QtCore.QAbstractItemModel:
    """Return the view's model, rejecting a view without one."""
    model = optional(view.model())

    if model is None:
        raise ValueError("View has no model")

    return model


def _require_selection_model(view: QtWidgets.QAbstractItemView) -> QtCore.QItemSelectionModel:
    """Return the view's selection model."""
    sel = optional(view.selectionModel())

    if sel is None:
        raise ValueError("View has no selection model")

    return sel


def _apply_selection(
    mode: str, targets: list[QtCore.QModelIndex], view: QtWidgets.QAbstractItemView
) -> QtCore.QItemSelectionModel:
    """Select the target rows according to the mode."""
    sel = _require_selection_model(view)

    flags = {
        "replace": _QItemSelectionModel.SelectionFlag.ClearAndSelect,
        "add": _QItemSelectionModel.SelectionFlag.Select,
        "toggle": _QItemSelectionModel.SelectionFlag.Toggle,
    }[mode]
    rows = _QItemSelectionModel.SelectionFlag.Rows

    for n, index in enumerate(targets):
        # Multi-target replace: only the first clears.
        use = (
            flags
            if n == 0
            else _QItemSelectionModel.SelectionFlag.Toggle
            if mode == "toggle"
            else _QItemSelectionModel.SelectionFlag.Select
        )

        if view.selectionMode() == _QAbstractItemView.SelectionMode.NoSelection:
            raise ValueError("View selection mode is NoSelection")

        sel.select(index, use | rows)

    return sel
