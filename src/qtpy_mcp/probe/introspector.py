"""QObject tree traversal, property reading, and snapshot generation."""

from __future__ import annotations

import logging
import time
from collections import deque
from dataclasses import dataclass
from typing import Literal

from qtpy_mcp.json_types import JsonObject, to_int
from qtpy_mcp.probe import _quick, _quick_widgets
from qtpy_mcp.probe._limits import Budget
from qtpy_mcp.probe._qt import (
    QT_BINDING,
    QtCore,
    QtWidgets,
    active_modal_widget,
    active_popup_widget,
    running_app,
    top_level_widgets,
)
from qtpy_mcp.probe._quick_protocols import QtObjectLike, QuickItemLike, SceneObject
from qtpy_mcp.probe.redaction import REDACTED, TEXT_PROPS, is_secret, redact_text
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.spatial import add_rect_fields, item_is_internal, window_rect
from qtpy_mcp.reply_types import (
    ActivePopupReply,
    ChildRef,
    FindWidgetReply,
    FoundWidget,
    ListedWindow,
    ListWindowsReply,
    MenuEntry,
    MenuItemsReply,
    ObjectTreeReply,
    PopupSummary,
    SnapshotReply,
    TreeItemInfo,
    WidgetDetailsReply,
)

logger = logging.getLogger(__name__)

_QObject = QtCore.QObject
_QApplication = QtWidgets.QApplication
_QWidget = QtWidgets.QWidget

# Properties already shown in the snapshot header line
_SKIP_PROPS = {"objectName", "visible", "enabled", "geometry"}

_MAX_PROPERTY_LENGTH = 500

# PySide2 (Houdini) deletes the C++ items of a QML scene when the wrappers a find walked are
# freed right away: later calls fail with "already deleted". The walked wrappers of the last few
# finds are kept there. PySide6 behaves the opposite way (a kept wrapper is handed back for a
# new object at the same address, with the wrong type), so nothing is kept for other bindings.
_KEEP_FIND_WALKS = QT_BINDING == "PySide2"
_RECENT_FIND_WALKS: deque[list[object]] = deque(maxlen=64)

_WINDOW_RETRY_DELAY_SEC = 0.05

#: The last line of a snapshot that stopped at its time budget.
_TRUNCATED_NOTE = "[snapshot stopped at its time budget; the rest of the scene is not shown]"


_SIZE_POLICIES = (
    "Fixed",
    "Minimum",
    "Maximum",
    "Preferred",
    "Expanding",
    "MinimumExpanding",
    "Ignored",
)


#: Deepest tree the recursive snapshot and object-tree walks descend into. Python's recursion
#: limit is 1000 frames, shared with the host (a DCC's own stack is already deep) and a QML tree
#: can nest items hundreds of levels, so a larger ``max_depth`` is cut here, with a note in the
#: output, instead of failing the call with a RecursionError.
_MAX_WALK_DEPTH = 300


@dataclass
class _Step:
    """One entry of an iterative tree walk: a node still to list, or a line to print later."""

    kind: Literal["widget", "item", "line"]
    #: The widget, QML item or QObject to list (``None`` for a line).
    target: object
    depth: int
    #: For ``kind == "line"``: the text to add once everything above it has been listed.
    text: str = ""


class Introspector:
    """Walks QObject trees and reads widget properties."""

    def __init__(self, registry: RefRegistry) -> None:
        """Report refs through the given registry."""
        self._registry = registry

    def snapshot(
        self,
        max_depth: int = 10,
        root_ref: str | None = None,
        skip_hidden: bool = False,
    ) -> SnapshotReply:
        """Build widget tree snapshot from all top-level windows."""
        app = running_app()

        if app is None:
            return {"tree": "(no QApplication)", "widget_count": 0, "generation": 0}

        if root_ref:
            # Subtree snapshot: don't clear registry
            root = self._registry.resolve_or_raise(root_ref)
            lines: list[str] = []
            budget = Budget()
            max_depth = _limit_depth(max_depth, lines)

            if isinstance(root, _QWidget):
                count = self._walk_widget(root, 0, max_depth, lines, skip_hidden, budget)
            elif _quick.is_item(root) or _quick.is_window(root):
                count = self._walk_quick_root(root, 0, max_depth, lines, skip_hidden, budget)
            else:
                raise ValueError(f"Ref {root_ref} is not a QWidget or QML item/window")

            return self._snapshot_reply(lines, count, budget)

        self._registry.clear()
        lines = []
        budget = Budget()
        max_depth = _limit_depth(max_depth, lines)
        count = 0

        windows = _visible_top_level_widgets(app)

        # Issue #1: retry once if no visible windows during transition
        if not windows and not any(w.isVisible() for w in _quick.quick_windows()):
            app.processEvents()
            time.sleep(_WINDOW_RETRY_DELAY_SEC)
            app.processEvents()
            windows = _visible_top_level_widgets(app)

        for window in windows:
            count += self._walk_widget(window, 0, max_depth, lines, skip_hidden, budget)

        for qwin in _quick.quick_windows():
            if qwin.isVisible():
                count += self._walk_quick_root(qwin, 0, max_depth, lines, skip_hidden, budget)

        # Issue #8: include active popup if not already in top-level widgets
        popup = active_popup_widget(app)

        if popup and popup.isVisible() and popup not in list(top_level_widgets(app)):
            count += self._walk_widget(popup, 0, max_depth, lines, skip_hidden, budget)

        return self._snapshot_reply(lines, count, budget)

    def _snapshot_reply(self, lines: list[str], count: int, budget: Budget) -> SnapshotReply:
        """The reply for a finished walk; a walk cut by its time budget says so in the tree."""
        if budget.truncated:
            lines.append(_TRUNCATED_NOTE)

        reply: SnapshotReply = {
            "tree": "\n".join(lines),
            "widget_count": count,
            "generation": self._registry.generation,
        }

        if budget.truncated:
            reply["truncated"] = True

        return reply

    def widget_details(self, ref: str) -> WidgetDetailsReply:
        """Get detailed properties of a specific widget."""
        obj = self._registry.resolve_or_raise(ref)

        if _quick.is_item(obj) or (_quick.is_window(obj) and not isinstance(obj, _QWidget)):
            return self._item_details(obj)

        result = _full_details(obj)

        # Tree widget items
        QTreeWidget = QtWidgets.QTreeWidget

        if isinstance(obj, QTreeWidget):
            result["items"] = _read_tree_widget_items(obj, self._registry)

        return result

    def _item_details(self, obj: QtObjectLike) -> WidgetDetailsReply:
        """Details of a QML item or Quick/plain QWindow."""
        reg = self._registry
        result: WidgetDetailsReply = {"objectName": obj.objectName(), "kind": "item"}

        if _quick.is_item(obj):
            result["class"] = _quick.item_class_name(obj)
            result["class_chain"] = _quick.class_chain(obj)
            result["id"] = _quick.item_id(obj)
            result["geometry"] = _quick.item_geometry(obj)
            result["visible"] = _quick.effective_visible(obj)
            result["enabled"] = obj.isEnabled()
            result["opacity"] = obj.opacity()
            result["z"] = obj.z()
            result["clip"] = bool(obj.clip())
            add_rect_fields(obj, result)
            result["declared_properties"] = _quick.declared_properties(obj)
            popup = _quick.popup_object(obj)

            if popup is not None:
                result["popup"] = {
                    "ref": reg.register(popup, prefix="q"),
                    "objectName": popup.objectName(),
                    "opened": bool(popup.property("opened")),
                    "modal": bool(popup.property("modal")),
                }

            window = _quick.window_of(obj)

            if window is not None:
                result["window"] = {
                    "ref": reg.register(window, prefix="q"),
                    "title": window.title(),
                }

            hosting = _quick.quick_widget_for(obj)

            if hosting is not None:
                result["quick_widget"] = reg.register(hosting, prefix="w")

            chain = _parent_item_chain(obj)

            result["parent_chain"] = chain
            children: list[ChildRef] = [
                {"ref": reg.register(c, prefix="q"), "class": _quick.item_class_name(c)}
                for c in _quick.child_items(obj)
                if not item_is_internal(c, obj) or c.objectName()
            ]
            del children[100:]
            result["children"] = children
        else:
            qwin = _quick.as_qwindow(obj)
            result["class"] = type(obj).__name__
            result["geometry"] = {
                "x": qwin.x(),
                "y": qwin.y(),
                "width": qwin.width(),
                "height": qwin.height(),
            }
            result["visible"] = qwin.isVisible()
            result["title"] = qwin.title()
            root = _quick.root_item(obj)

            if root is not None:
                result["root_item"] = reg.register(root, prefix="q")

        result["properties"] = _read_properties(obj)
        result["signals"] = [str(s["signature"]) for s in _quick.list_signals(obj)]
        result["methods"] = [str(m["signature"]) for m in _quick.list_methods(obj)]

        return result

    def find_widget(
        self,
        pattern: str = "",
        class_name: str = "",
        object_name: str = "",
        text: str = "",
        root_ref: str | None = None,
        visible_only: bool = True,
        max_results: int = 20,
    ) -> FindWidgetReply:
        """Search the widget tree for widgets matching criteria.

        At least one of pattern, class_name, object_name, or text must be set.
        Returns refs registered in the current registry (no clear performed).

        Filter semantics:
            class_name  — exact match on ``type(widget).__name__`` (case-insensitive).
                          Use the full class name, e.g. "QPushButton" or "ControlWidget".
            object_name — case-insensitive substring match on ``widget.objectName()``.
            text        — case-insensitive substring match on widget text/label content.
            pattern     — case-insensitive substring matched against class name, objectName,
                          OR text (OR logic across fields; AND with other explicit filters).
        """
        if not (pattern or class_name or object_name or text):
            raise ValueError("At least one of pattern, class_name, object_name, or text required")

        app = running_app()

        if app is None:
            return {"widgets": [], "count": 0}

        # A QQuickItem cannot be a QWidget.  Apart from avoiding work for this common query,
        # this prevents PySide2 from asking QGuiApplication for stale QQuickWindow wrappers
        # after a hosted scene has closed (that binding can segfault while wrapping one).
        include_quick = class_name.casefold() != "qwidget"

        if root_ref:
            root: object = self._registry.resolve_or_raise(root_ref)

            if _quick.is_window(root) and not isinstance(root, _QWidget):
                root = _quick.content_item(root)

            if isinstance(root, _QWidget) or _quick.is_item(root):
                search_roots: list[SceneObject] = [root]
            else:
                raise ValueError(f"Ref {root_ref} is not a QWidget or QML item")
        elif visible_only:
            search_roots = [
                *_visible_top_level_widgets(app),
            ]

            if include_quick:
                search_roots.extend(
                    [
                        *self._visible_quick_roots(),
                        # Popups sit beside the root item, so a hosted scene's tree walk
                        # misses them.
                        *_quick.popup_items(visible_only=True),
                    ]
                )
        else:
            search_roots = [*top_level_widgets(app)]

            if include_quick:
                search_roots.extend(
                    [*_quick.content_roots(), *_quick.popup_items(visible_only=False)]
                )

        pattern_lower = pattern.lower()
        class_lower = class_name.lower()
        object_lower = object_name.lower()
        text_lower = text.lower()

        matches: list[FoundWidget] = []
        # A QQuickWidget's items are reached through the widget tree and again through the Quick
        # roots; visit every object once so each match is listed once. The dict also keeps each
        # wrapper alive: ``id()`` of a freed wrapper is reused by the next one, which would make
        # a different object look visited.
        visited: dict[int, SceneObject] = {}

        def _visit(widget: SceneObject) -> list[SceneObject]:
            """Match ``widget`` and return the objects below it still to visit, in order.

            The walk is iterative (see below): a QML tree can nest deeper than Python's
            recursion limit, and a recursive walk made every find fail with a RecursionError.
            """
            if len(matches) >= max_results or id(widget) in visited:
                return []

            visited[id(widget)] = widget
            qitem = widget if _quick.is_item(widget) else None

            if qitem is not None and not _quick.is_alive(qitem):
                return []  # QML destroyed it (a closed popup's content) since it was listed

            if visible_only and not (
                _quick.effective_visible(qitem) if qitem is not None else widget.isVisible()
            ):
                return []

            w_class = _quick.item_class_name(qitem) if qitem is not None else type(widget).__name__
            w_name = widget.objectName()
            w_text = (_quick.item_text(qitem) if qitem is not None else _safe_text(widget)) or ""
            w_id = ""

            if qitem is not None:
                popup = _quick.popup_object(qitem)
                w_id = _quick.item_id(qitem)
                w_name = w_name or (popup.objectName() if popup is not None else "") or w_id

            # All explicit filters must match (AND logic)
            ok = True

            if class_name and not (
                _quick.class_matches(qitem, class_name)
                if qitem is not None
                else w_class.lower() == class_lower
            ):
                ok = False

            if ok and object_name and object_lower not in w_name.lower():
                ok = False

            if ok and text and text_lower not in w_text.lower():
                ok = False

            if (
                ok
                and pattern
                and not (
                    pattern_lower in w_class.lower()
                    or pattern_lower in w_name.lower()
                    or pattern_lower in w_text.lower()
                )
            ):
                ok = False

            if ok and qitem is not None:
                ref = self._registry.register(qitem, prefix="q")
                item_match: FoundWidget = {
                    "ref": ref,
                    "kind": "item",
                    "class": w_class,
                    "objectName": w_name,
                    "id": w_id,
                    "text": w_text or None,
                    "geometry": _quick.item_geometry(qitem),
                    "visible": _quick.effective_visible(qitem),
                    "enabled": qitem.isEnabled(),
                }
                add_rect_fields(qitem, item_match)
                matches.append(item_match)
            elif ok and isinstance(widget, _QWidget):
                ref = self._registry.register(widget, prefix="w")
                g = widget.geometry()
                widget_match: FoundWidget = {
                    "ref": ref,
                    "class": w_class,
                    "objectName": w_name,
                    "text": w_text or None,
                    "geometry": {"x": g.x(), "y": g.y(), "width": g.width(), "height": g.height()},
                    "visible": widget.isVisible(),
                    "enabled": widget.isEnabled(),
                }
                add_rect_fields(widget, widget_match)
                matches.append(widget_match)

            below: list[SceneObject] = []

            if qitem is not None:
                below.extend(_quick.child_items(qitem))

                return below

            below.extend(c for c in widget.children() if isinstance(c, _QWidget))

            if isinstance(widget, _QWidget) and _quick.is_quick_widget(widget):
                hosted = _quick.content_item(widget)

                if hosted is not None:
                    below.append(hosted)

            return below

        # Depth first, parents before children, siblings in order: the stack holds the objects
        # still to visit, the next one on top.
        budget = Budget()
        pending: list[SceneObject] = list(reversed(search_roots))

        while pending and len(matches) < max_results and not budget.spent():
            pending.extend(reversed(_visit(pending.pop())))

        # ``_visit`` refers to ``visited`` through its closure, a reference cycle that keeps it
        # (and so every wrapper it touched) for the cyclic garbage collector. Collected in
        # arbitrary order, a parent wrapper can go before its children's and PySide then deletes
        # the C++ children: a QML popup's content vanished from the scene this way. Release the
        # wrappers here instead, in the order they were visited (parents first; the reverse
        # order broke PySide2 in Houdini).
        if _KEEP_FIND_WALKS:
            _RECENT_FIND_WALKS.append([*visited.values()])

        visited.clear()
        reply: FindWidgetReply = {"widgets": matches, "count": len(matches)}

        if budget.truncated:
            reply["truncated"] = True

        return reply

    @staticmethod
    def _visible_quick_roots() -> list[QuickItemLike]:
        """Content items of visible Quick windows that are not hosted by a QQuickWidget."""
        return [
            r for r in _quick.content_roots(visible_only=True) if _quick.quick_widget_for(r) is None
        ]

    def _window_entries(
        self, skip_hidden: bool, widgets: list[QtWidgets.QWidget]
    ) -> list[ListedWindow]:
        """Describe each widget window, then each Quick window."""
        windows: list[ListedWindow] = []

        for w in widgets:
            try:
                windows.append(
                    {
                        "class": type(w).__name__,
                        "objectName": w.objectName(),
                        "size": f"{w.width()}x{w.height()}",
                        "visible": w.isVisible(),
                    }
                )
            except RuntimeError:
                continue  # C++ object deleted

        for qwin in _quick.quick_windows():
            if skip_hidden and not qwin.isVisible():
                continue

            windows.append(
                {
                    "class": type(qwin).__name__,
                    "objectName": qwin.objectName(),
                    "title": qwin.title(),
                    "size": f"{qwin.width()}x{qwin.height()}",
                    "visible": qwin.isVisible(),
                    "kind": "quick_window",
                    "ref": self._registry.register(qwin, prefix="q"),
                }
            )

        return windows

    def _listed_windows(
        self, skip_hidden: bool, widgets: list[QtWidgets.QWidget]
    ) -> list[ListedWindow]:
        """Describe the given widgets and every Quick window."""
        if skip_hidden:
            widgets = [w for w in widgets if w.isVisible()]

        return self._window_entries(skip_hidden, widgets)

    def _describe_windows(
        self, app: QtWidgets.QApplication, skip_hidden: bool
    ) -> list[ListedWindow]:
        """Describe the top-level widget windows."""
        widgets = top_level_widgets(app)

        return self._listed_windows(skip_hidden, widgets)

    def list_windows(self, skip_hidden: bool = True) -> ListWindowsReply:
        """List all top-level windows."""
        app = running_app()

        if app is None:
            return {"windows": []}

        windows = self._describe_windows(app, skip_hidden)

        return {"windows": windows}

    def object_tree(self, root_ref: str | None = None, max_depth: int = 10) -> ObjectTreeReply:
        """Get the full QObject tree (not just visible widgets)."""
        if root_ref:
            # Issue #2: resolve FIRST, then walk WITHOUT clearing
            root = _quick.as_qobject(self._registry.resolve_or_raise(root_ref))
            lines: list[str] = []
            max_depth = _limit_depth(max_depth, lines)
            count = self._walk_object(root, 0, max_depth, lines)

            return {"tree": "\n".join(lines), "count": count}

        # From QApplication: walk top-level widgets (they aren't QApplication children)
        app = running_app()

        if app is None:
            return {"tree": "(no QApplication)", "count": 0}

        self._registry.clear()
        lines = []
        max_depth = _limit_depth(max_depth, lines)
        ref = self._registry.register(app, prefix="w")
        lines.append(f"- QApplication [ref={ref}]")
        count = 1

        for widget in top_level_widgets(app):
            try:
                if isinstance(widget, _QWidget):
                    count += self._walk_object(widget, 1, max_depth, lines)
            except RuntimeError:
                continue

        for qwin in _quick.quick_windows():
            count += self._walk_object(_quick.as_qobject(qwin), 1, max_depth, lines)

        return {"tree": "\n".join(lines), "count": count}

    def _qml_popup_summaries(self) -> list[PopupSummary]:
        """Describe the open QML popups."""
        popups: list[PopupSummary] = []

        for item in _quick.popup_items():
            owner = _quick.popup_object(item)
            popups.append(
                {
                    "ref": self._registry.register(item, prefix="q"),
                    "class": "Popup",
                    "objectName": owner.objectName() if owner is not None else "",
                    "modal": bool(owner.property("modal")) if owner is not None else False,
                    "size": _quick.size_text(item),
                }
            )

        return popups

    def _with_qml_popups(self, app: QtWidgets.QApplication) -> ActivePopupReply:
        """Merge the QML popups into the popup reply."""
        result = _popup_and_modal(app)

        popups = self._qml_popup_summaries()

        result["qml_popups"] = popups

        if result["popup"] is None and popups:
            result["popup"] = popups[0]

        if result["modal"] is None:
            modal_popups = [p for p in popups if p["modal"]]

            if modal_popups:
                result["modal"] = modal_popups[0]

        return result

    def active_popup(self) -> ActivePopupReply:
        """Check for active popup/modal widgets."""
        app = running_app()

        if app is None:
            return {"popup": None, "modal": None}

        return self._with_qml_popups(app)

    def menu_items(self, ref: str) -> MenuItemsReply:
        """Enumerate actions in a QMenu."""
        QMenu = QtWidgets.QMenu

        obj = self._registry.resolve_or_raise(ref)

        if _quick_widgets.is_menu(obj) or (
            _quick.is_item(obj) and "PopupItem" in _quick.type_chain(obj)
        ):
            menu = obj.parent() if _quick.is_item(obj) else obj

            if menu is None:
                raise ValueError(f"Ref {ref} has no menu parent")

            return {"actions": _quick_widgets.menu_entries(menu), "qml": True}

        if not isinstance(obj, QMenu):
            raise ValueError(f"Ref {ref} ({type(obj).__name__}) is not a QMenu")

        actions: list[MenuEntry] = []

        for action in obj.actions():
            info: MenuEntry = {
                "text": action.text(),
                "enabled": action.isEnabled(),
                "separator": action.isSeparator(),
            }

            if action.isCheckable():
                info["checked"] = action.isChecked()

            actions.append(info)

        return {"actions": actions}

    def _walk_widget(
        self,
        widget: _QWidget,
        depth: int,
        max_depth: int,
        lines: list[str],
        skip_hidden: bool = False,
        budget: Budget | None = None,
    ) -> int:
        """Walk the widget tree under ``widget``, building snapshot lines."""
        return self._walk([_Step("widget", widget, depth)], max_depth, lines, skip_hidden, budget)

    def _walk(
        self,
        roots: list[_Step],
        max_depth: int,
        lines: list[str],
        skip_hidden: bool,
        budget: Budget | None,
    ) -> int:
        """Snapshot lines for the trees under ``roots``; returns how many nodes were listed.

        Iterative, depth first, parents before children, siblings in order: a tree can nest
        deeper than Python's recursion limit allows, and a call made from a deep host stack has
        far fewer frames than the limit. Stops, with ``budget.truncated`` set, when the time
        budget is spent.
        """
        count = 0
        pending = list(reversed(roots))

        while pending:
            step = pending.pop()

            if step.kind == "line":
                lines.append(step.text)

                continue

            if budget and budget.spent():
                break

            if step.kind == "widget":
                counted, below = self._widget_step(step, max_depth, lines, skip_hidden)
            else:
                counted, below = self._item_step(step, max_depth, lines, skip_hidden)

            count += counted
            pending.extend(reversed(below))

        return count

    def _widget_line_parts(self, depth: int, widget: QtWidgets.QWidget) -> list[str]:
        """Start a widget's snapshot line with its class, name, ref and text."""
        ref = self._registry.register(widget, prefix="w")

        return _with_ref_parts(depth, ref, widget)

    def _widget_step(
        self, step: _Step, max_depth: int, lines: list[str], skip_hidden: bool
    ) -> tuple[int, list[_Step]]:
        """Add the line(s) of one widget. Returns ``(1 if listed, the steps below it)``."""
        widget = step.target
        depth = step.depth

        if depth > max_depth or not isinstance(widget, _QWidget):
            return 0, []

        parts = self._widget_line_parts(depth, widget)

        g = widget.geometry()
        parts.append(f"[{g.width()}x{g.height()}]")
        wr = window_rect(widget)
        parts.append(f"@{wr[0]},{wr[1]}")

        hidden = not widget.isVisible()

        if hidden:
            parts.append("[hidden]")

        if not widget.isEnabled():
            parts.append("[disabled]")

        # Issue #10: checked state
        checker = widget.isChecked if hasattr(widget, "isChecked") else None

        if checker is not None and callable(checker):
            try:
                if checker():
                    parts.append("[checked]")
            except (RuntimeError, TypeError):
                checker = None

        # Tab labels for QTabWidget / QTabBar
        QTabWidget = QtWidgets.QTabWidget
        QTabBar = QtWidgets.QTabBar

        if isinstance(widget, (QTabWidget, QTabBar)):
            tab_labels = _tab_labels(widget)

            if tab_labels:
                parts.append(f"[tabs: {' | '.join(tab_labels)}]")

        lines.append(" ".join(parts))

        # Issue #9: skip children of hidden containers
        if skip_hidden and hidden:
            return 1, []

        # Tree widget items inline
        QTreeWidget = QtWidgets.QTreeWidget

        if isinstance(widget, QTreeWidget):
            items = _read_tree_widget_items(widget, self._registry)

            for item in items:
                item_indent = "  " * (depth + 1 + to_int(item["depth"]))
                exp = " [expanded]" if item["expanded"] else ""
                lines.append(
                    f'{item_indent}- QTreeWidgetItem "{item["text"]}" [ref={item["ref"]}]{exp}'
                )

        below = [
            _Step("widget", child, depth + 1)
            for child in widget.children()
            if isinstance(child, _QWidget)
        ]

        # A QQuickWidget bridges to a QML scene: show its items under it
        if _quick.is_quick_widget(widget):
            content = _quick.content_item(widget)

            if content is not None:
                below.extend(_Step("item", q, depth + 1) for q in _quick.child_items(content))

        return 1, below

    def _walk_quick_root(
        self,
        obj: QtObjectLike,
        depth: int,
        max_depth: int,
        lines: list[str],
        skip_hidden: bool,
        budget: Budget | None = None,
    ) -> int:
        """Snapshot lines for a Quick window, QQuickWidget content or a single item."""
        if _quick.is_item(obj):
            return self._walk([_Step("item", obj, depth)], max_depth, lines, skip_hidden, budget)

        window = _quick.owning_window(obj)

        if window is None:
            raise ValueError(f"{type(obj).__name__} is not shown in a window")

        ref = self._registry.register(window, prefix="q")
        lines.append(
            f'{"  " * depth}- {type(window).__name__} "{window.title()}" [ref={ref}] '
            f"[{window.width()}x{window.height()}] (QML window)"
        )
        content = _quick.content_item(window)
        roots = (
            [_Step("item", child, depth + 1) for child in _quick.child_items(content)]
            if content is not None
            else []
        )

        return 1 + self._walk(roots, max_depth, lines, skip_hidden, budget)

    def _item_ref_parts(self, depth: int, item: QuickItemLike) -> list[str]:
        """Start the line with the item's class, name, ref and id."""
        ref = self._registry.register(item, prefix="q")

        return _with_id_parts(depth, item, ref)

    def _item_line_parts(self, depth: int, item: QuickItemLike) -> list[str]:
        """Start a QML item's snapshot line with its class, name, ref and text."""
        parts = self._item_ref_parts(depth, item)

        text = _quick.item_text(item)

        if text:
            parts.append(f'"{_truncate(text, 80)}"')

        return parts

    def _item_step(
        self, step: _Step, max_depth: int, lines: list[str], skip_hidden: bool
    ) -> tuple[int, list[_Step]]:
        """Add the line of one QML item. Returns ``(1 if listed, the steps below it)``."""
        item = step.target
        depth = step.depth

        if depth > max_depth or not _quick.is_item(item):
            return 0, []

        if not _quick.is_alive(item):
            logger.debug("snapshot skipped a '%s' deleted mid-walk", type(item).__name__)

            return 0, []

        parts = self._item_line_parts(depth, item)

        parts.append(f"[{_quick.size_text(item)}]")
        wr = window_rect(item)
        parts.append(f"@{wr[0]},{wr[1]}")
        hidden = not item.isVisible()

        if hidden:
            parts.append("[hidden]")

        if not item.isEnabled():
            parts.append("[disabled]")

        if _quick.has_property(item, "checked") and item.property("checked"):
            parts.append("[checked]")

        lines.append(" ".join(parts))

        if (skip_hidden and hidden) or depth >= max_depth:
            return 1, []  # children at depth > max_depth are never printed: do not enumerate them

        below = _child_steps(depth, item)

        return 1, below

    def _walk_object(
        self, obj: QtCore.QObject, depth: int, max_depth: int, lines: list[str]
    ) -> int:
        """Walk the QObject tree under ``obj`` (all objects, not just widgets).

        Iterative, for the same reason as :meth:`_walk`.
        """
        count = 0
        pending: list[_Step] = [_Step("widget", obj, depth)]

        while pending:
            step = pending.pop()

            if step.kind == "line":
                lines.append(step.text)

                continue

            node = step.target

            if step.depth > max_depth or not isinstance(node, _QObject):
                continue

            ref = self._registry.register(node, prefix=_quick.ref_prefix(node))
            cls = _quick.item_class_name(node) if _quick.is_item(node) else type(node).__name__
            name = node.objectName()
            parts = [f"{'  ' * step.depth}- {cls}"]

            if name:
                parts.append(f'"{name}"')

            parts.append(f"[ref={ref}]")
            lines.append(" ".join(parts))
            count += 1

            dead = 0
            children: list[QtCore.QObject]

            if _quick.is_item(node):
                kids, dead = _quick.child_items_and_dead(node)
                children = [_quick.as_qobject(k) for k in kids]
            elif _quick.is_quick_window(node):
                content = _quick.content_item(node)
                children = [_quick.as_qobject(content)] if content is not None else []
            else:
                children = [*node.children()]

            if dead:
                pending.append(
                    _Step(
                        "line",
                        None,
                        step.depth + 1,
                        f"{'  ' * (step.depth + 1)}- [{dead} destroyed item(s) skipped]",
                    )
                )

            pending.extend(_Step("widget", child, step.depth + 1) for child in reversed(children))

        return count


def _truncate(val: str, limit: int = _MAX_PROPERTY_LENGTH) -> str:
    if len(val) > limit:
        return val[:limit] + f" [...{len(val) - limit} more chars]"

    return val


def _policy_name(policy: object) -> str:
    """Name of a QSizePolicy.Policy value (PyQt5 enums are plain ints without ``.name``)."""
    name = policy.name if hasattr(policy, "name") else None

    if isinstance(name, bytes):
        return name.decode()

    if isinstance(name, str):
        return name

    holder = QtWidgets.QSizePolicy
    scope = holder.Policy if hasattr(holder, "Policy") else holder

    for candidate in _SIZE_POLICIES:
        if hasattr(scope, candidate) and getattr(scope, candidate) == policy:
            return candidate

    return str(policy)


def _safe_text(obj: object) -> str | None:
    """Try to read .text() from widget, return None on failure."""
    if not hasattr(obj, "text"):
        return None

    try:
        val = obj.text()

        return redact_text(obj, str(val)) if val else None
    except (TypeError, RuntimeError):
        return None


def _property_values(meta: QtCore.QMetaObject, obj: QtObjectLike) -> JsonObject:
    """Read the object's meta properties, masking secrets."""
    props: JsonObject = {}
    secret = is_secret(obj)

    for i in range(meta.propertyCount()):
        prop = meta.property(i)
        name = _quick.text_of(prop.name())

        if name in _SKIP_PROPS:
            continue

        try:
            val = _quick.read_value(obj, name)

            if val is None:
                continue

            if secret and name in TEXT_PROPS and val:
                props[name] = REDACTED

                continue

            if isinstance(val, (str, int, float, bool)):
                props[name] = _truncate(val) if isinstance(val, str) else val
            else:
                props[name] = _truncate(repr(val))
        except (RuntimeError, TypeError):
            continue

    return props


def _read_properties(obj: QtObjectLike) -> JsonObject:
    """Read all QMetaObject properties, skipping ones in the header."""
    meta = obj.metaObject()

    return _property_values(meta, obj)


def _read_tree_widget_items(
    tree_widget: QtWidgets.QTreeWidget, registry: RefRegistry
) -> list[TreeItemInfo]:
    """Extract items from QTreeWidget (iterative: items can nest thousands of levels deep)."""
    items: list[TreeItemInfo] = []
    pending: list[tuple[QtWidgets.QTreeWidgetItem, int]] = []

    for i in reversed(range(tree_widget.topLevelItemCount())):
        top = tree_widget.topLevelItem(i)

        if top is not None:
            pending.append((top, 0))

    while pending:
        item, depth = pending.pop()
        child_count = item.childCount()
        info: TreeItemInfo = {
            "ref": registry.register(item, prefix="i"),
            "text": item.text(0),
            "depth": depth,
            "expanded": item.isExpanded(),
            "children": child_count,
        }
        items.append(info)

        for i in reversed(range(child_count)):
            sub = item.child(i)

            if sub is not None:
                pending.append((sub, depth + 1))

    return items


def _visible_top_level_widgets(app: _QApplication) -> list[_QWidget]:
    return [w for w in top_level_widgets(app) if w.isVisible()]


def _limit_depth(max_depth: int, lines: list[str]) -> int:
    """``max_depth`` capped at ``MAX_WALK_DEPTH``; a note line is added to ``lines`` if it was."""
    if max_depth <= _MAX_WALK_DEPTH:
        return max_depth

    lines.append(f"[tree depth limited to {_MAX_WALK_DEPTH} levels; deeper items are not shown]")

    return _MAX_WALK_DEPTH


def _base_details(obj: object) -> WidgetDetailsReply:
    """Describe the class, name and, for widgets, the geometry and state."""
    result: WidgetDetailsReply = {
        "class": type(obj).__name__,
        "objectName": obj.objectName() if isinstance(obj, _QObject) else "",
    }

    if isinstance(obj, _QWidget):
        g = obj.geometry()
        result["geometry"] = {
            "x": g.x(),
            "y": g.y(),
            "width": g.width(),
            "height": g.height(),
        }
        result["visible"] = obj.isVisible()
        result["enabled"] = obj.isEnabled()
        add_rect_fields(obj, result)

    return result


def _describe_object(obj: object) -> WidgetDetailsReply:
    """Build the details reply for a widget or QObject."""
    result = _base_details(obj)

    if isinstance(obj, _QWidget):
        # Layout fields — only available on live widgets
        try:
            hint = obj.sizeHint()
            result["size_hint"] = (hint.width(), hint.height())
        except RuntimeError:
            # NOTE: the widget was deleted mid-read; leave this optional field out.
            pass

        try:
            min_hint = obj.minimumSizeHint()
            result["min_size_hint"] = (min_hint.width(), min_hint.height())
        except RuntimeError:
            # NOTE: the widget was deleted mid-read; leave this optional field out.
            pass

        try:
            sp = obj.sizePolicy()
            h_name = _policy_name(sp.horizontalPolicy())
            v_name = _policy_name(sp.verticalPolicy())
            result["size_policy"] = f"{h_name}x{v_name}"
        except (RuntimeError, AttributeError):
            # NOTE: the widget was deleted mid-read; leave this optional field out.
            pass

        layout = obj.layout()
        result["layout"] = type(layout).__name__ if layout is not None else "none"

        try:
            m = obj.contentsMargins()
            result["margins"] = (m.left(), m.top(), m.right(), m.bottom())
        except RuntimeError:
            # NOTE: the widget was deleted mid-read; leave this optional field out.
            pass

    return result


def _parent_item_chain(obj: QuickItemLike) -> list[str]:
    """Name each parent item, closest first."""
    chain: list[str] = []
    parent = obj.parentItem()

    while parent is not None:
        chain.append(f"{_quick.item_class_name(parent)}({parent.objectName()})")
        parent = parent.parentItem()

    return chain


def _popup_and_modal(app: QtWidgets.QApplication) -> ActivePopupReply:
    """Describe the active popup and modal widgets."""
    result: ActivePopupReply = {"popup": None, "modal": None}

    popup = active_popup_widget(app)

    if popup and popup.isVisible():
        result["popup"] = {
            "class": type(popup).__name__,
            "objectName": popup.objectName(),
            "size": f"{popup.width()}x{popup.height()}",
        }

    modal = active_modal_widget(app)

    if modal and modal.isVisible():
        result["modal"] = {
            "class": type(modal).__name__,
            "objectName": modal.objectName(),
            "size": f"{modal.width()}x{modal.height()}",
        }

    return result


def _tab_labels(widget: QtWidgets.QTabWidget | QtWidgets.QTabBar) -> list[str]:
    """List tab labels, marking the current one."""
    tab_labels = []

    for i in range(widget.count()):
        marker = "*" if i == widget.currentIndex() else ""
        tab_labels.append(f"{marker}{widget.tabText(i)}")

    return tab_labels


def _child_steps(depth: int, item: QuickItemLike) -> list[_Step]:
    """Return the walk steps for an item's children and count the dead ones."""
    children, dead = _quick.child_items_and_dead(item)
    below = [
        _Step("item", child, depth + 1)
        for child in children
        if not (item_is_internal(child, item) and not child.objectName())
    ]

    if dead:
        # Printed after the whole subtree, as the recursive walk did.
        below.append(
            _Step(
                "line",
                None,
                depth + 1,
                f"{'  ' * (depth + 1)}- [{dead} destroyed item(s) skipped]",
            )
        )

    return below


def _full_details(obj: object) -> WidgetDetailsReply:
    """Add properties and the parent chain to the basic details."""
    meta = obj.metaObject() if isinstance(obj, _QObject) else None
    result = _describe_object(obj)

    if isinstance(obj, _QObject) and meta is not None:
        result["properties"] = _read_properties(obj)
        # Parent chain
        chain: list[str] = []
        p: QtCore.QObject | None = obj.parent()

        while p is not None:
            chain.append(f"{type(p).__name__}({p.objectName()})")
            p = p.parent()

        result["parent_chain"] = chain

    return result


def _name_parts(cls: str, depth: int, widget: QtWidgets.QWidget) -> list[str]:
    """Start the line with the indented class and object name."""
    name = widget.objectName()
    indent = "  " * depth

    # Build header
    parts: list[str] = [f"{indent}- {cls}"]

    if name:
        parts.append(f'"{name}"')

    return parts


def _widget_name_parts(depth: int, widget: QtWidgets.QWidget) -> list[str]:
    """Start the line with the widget's class and name."""
    cls = type(widget).__name__

    return _name_parts(cls, depth, widget)


def _with_ref_parts(depth: int, ref: str, widget: QtWidgets.QWidget) -> list[str]:
    """Add the ref and visible text to the line."""
    parts = _widget_name_parts(depth, widget)

    parts.append(f"[ref={ref}]")

    text = _safe_text(widget)

    if text:
        parts.append(f'"{text}"')

    return parts


def _with_id_parts(depth: int, item: QuickItemLike, ref: str) -> list[str]:
    """Add the ref and QML id to the line."""
    parts = [f"{'  ' * depth}- {_quick.item_class_name(item)}"]
    name = item.objectName()

    if name:
        parts.append(f'"{name}"')

    parts.append(f"[ref={ref}]")
    qml_id = _quick.item_id(item)

    if qml_id:
        parts.append(f"#{qml_id}")

    return parts
