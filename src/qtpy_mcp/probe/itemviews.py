"""Item views (list, table, tree): find rows, select, expand, edit, sort, read model data."""

from __future__ import annotations

from typing import Any

from qtpy_mcp.probe import _quick_input, _quick_widgets
from qtpy_mcp.probe._qt import QtCore, QtWidgets, scoped
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.types import JSON, JsonObject

QApplication = QtWidgets.QApplication
QAbstractItemView = QtWidgets.QAbstractItemView
QModelIndex = QtCore.QModelIndex
Qt = scoped(QtCore.Qt)
QItemSelectionModel = scoped(QtCore.QItemSelectionModel)

DEFAULT_LIMIT = 100
MAX_SCAN = 20000


def _plain(value: object) -> JSON:
    if isinstance(value, (bool, int, float, str)) or value is None:
        return value
    return str(value)


def _column_count(
    model: QtCore.QAbstractItemModel, parent: QtCore.QModelIndex | None = None
) -> int:
    """``model.columnCount()``, safe for QAbstractListModel subclasses (e.g. QListWidget's
    model), where PySide6 treats the always-1 ``columnCount`` override as private."""
    try:
        return int(model.columnCount(parent if parent is not None else QModelIndex()))
    except TypeError:
        return 1


class ItemViewActions:
    """One entry point, ``item_view``, with an ``action`` option, for any QAbstractItemView."""

    def __init__(self, registry: RefRegistry) -> None:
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
        value: Any = None,
        mode: str = "replace",
        order: str = "asc",
        limit: int = DEFAULT_LIMIT,
        all: bool = False,  # noqa: A002
    ) -> dict[str, Any]:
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
        model = view.model()
        if model is None:
            raise ValueError("View has no model")

        if action == "count":
            return self._count(model)
        if action == "read":
            return self._read(model, limit)
        if action == "find":
            if text is None:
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

    def _view(self, ref: str) -> Any:
        obj = self._registry.resolve_or_raise(ref)
        if not isinstance(obj, QAbstractItemView):
            raise ValueError(f"Ref {ref} ({type(obj).__name__}) is not an item view")
        return obj

    @staticmethod
    def _children(
        model: QtCore.QAbstractItemModel, parent: QtCore.QModelIndex
    ) -> list[QtCore.QModelIndex]:
        if hasattr(model, "canFetchMore") and model.canFetchMore(parent):
            model.fetchMore(parent)
        return [model.index(r, 0, parent) for r in range(model.rowCount(parent))]

    def _walk(self, model: QtCore.QAbstractItemModel) -> list[QtCore.QModelIndex]:
        """Every row (column-0 index), depth first."""
        out: list[QtCore.QModelIndex] = []
        stack = list(reversed(self._children(model, QModelIndex())))
        while stack and len(out) < MAX_SCAN:
            index = stack.pop()
            out.append(index)
            stack.extend(reversed(self._children(model, index)))
        return out

    @staticmethod
    def _row_path(index: QtCore.QModelIndex) -> list[int]:
        rows: list[int] = []
        while index.isValid():
            rows.append(index.row())
            index = index.parent()
        return rows[::-1]

    def _describe(self, model: QtCore.QAbstractItemModel, index: QtCore.QModelIndex) -> JsonObject:
        parent = index.parent()
        columns = _column_count(model, parent)
        cells = [
            _plain(model.data(model.index(index.row(), c, parent), Qt.ItemDataRole.DisplayRole))
            for c in range(columns)
        ]
        return {"path": self._row_path(index), "cells": cells, "text": cells[0] if cells else None}

    def _index_at(self, model: QtCore.QAbstractItemModel, path: list[int], column: int = 0) -> Any:
        parent = QModelIndex()
        for depth, r in enumerate(path):
            if r < 0 or r >= model.rowCount(parent):
                raise ValueError(f"Row {r} out of range at depth {depth} (path {path})")
            index = model.index(r, column if depth == len(path) - 1 else 0, parent)
            parent = index
        return parent

    def _find(
        self, model: QtCore.QAbstractItemModel, text: str, exact: bool, column: int | None
    ) -> list[QtCore.QModelIndex]:
        wanted = text.casefold()
        hits: list[QtCore.QModelIndex] = []
        for index in self._walk(model):
            parent = index.parent()
            columns = [column] if column is not None else range(_column_count(model, parent))
            for c in columns:
                cell = model.data(model.index(index.row(), c, parent), Qt.ItemDataRole.DisplayRole)
                label = "" if cell is None else str(cell).casefold()
                if (label == wanted) if exact else (wanted in label):
                    hits.append(index)
                    break
        return hits

    def _targets(
        self,
        model: QtCore.QAbstractItemModel,
        text: str | None,
        texts: list[str] | None,
        row: int | None,
        path: list[int] | None,
        column: int | None,
        exact: bool,
    ) -> list[QtCore.QModelIndex]:
        col = column or 0
        if path is not None:
            return [self._index_at(model, list(path), col)]
        if row is not None:
            return [self._index_at(model, [row], col)]
        wanted = list(texts or ([text] if text is not None else []))
        if not wanted:
            raise ValueError("Address a row with text, texts, row or path")
        out: list[QtCore.QModelIndex] = []
        for item in wanted:
            hits = self._find(model, item, exact, column)
            if not hits:
                raise ValueError(f"No row matching {item!r}")
            out.append(hits[0])
        return out

    # ----------------------------------------------------------------- actions

    def _count(self, model: QtCore.QAbstractItemModel) -> JsonObject:
        total = len(self._walk(model))
        return {
            "rows": model.rowCount(QModelIndex()),
            "total_rows": total,
            "columns": _column_count(model, QModelIndex()),
        }

    def _read(self, model: QtCore.QAbstractItemModel, limit: int) -> JsonObject:
        columns = _column_count(model, QModelIndex())
        headers = [
            _plain(model.headerData(c, Qt.Orientation.Horizontal, Qt.ItemDataRole.DisplayRole))
            for c in range(columns)
        ]
        rows = self._walk(model)
        return {
            "headers": headers,
            "total_rows": len(rows),
            "truncated": len(rows) > limit,
            "rows": [self._describe(model, i) for i in rows[:limit]],
        }

    def _selected(self, view: QtWidgets.QAbstractItemView) -> JsonObject:
        model = view.model()
        sel: QtCore.QItemSelectionModel | None = view.selectionModel()
        seen: list[QtCore.QModelIndex] = []
        keys: set[tuple[int, ...]] = set()
        for index in sel.selectedIndexes() if sel is not None else []:
            first = model.index(index.row(), 0, index.parent())
            key = tuple(self._row_path(first))
            if key not in keys:
                keys.add(key)
                seen.append(first)
        current = view.currentIndex()
        return {
            "count": len(seen),
            "rows": [self._describe(model, i) for i in seen],
            "current": self._row_path(current) if current.isValid() else None,
        }

    def _select(
        self, view: QtWidgets.QAbstractItemView, targets: list[QtCore.QModelIndex], mode: str
    ) -> JsonObject:
        if mode not in ("replace", "add", "toggle"):
            raise ValueError("mode must be replace, add or toggle")
        sel = view.selectionModel()
        flags = {
            "replace": QItemSelectionModel.SelectionFlag.ClearAndSelect,
            "add": QItemSelectionModel.SelectionFlag.Select,
            "toggle": QItemSelectionModel.SelectionFlag.Toggle,
        }[mode]
        rows = QItemSelectionModel.SelectionFlag.Rows
        for n, index in enumerate(targets):
            # Multi-target replace: only the first clears.
            use = (
                flags
                if n == 0
                else QItemSelectionModel.SelectionFlag.Toggle
                if mode == "toggle"
                else QItemSelectionModel.SelectionFlag.Select
            )
            if view.selectionMode() == QAbstractItemView.SelectionMode.NoSelection:
                raise ValueError("View selection mode is NoSelection")
            sel.select(index, use | rows)
        sel.setCurrentIndex(targets[-1], QItemSelectionModel.SelectionFlag.NoUpdate)
        view.scrollTo(targets[-1])
        QApplication.processEvents()
        return self._selected(view)

    def _expand(
        self,
        view: QtWidgets.QAbstractItemView,
        model: QtCore.QAbstractItemModel,
        action: str,
        text: str | None,
        texts: list[str] | None,
        row: int | None,
        path: list[int] | None,
        column: int | None,
        exact: bool,
        everything: bool,
    ) -> JsonObject:
        if not isinstance(view, QtWidgets.QTreeView):
            raise ValueError("expand/collapse needs a tree view")
        if everything:
            view.expandAll() if action == "expand" else view.collapseAll()
            QApplication.processEvents()
            return {"ok": True, "all": True}
        targets = self._targets(model, text, texts, row, path, column, exact)
        for index in targets:
            if action == "expand":
                view.expand(index)
            else:
                view.collapse(index)
        QApplication.processEvents()
        return {
            "ok": True,
            "rows": [
                {"path": self._row_path(i), "expanded": bool(view.isExpanded(i))} for i in targets
            ],
        }

    def _edit(
        self,
        model: QtCore.QAbstractItemModel,
        targets: list[QtCore.QModelIndex],
        value: Any,
        column: int | None,
    ) -> JsonObject:
        if value is None:
            raise ValueError("edit needs value")
        index = targets[0]
        if not (model.flags(index) & Qt.ItemFlag.ItemIsEditable):
            raise ValueError("Cell is not editable")
        old = model.data(index, Qt.ItemDataRole.EditRole)
        if not model.setData(index, value, Qt.ItemDataRole.EditRole):
            raise ValueError("Model rejected the value")
        QApplication.processEvents()
        return {
            "ok": True,
            "path": self._row_path(index),
            "column": index.column(),
            "old": _plain(old),
            "new": _plain(model.data(index, Qt.ItemDataRole.EditRole)),
        }

    def _sort(
        self,
        view: QtWidgets.QAbstractItemView,
        model: QtCore.QAbstractItemModel,
        column: int,
        order: str,
    ) -> JsonObject:
        if order not in ("asc", "desc"):
            raise ValueError("order must be asc or desc")
        qt_order = Qt.SortOrder.AscendingOrder if order == "asc" else Qt.SortOrder.DescendingOrder
        if column < 0 or column >= _column_count(model, QModelIndex()):
            raise ValueError(f"column {column} out of range")
        if hasattr(view, "sortByColumn"):
            view.sortByColumn(column, qt_order)
        else:
            model.sort(column, qt_order)
        QApplication.processEvents()
        first = [
            _plain(model.data(model.index(r, column), Qt.ItemDataRole.DisplayRole))
            for r in range(min(5, model.rowCount(QModelIndex())))
        ]
        return {"ok": True, "column": column, "order": order, "first_values": first}
