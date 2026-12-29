"""Semantic widget search: find a widget from a description instead of a ref.

Matches a free-text description fuzzily against label/button text, group/dock titles,
tooltip, what's-this, status tip, accessible name/description, objectName (the "ID"),
placeholder, tab titles, dynamic properties, class name and style sheet. Structured
filters (window title, class, objectName) are ANDed with it.

Runs inside the target app: standard library + Qt.py only.
"""

from __future__ import annotations

import fnmatch
import html
import re
import time

from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._qt import QtCore, QtWidgets, running_app, top_level_widgets
from qtpy_mcp.probe._quick_protocols import QuickItemLike, SceneObject
from qtpy_mcp.probe.fuzzy import FIELD_WEIGHTS, best_match, score
from qtpy_mcp.probe.redaction import redact_text
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.spatial import add_rect_fields, item_is_internal
from qtpy_mcp.reply_types import FindReply, FindTargetReply, ScoredWidget

_QApplication = QtWidgets.QApplication
_QWidget = QtWidgets.QWidget
_QLabel = QtWidgets.QLabel

_EXPAND_MODES = ("auto", "self", "parent", "buddy", "window")
_TAGS = re.compile(r"<[^>]+>")


#: Wall-clock budget of one search. A 70k-item scene took 15 s and froze the host's UI; past
#: the budget the search stops and the reply says ``truncated``.
_SEARCH_BUDGET_SECONDS = 8.0


class SemanticFinder:
    """Finds widgets by description and registers them as refs."""

    def __init__(self, registry: RefRegistry) -> None:
        """Search widgets and register hits in the given registry."""
        self._registry = registry
        #: Whether the most recent :meth:`_search` stopped at its time budget.
        self.truncated = False

    # ----------------------------------------------------------------- search
    def _windows(self, visible_only: bool) -> list[SceneObject]:
        app = running_app()

        if app is None:
            return []

        wins: list[SceneObject] = [
            w
            for w in top_level_widgets(app)
            if w.isWindow() and (w.isVisible() or not visible_only)
        ]
        wins.extend(
            r
            for r in _quick.content_roots(visible_only=visible_only)
            if not _inside_widget_window(r)
        )

        return wins

    def _search_roots(
        self, root_ref: str | None, visible_only: bool
    ) -> list[QtWidgets.QWidget | QuickItemLike]:
        """Return the objects that a search starts from."""
        if root_ref:
            root = self._registry.resolve_or_raise(root_ref)

            if not isinstance(root, _QWidget):
                root = _quick.content_item(root) if _quick.is_window(root) else root

                if root is None or not _quick.is_item(root):
                    raise ValueError(f"Ref {root_ref} is not a QWidget or QML item")

            roots: list[SceneObject] = [root]
        else:
            roots = self._windows(visible_only)

        return roots

    def _search(
        self,
        *,
        describe: str,
        window_title: str,
        class_name: str,
        object_name: str,
        search_fields: list[str] | None,
        min_score: float,
        visible_only: bool,
        root_ref: str | None,
    ) -> list[tuple[SceneObject, float, str, str]]:
        if not (describe or window_title or class_name or object_name):
            raise ValueError(
                "Give at least one of: describe, window_title, class_name, object_name"
            )

        only: set[str] | None = None

        if search_fields:
            only = _require_fields(search_fields)

        roots = self._search_roots(root_ref, visible_only)

        windows_only = bool(window_title) and not (describe or class_name or object_name)
        self._registry.release_invalid_holds()
        self._registry.hold(*(root for root in roots if _quick.is_item(root)))
        hits: list[tuple[SceneObject, float, str, str]] = []
        seen: set[int] = set()
        self.truncated = False
        deadline = time.monotonic() + _SEARCH_BUDGET_SECONDS

        for win in roots:
            title = _window_title(win)
            title_score = score(window_title, title) if window_title else 1.0

            if title_score < min_score:
                continue

            if windows_only:
                if id(win) not in seen:
                    seen.add(id(win))
                    hits.append((win, title_score, "window_title", title))

                continue

            members: list[SceneObject]

            if isinstance(win, _QWidget):
                members = [win, *win.findChildren(_QWidget)]
                members.extend(self._hosted_items(members))
            else:
                members = list(_quick.iter_items(win))

            # PySide can invalidate a matching item's wrapper when a non-matching
            # ancestor wrapper from this traversal is collected. Retain the walk
            # until refs expire, including items from earlier windows.
            self._registry.hold(*(member for member in members if _quick.is_item(member)))

            for widget in members:
                if id(widget) in seen:
                    continue

                if time.monotonic() > deadline:
                    self.truncated = True

                    break

                if _quick.is_item(widget) and widget is not win and item_is_internal(widget, win):
                    continue

                if visible_only and not (
                    _quick.effective_visible(widget)
                    if _quick.is_item(widget)
                    else widget.isVisible()
                ):
                    continue

                if class_name and not _class_matches(widget, class_name):
                    continue

                if object_name and not _name_matches(widget, object_name, self._registry):
                    continue

                seen.add(id(widget))

                if describe:
                    fields = (
                        _widget_fields(widget)
                        if isinstance(widget, _QWidget)
                        else _item_fields(widget, self._registry)
                    )
                    match = best_match(describe, fields, only=only)

                    if match is None or match.score < min_score:
                        continue

                    hits.append((widget, match.score, match.field, match.value))
                else:
                    hits.append((widget, 1.0, "", ""))

        hits.sort(key=lambda h: (-h[1], not h[0].isVisible()))

        return hits

    @staticmethod
    def _hosted_items(widgets: list[SceneObject]) -> list[QuickItemLike]:
        """QML items inside any QQuickWidget among ``widgets``."""
        out: list[QuickItemLike] = []

        for widget in widgets:
            if _quick.is_quick_widget(widget):
                root = _quick.content_item(widget)

                if root is not None:
                    out.extend(_quick.iter_items(root))

        return out

    def find(
        self,
        describe: str = "",
        window_title: str = "",
        class_name: str = "",
        object_name: str = "",
        search_fields: list[str] | None = None,
        min_score: float = 0.5,
        visible_only: bool = True,
        max_results: int = 20,
        root_ref: str | None = None,
    ) -> FindReply:
        """Ranked matches (best first), each with a ref and why it matched."""
        hits = self._search(
            describe=describe,
            window_title=window_title,
            class_name=class_name,
            object_name=object_name,
            search_fields=search_fields,
            min_score=min_score,
            visible_only=visible_only,
            root_ref=root_ref,
        )[:max_results]
        out: list[ScoredWidget] = []

        for widget, sc, field, value in hits:
            ref = self._registry.register(widget, prefix=_quick.ref_prefix(widget))
            item = summarize_match(ref, widget)
            item["score"] = round(sc, 3)

            if field:
                item["matched_field"] = field
                item["matched_value"] = value[:120]

            out.append(item)

        reply: FindReply = {"widgets": out, "count": len(out)}

        if self.truncated:
            reply["truncated"] = True

        return reply

    # ----------------------------------------------------------------- target
    def expand(self, widget: SceneObject, mode: str) -> tuple[SceneObject, str]:
        """Choose what to capture relative to a match. Returns ``(target, note)``."""
        if mode not in _EXPAND_MODES:
            raise ValueError(f"expand must be one of {_EXPAND_MODES}")

        if not isinstance(widget, _QWidget):
            return self._expand_item(widget, mode)

        if mode == "window":
            return widget.window(), ""

        if mode == "parent":
            return _parent_of(widget)

        if mode == "buddy":
            return _buddy_of(widget)

        if mode == "auto" and isinstance(widget, _QLabel) and not widget.isWindow():
            parent = widget.parentWidget()

            if parent is not None:
                return parent, (
                    f"Matched a label; captured its parent {type(parent).__name__}. "
                    "Use expand='self' for the label alone or 'buddy' for its field."
                )

        return widget, ""

    @staticmethod
    def _expand_item(item: QuickItemLike, mode: str) -> tuple[SceneObject, str]:
        if mode == "window":
            window = _quick.window_of(item)
            root = _quick.root_item(window) if window is not None else None

            return (root if root is not None else item), ""

        if mode == "parent":
            parent = item.parentItem()

            if parent is None:
                return item, "Matched item has no parent; captured it directly."

            return parent, ""

        if mode == "buddy":
            return item, "QML items have no buddy; captured the item directly."

        return item, ""

    def find_target(
        self,
        describe: str = "",
        window_title: str = "",
        class_name: str = "",
        object_name: str = "",
        search_fields: list[str] | None = None,
        min_score: float = 0.5,
        visible_only: bool = True,
        expand: str = "auto",
        index: int = 0,
        root_ref: str | None = None,
    ) -> FindTargetReply:
        """Resolve a description to the one widget to capture (plus alternatives)."""
        hits = self._search(
            describe=describe,
            window_title=window_title,
            class_name=class_name,
            object_name=object_name,
            search_fields=search_fields,
            min_score=min_score,
            visible_only=visible_only,
            root_ref=root_ref,
        )

        if not hits:
            raise ValueError(
                "No widget matched. Try qt_find_widget / qt_snapshot to see what is on "
                "screen, lower min_score, or set visible_only=false."
            )

        if not 0 <= index < len(hits):
            raise ValueError(f"index {index} is out of range; {len(hits)} widget(s) matched.")

        widget, sc, field, value = hits[index]
        target, note = self.expand(widget, expand)
        others = [h for i, h in enumerate(hits) if i != index]

        if others and others[0][1] >= sc - 0.05:
            note = (note + " " if note else "") + (
                f"{len(hits)} similar matches; pass index=N or a narrower description."
            )

        reg = self._registry
        matched = summarize_match(reg.register(widget, prefix=_quick.ref_prefix(widget)), widget)
        matched["score"] = round(sc, 3)
        matched["matched_field"] = field
        matched["matched_value"] = value[:120]

        return {
            "ref": reg.register(target, prefix=_quick.ref_prefix(target)),
            "target": summarize_match(
                reg.register(target, prefix=_quick.ref_prefix(target)), target
            ),
            "matched": matched,
            "note": note.strip(),
            "alternatives": [
                _scored(summarize_match(reg.register(w, prefix=_quick.ref_prefix(w)), w), s)
                for w, s, _f, _v in others[:4]
            ],
        }


def _plain(text: str) -> str:
    if "<" in text:
        text = html.unescape(_TAGS.sub(" ", text))

    return text.strip()


def _call_str(widget: object, method: str) -> str:
    if not hasattr(widget, method):
        return ""  # colint: ignore[API-004]

    fn = getattr(widget, method)

    if not callable(fn):
        return ""  # colint: ignore[API-004]

    try:
        value = fn()
    except Exception:
        return ""  # colint: ignore[API-004]

    return value if isinstance(value, str) else ""


def _dynamic_properties(widget: QtCore.QObject) -> str:
    parts: list[str] = []

    try:
        names = widget.dynamicPropertyNames()
    except Exception:
        return ""  # colint: ignore[API-004]

    for raw in names:
        try:
            key = bytes(raw).decode("utf-8", "ignore")
            value = widget.property(key)
        except Exception:
            continue

        if isinstance(value, str | int | float | bool):
            parts.append(f"{key} {value}")

    return " | ".join(parts)


def _widget_fields(widget: QtWidgets.QWidget) -> dict[str, str]:
    """Every searchable description of ``widget`` (keys match ``fuzzy.FIELD_WEIGHTS``)."""
    text = ""

    for method in ("text", "currentText", "toPlainText"):
        text = _plain(_call_str(widget, method))

        if text:
            break

    text = redact_text(widget, text)
    tabs = ""

    if hasattr(widget, "tabText") and hasattr(widget, "count"):
        try:
            tabs = " | ".join(str(widget.tabText(i)) for i in range(int(widget.count())))
        except Exception:
            tabs = ""

    is_window = bool(widget.isWindow())
    own_title = _call_str(widget, "windowTitle")

    return {
        "text": text[:500],
        # QGroupBox.title(), or a QDockWidget's/QMdiSubWindow's window title
        "title": _call_str(widget, "title") or ("" if is_window else own_title),
        "window_title": own_title if is_window else "",
        "placeholder": _call_str(widget, "placeholderText"),
        "tooltip": _plain(_call_str(widget, "toolTip")),
        "whats_this": _plain(_call_str(widget, "whatsThis")),
        "status_tip": _call_str(widget, "statusTip"),
        "accessible_name": _call_str(widget, "accessibleName"),
        "accessible_description": _call_str(widget, "accessibleDescription"),
        "object_name": _call_str(widget, "objectName"),
        "tab_text": tabs,
        "properties": _dynamic_properties(widget),
        "class_name": type(widget).__name__,
        "style_sheet": _call_str(widget, "styleSheet"),
    }


def _owner_name(item: QuickItemLike, registry: RefRegistry) -> str:
    popup = _quick.popup_object(item)

    if popup is not None:
        # PySide ties the visual item's wrapper to this temporary QObject wrapper.
        # Keep the owner for as long as the item's ref can be used.
        registry.hold(popup)

    return str(popup.objectName()) if popup is not None else ""


def _item_fields(item: QuickItemLike, registry: RefRegistry) -> dict[str, str]:
    """Searchable descriptions of a QML item (same keys as :func:`widget_fields`)."""
    declared = _quick.declared_properties(item)
    props = [f"{k} {v}" for k, v in declared.items() if isinstance(v, str | int | float | bool)]
    qml_id = _quick.item_id(item)

    if qml_id:
        props.insert(0, f"id {qml_id}")

    prop = _quick.read_property
    text = ""

    for name in ("text", "currentText"):
        if _quick.has_property(item, name):
            text = _plain(str(prop(item, name) or ""))

            if text:
                break

    return {
        "text": text[:500],
        "title": str(prop(item, "title") or "") if _quick.has_property(item, "title") else "",
        "window_title": "",
        "placeholder": str(prop(item, "placeholderText") or "")
        if _quick.has_property(item, "placeholderText")
        else "",
        "tooltip": "",
        "whats_this": "",
        "status_tip": "",
        "accessible_name": "",
        "accessible_description": "",
        "object_name": item.objectName() or _owner_name(item, registry) or qml_id,
        "tab_text": "",
        "properties": " | ".join(props),
        "class_name": _quick.item_class_name(item),
        "style_sheet": "",
    }


def _inside_widget_window(root: QuickItemLike) -> bool:
    """True for QQuickWidget roots: their widget is already searched as a widget."""
    return _quick.quick_widget_for(root) is not None


def _window_title(win: SceneObject) -> str:
    if isinstance(win, QtWidgets.QWidget):
        return _call_str(win, "windowTitle")

    window = win.window()

    return str(window.title()) if window is not None else ""


def _name_matches(widget: SceneObject, pattern: str, registry: RefRegistry) -> bool:
    """ObjectName glob; a QML item also matches by its ``id``."""
    if fnmatch.fnmatchcase(_call_str(widget, "objectName"), pattern):
        return True

    if isinstance(widget, QtWidgets.QWidget):
        return False

    return fnmatch.fnmatchcase(_quick.item_id(widget), pattern) or fnmatch.fnmatchcase(
        _owner_name(widget, registry), pattern
    )


def _class_matches(widget: SceneObject, wanted: str) -> bool:
    if not isinstance(widget, QtWidgets.QWidget):
        return _quick.class_matches(widget, wanted)

    name = wanted.casefold()

    return any(c.__name__.casefold() == name for c in type(widget).__mro__)


def _item_summary(ref: str, item: QuickItemLike) -> ScoredWidget:
    window = _quick.window_of(item)
    summary: ScoredWidget = {
        "ref": ref,
        "kind": "item",
        "class": _quick.item_class_name(item),
        "objectName": item.objectName(),
        "id": _quick.item_id(item),
        "text": _quick.item_text(item) or None,
        "geometry": _quick.item_geometry(item),
        "visible": _quick.effective_visible(item),
        "enabled": item.isEnabled(),
        "window": window.title() if window is not None else "",
    }
    add_rect_fields(item, summary)

    return summary


def summarize_match(ref: str, widget: SceneObject) -> ScoredWidget:
    """Describe a search hit and register its ref."""
    if not isinstance(widget, QtWidgets.QWidget):
        return _item_summary(ref, widget)

    g = widget.geometry()
    summary: ScoredWidget = {
        "ref": ref,
        "class": type(widget).__name__,
        "objectName": widget.objectName(),
        "text": redact_text(widget, _plain(_call_str(widget, "text")))
        or _call_str(widget, "title")
        or None,
        "geometry": {"x": g.x(), "y": g.y(), "width": g.width(), "height": g.height()},
        "visible": widget.isVisible(),
        "enabled": widget.isEnabled(),
    }
    add_rect_fields(widget, summary)

    return summary


def _scored(summary: ScoredWidget, score: float) -> ScoredWidget:
    summary["score"] = round(score, 3)

    return summary


def _require_fields(search_fields: list[str]) -> set[str]:
    """Validate the names of the fields to search."""
    only = set(search_fields)
    unknown = only - set(FIELD_WEIGHTS)

    if unknown:
        raise ValueError(f"Unknown search_fields {sorted(unknown)}; valid: {sorted(FIELD_WEIGHTS)}")

    return only


def _parent_of(widget: QtWidgets.QWidget) -> tuple[SceneObject, str]:
    """Widen the match to its parent, or keep it with a note."""
    parent = widget.parentWidget()

    if parent is None:
        return widget, "Matched widget has no parent; captured it directly."

    return parent, ""


def _buddy_of(widget: QtWidgets.QWidget) -> tuple[SceneObject, str]:
    """Switch the match to its buddy, or keep it with a note."""
    buddy = widget.buddy() if isinstance(widget, _QLabel) else None

    if buddy is None:
        return widget, "Matched widget has no buddy; captured it directly."

    return buddy, ""
