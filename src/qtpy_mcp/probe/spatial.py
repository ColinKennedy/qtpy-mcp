"""Spatial understanding: where widgets are, what is next to what, what covers what.

Provides window/screen rectangles, relation search ("the button below the name field"),
neighbours with pixel gaps, a text layout map, occlusion checks and numbered-box
annotated screenshots.

Runs inside the target app: standard library + Qt.py only. This module must not import
``finder`` or ``introspector`` at import time (they import it).
"""

from __future__ import annotations

import base64
import logging
import math
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._limits import Budget
from qtpy_mcp.probe._qt import (
    QtCore,
    QtGui,
    QtWidgets,
    active_window,
    focus_chain,
    optional,
    running_app,
    scoped,
    top_level_widgets,
)
from qtpy_mcp.probe._quick_protocols import QuickItemLike, Scene, SceneObject
from qtpy_mcp.probe.redaction import redact_text
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.reply_types import (
    AnnotatedScreenshotReply,
    DescribeLayoutReply,
    FindRelativeReply,
    Geometry,
    LegendEntry,
    NeighborsReply,
    OcclusionReply,
    RectFields,
    RelationInfo,
    RelativeWidget,
    ScoredWidget,
)

if TYPE_CHECKING:
    from qtpy_mcp.probe._quick_protocols import WindowLike
    from qtpy_mcp.probe.finder import SemanticFinder

logger = logging.getLogger(__name__)


_QWidget = QtWidgets.QWidget
_QLabel = QtWidgets.QLabel
_QBuffer = QtCore.QBuffer
_QIODevice = scoped(QtCore.QIODevice)
_Qt = scoped(QtCore.Qt)

_RELATIONS = (
    "above",
    "below",
    "left_of",
    "right_of",
    "inside",
    "contains",
    "overlaps",
    "nearest",
)
_DIRECTIONS = ("above", "below", "left_of", "right_of")
_MAX_LAYOUT_WIDGETS = 300
_MAX_ANNOTATIONS = 150
_ROW_OVERLAP = 0.5  # share of the shorter widget's height that must overlap a row
_ALIGN_TOLERANCE = 2  # px for "same left edge" columns
_REF = re.compile(r"^[A-Za-z]+\d+$")

# A Rect is the tuple x, y, width, height.
Rect = tuple[int, int, int, int]


_INTERNAL_PARENTS = (
    QtWidgets.QAbstractScrollArea,
    QtWidgets.QAbstractSpinBox,
    QtWidgets.QComboBox,
    QtWidgets.QTabBar,
    QtWidgets.QAbstractButton,
    QtWidgets.QLineEdit,
)


_STYLE_INTERNALS = (
    "QQuickStyleItem",
    "QQuickIconLabel",
    "QQuickMnemonicLabel",
    "QQuickPlaceholderText",
    "QQuickDefaultBusyIndicator",
)


_COMPOSITE = ("QQuickContainer", "QQuickPage", "QQuickPopupItem", "QQuickPanel")


#: Samples per side of an occlusion probe; each of the ``n * n`` points costs a ``childAt`` on the
#: GUI thread, so a huge value (it is a plain integer on the wire) would freeze the host.
_MAX_OCCLUSION_GRID = 64


@dataclass
class _RelativeFilters:
    """The text filters of ``find_relative``: which candidates may be ranked at all."""

    describe: str
    window_title: str
    class_name: str
    object_name: str
    search_fields: list[str] | None
    min_score: float
    visible_only: bool
    root_ref: str | None


@dataclass
class _RelativeScan:
    """A measured scene for ranking: the reference and each candidate with its screen rect."""

    reference: SceneObject
    ref_rect: Rect
    measured: list[tuple[SceneObject, Rect]]
    ancestors: set[int]
    descendants: set[int]
    #: Keeps the wrappers behind ``descendants`` alive: ``id()`` of a freed wrapper is reused.
    keep_alive: list[SceneObject]
    truncated: bool


class SpatialInspector:
    """Relations, neighbours, layout maps, occlusion and annotated screenshots."""

    def __init__(self, registry: RefRegistry, finder: SemanticFinder) -> None:
        """Resolve refs through the given registry."""
        self._registry = registry
        self._finder = finder

    # --------------------------------------------------------------- helpers
    def _widget(self, ref: str) -> SceneObject:
        obj = self._registry.resolve_or_raise(ref)

        if not isinstance(obj, _QWidget) and not _quick.is_item(obj):
            if _quick.is_window(obj):
                root = _quick.root_item(obj)

                if root is not None:
                    return root

            raise ValueError(f"Ref {ref} is not a QWidget or QML item")

        return obj

    @staticmethod
    def _top(widget: SceneObject) -> SceneObject:
        """The top-level container: ``widget.window()`` or a QML item's window root item."""
        if _quick.is_item(widget):
            window = widget.window()
            root = _quick.root_item(window) if window is not None else None

            return root if root is not None else widget

        return widget.window()

    @staticmethod
    def _descendants(top: SceneObject) -> list[SceneObject]:
        if _quick.is_item(top):
            return list(_quick.iter_items(top, include_root=False))

        return list(top.findChildren(_QWidget))

    def _find_described(
        self, to: str
    ) -> list[tuple[QtWidgets.QWidget | QuickItemLike, float, str, str]]:
        """Find the widgets that match a description."""
        hits = self._finder._search(
            describe=to,
            window_title="",
            class_name="",
            object_name="",
            search_fields=None,
            min_score=0.5,
            visible_only=True,
            root_ref=None,
        )

        if not hits:
            raise ValueError(f"No widget matched to={to!r}; give a ref or a closer description")

        return hits

    def _resolve_to(self, to: str) -> SceneObject:
        """``to`` is a ref (w12) or a free-text description of the reference widget."""
        if not to:
            raise ValueError("'to' is required: a ref (e.g. w12) or a description")

        if _REF.match(to) and self._registry.resolve(to) is not None:
            return self._widget(to)

        hits = self._find_described(to)

        return hits[0][0]

    def _summary(self, widget: SceneObject) -> ScoredWidget:
        # NOTE: a module-level import would be circular.
        from qtpy_mcp.probe.finder import summarize_match

        return summarize_match(
            self._registry.register(widget, prefix=_quick.ref_prefix(widget)), widget
        )

    # ------------------------------------------------------------- relations
    def _scan_relative(
        self,
        to: str,
        *,
        containers: bool,
        filters: _RelativeFilters | None,
        budget: Budget,
    ) -> _RelativeScan:
        """Resolve the reference and measure the pool to rank, once for any number of relations.

        The deep-tree cost lives here: each candidate's rectangle is read once, and the
        reference's descendants are collected once (asking every candidate for its ancestors
        made a 1000-deep chain quadratic).
        """
        ref_widget = self._resolve_to(to)
        ref_rect = _screen_rect(ref_widget)
        window = self._top(ref_widget)
        truncated = False

        if filters:
            allowed = {
                id(h[0]): h[1]
                for h in self._finder._search(
                    describe=filters.describe,
                    window_title=filters.window_title,
                    class_name=filters.class_name,
                    object_name=filters.object_name,
                    search_fields=filters.search_fields,
                    min_score=filters.min_score,
                    visible_only=filters.visible_only,
                    root_ref=filters.root_ref
                    or self._registry.register(window, prefix=_quick.ref_prefix(window)),
                )
            }
            truncated = self._finder.truncated
            pool = [w for w in [window, *self._descendants(window)] if id(w) in allowed]
        else:
            pool = _candidates(
                window, include_containers=containers, skip_self=False, budget=budget
            )

        below = self._descendants(ref_widget)
        measured = _measure_candidates(budget, pool)

        return _RelativeScan(
            reference=ref_widget,
            ref_rect=ref_rect,
            measured=measured,
            ancestors=_ancestors(ref_widget),
            descendants={id(w) for w in below},
            keep_alive=below,
            truncated=truncated or budget.truncated,
        )

    @staticmethod
    def _rank_relative(
        scan: _RelativeScan, relation: str
    ) -> list[tuple[tuple[float, ...], SceneObject, RelationInfo]]:
        """The scanned candidates in ``relation`` to the reference, best first."""
        ref_rect = scan.ref_rect
        ranked: list[tuple[tuple[float, ...], SceneObject, RelationInfo]] = []

        for cand, c_rect in scan.measured:
            if cand is scan.reference:
                continue

            is_ancestor = id(cand) in scan.ancestors
            is_descendant = id(cand) in scan.descendants
            info: RelationInfo = {"relation": relation}

            if relation in _DIRECTIONS:
                if is_ancestor or is_descendant:
                    continue

                hit = _directional(relation, ref_rect, c_rect)

                if hit is None:
                    continue

                gap, perp = hit
                info["gap"] = gap
                info["aligned"] = perp > 0
                key: tuple[float, ...] = (0 if perp > 0 else 1, gap, -perp)
            elif relation == "inside":
                if is_ancestor or not _contains(ref_rect, c_rect):
                    continue

                key = (c_rect[2] * c_rect[3],)
            elif relation == "contains":
                if not _contains(c_rect, ref_rect) or is_descendant:
                    continue

                key = (c_rect[2] * c_rect[3],)  # tightest container first
            elif relation == "overlaps":
                if is_ancestor or is_descendant:
                    continue

                inter = _intersection(ref_rect, c_rect)

                if inter is None:
                    continue

                info["overlap_px"] = inter[2] * inter[3]
                key = (-inter[2] * inter[3],)
            else:  # nearest
                if is_ancestor or is_descendant:
                    continue

                dist = _distance(ref_rect, c_rect)
                info["gap"] = round(dist)
                key = (dist,)

            ranked.append((key, cand, info))

        ranked.sort(key=lambda r: r[0])

        return ranked

    def find_relative(
        self,
        relation: str,
        to: str,
        describe: str = "",
        window_title: str = "",
        class_name: str = "",
        object_name: str = "",
        search_fields: list[str] | None = None,
        min_score: float = 0.5,
        visible_only: bool = True,
        max_results: int = 20,
        include_containers: bool = False,
        root_ref: str | None = None,
    ) -> FindRelativeReply:
        """Widgets in ``relation`` to the reference ``to``, nearest first, with pixel gaps.

        On a very large scene the scan stops at its time budget and the reply says ``truncated``.
        """
        if relation not in _RELATIONS:
            raise ValueError(f"relation must be one of {_RELATIONS}")

        filters = (
            _RelativeFilters(
                describe=describe,
                window_title=window_title,
                class_name=class_name,
                object_name=object_name,
                search_fields=search_fields,
                min_score=min_score,
                visible_only=visible_only,
                root_ref=root_ref,
            )
            if (describe or window_title or class_name or object_name)
            else None
        )
        scan = self._scan_relative(
            to,
            containers=include_containers or relation == "contains",
            filters=filters,
            budget=Budget(),
        )
        out: list[RelativeWidget] = []

        for _key, cand, info in self._rank_relative(scan, relation)[:max_results]:
            item: RelativeWidget = {**self._summary(cand), **info}
            out.append(item)

        reply: FindRelativeReply = {
            "widgets": out,
            "count": len(out),
            "relation": relation,
            "reference": self._summary(scan.reference),
        }

        if scan.truncated:
            reply["truncated"] = True

        return reply

    def neighbors(self, ref: str, include_containers: bool = False) -> NeighborsReply:
        """Closest widget in each direction, with the pixel gap.

        The scene is scanned once for all four directions.
        """
        scan = self._scan_relative(
            ref, containers=include_containers, filters=None, budget=Budget()
        )

        def closest(direction: str) -> RelativeWidget | None:
            ranked = self._rank_relative(scan, direction)

            if not ranked:
                return None

            _key, cand, info = ranked[0]
            found: RelativeWidget = {**self._summary(cand), **info}

            return found

        reply: NeighborsReply = {
            "reference": self._summary(scan.reference),
            "above": closest("above"),
            "below": closest("below"),
            "left_of": closest("left_of"),
            "right_of": closest("right_of"),
        }

        if scan.truncated:
            reply["truncated"] = True

        return reply

    def _append_columns(
        self,
        lines: list[str],
        reg: RefRegistry,
        rows: list[list[tuple[QtWidgets.QWidget | QuickItemLike, tuple[int, int, int, int]]]],
    ) -> None:
        """Append the widgets that share a left edge."""
        columns = self._columns(rows)

        if columns:
            lines.append("Columns (widgets sharing a left edge):")

            for x, members in columns:
                member_refs = [_register_safe(reg, w) for w in members]
                refs = ", ".join(ref_ for ref_ in member_refs if ref_ is not None)
                lines.append(f"  x={x}: {refs}")

    def _tab_chain(
        self, window: QtWidgets.QWidget | QuickItemLike | WindowLike
    ) -> list[QtWidgets.QWidget | QuickItemLike]:
        """Return the window's widgets or items in tab order."""
        tab: list[SceneObject]

        if isinstance(window, _QWidget):
            tab = [*self._tab_order(window)]
        elif _quick.is_item(window):
            tab = [*self._item_tab_order(window)]
        else:
            root = _quick.root_item(window) if _quick.is_quick_window(window) else None
            tab = [*self._item_tab_order(root)] if root is not None else []

        return tab

    def _append_tab_order(
        self,
        lines: list[str],
        reg: RefRegistry,
        window: QtWidgets.QWidget | QuickItemLike | WindowLike,
    ) -> list[str]:
        """Append the tab order and return its refs."""
        tab: list[SceneObject]
        tab_refs: list[str] = []

        tab = self._tab_chain(window)

        if tab:
            lines.append("Tab order:")
            named = _named_refs(reg, tab)

            tab_refs = [ref_ for ref_, _text in named]

            for n, (tab_ref, tab_label) in enumerate(named, 1):
                lines.append(f"  {n}. [{tab_ref}] {tab_label}")

        return tab_refs

    # ---------------------------------------------------------------- layout
    def describe_layout(
        self, ref: str | None = None, window_title: str = ""
    ) -> DescribeLayoutReply:
        """Text map of a window: rows, columns, tab order and label/buddy pairs."""
        window = self._pick_window(ref, window_title)
        widgets = _candidates(window, include_containers=False)
        truncated = len(widgets) > _MAX_LAYOUT_WIDGETS
        widgets = widgets[:_MAX_LAYOUT_WIDGETS]
        reg = self._registry
        described, rows = _describe_rows(widgets)

        lines = _header_lines(window)

        _append_rows(described, lines, reg, rows)

        self._append_columns(lines, reg, rows)

        tab_refs = self._append_tab_order(lines, reg, window)

        buddies = _append_buddies(lines, reg, window)

        if truncated:
            lines.append(f"(only the first {_MAX_LAYOUT_WIDGETS} widgets are listed)")

        return {
            "text": "\n".join(lines),
            "rows": len(rows),
            "widgets": len(widgets),
            "tab_order": tab_refs,
            "buddies": [
                {
                    "label": reg.register(a, prefix=_quick.ref_prefix(a)),
                    "buddy": reg.register(b, prefix=_quick.ref_prefix(b)),
                }
                for a, b in buddies
            ],
        }

    def _window_of_ref(self, ref: str) -> Scene:
        """Return the window that shows the ref."""
        owner = self._widget(ref)
        found = owner.window()

        if found is None:
            if _quick.is_item(owner):
                raise ValueError(f"{ref} was deleted by QML; find it again")

            raise ValueError(f"Ref {ref} is not shown in a window")

        return found

    def _pick_window(self, ref: str | None, window_title: str) -> Scene:
        if ref:
            return self._window_of_ref(ref)

        app = running_app()
        windows: list[SceneObject] = [
            w for w in (top_level_widgets(app) if app else []) if w.isVisible()
        ]
        windows += _quick.quick_roots(visible_only=True)

        if window_title:
            return _window_titled(window_title, windows)

        active = active_window(app) if app else None

        if active is not None:
            return active

        if not windows:
            raise ValueError("No visible window")

        return windows[0]

    @staticmethod
    def _columns(rows: list[list[tuple[SceneObject, Rect]]]) -> list[tuple[int, list[SceneObject]]]:
        by_x: list[tuple[int, list[SceneObject]]] = []

        for row in rows:
            for w, r in row:
                for entry in by_x:
                    if abs(entry[0] - r[0]) <= _ALIGN_TOLERANCE:
                        entry[1].append(w)

                        break
                else:
                    by_x.append((r[0], [w]))

        return sorted((e for e in by_x if len(e[1]) > 1), key=lambda e: e[0])

    @staticmethod
    def _item_tab_order(root: QuickItemLike) -> list[QuickItemLike]:
        """Items reachable with Tab: follows ``nextItemInFocusChain`` from the root."""
        order: list[QuickItemLike] = []
        seen: set[int] = set()
        current = _safe_next_in_chain(root)

        while current is not None and id(current) not in seen and len(seen) < 5000:
            seen.add(id(current))

            if _safe_is_tab_stop(current):
                order.append(current)

            current = _safe_next_in_chain(current)

        return order

    @staticmethod
    def _tab_order(window: _QWidget) -> list[_QWidget]:
        """Widgets reachable with Tab, in focus-chain order."""
        policy = _Qt.FocusPolicy
        tabbable = (policy.TabFocus, policy.StrongFocus, policy.WheelFocus)

        return [
            current
            for current in focus_chain(window)
            if current.isVisible() and current.isEnabled() and current.focusPolicy() in tabbable
        ]

    # ------------------------------------------------------------- occlusion
    def occlusion(self, ref: str, grid: int = 7) -> OcclusionReply:
        """Is the widget actually visible: not hidden, not clipped, not covered?"""
        widget = self._widget(ref)

        if _quick.is_item(widget):
            return self._item_occlusion(widget, ref, grid)

        info: OcclusionReply = {"ref": ref, "class": type(widget).__name__, "z_index": 0}
        parent = widget.parentWidget()
        info["z_index"] = (
            [c for c in parent.children() if isinstance(c, _QWidget)].index(widget)
            if parent is not None
            else 0
        )

        if not widget.isVisible() or widget.width() <= 0 or widget.height() <= 0:
            info["visible"] = False
            info["reason"] = "hidden or zero size"
            info["visible_fraction"] = 0.0

            return info

        window = widget.window()
        w_rect = window_rect(widget)
        # clip by every ancestor's client area (scroll areas, tab pages, splitters ...)
        shown = _clip_to_ancestors(w_rect, widget, window)

        total = hidden = clipped = 0
        occluders: dict[int, _QWidget] = {}
        n = _grid_size(grid)

        for i in range(n):
            for j in range(n):
                px = w_rect[0] + int((i + 0.5) * w_rect[2] / n)
                py = w_rect[1] + int((j + 0.5) * w_rect[3] / n)
                total += 1

                if shown is None or not (
                    shown[0] <= px < shown[0] + shown[2] and shown[1] <= py < shown[1] + shown[3]
                ):
                    clipped += 1

                    continue

                top = window.childAt(QtCore.QPoint(px, py))

                if top is None or top is widget or widget.isAncestorOf(top):
                    continue

                if top.isAncestorOf(widget):
                    continue  # mouse-transparent overlay or the parent itself: not a cover

                hidden += 1
                occluders[id(top)] = top

        covered = hidden / total
        clipped_fraction = clipped / total
        fraction = 1.0 - covered - clipped_fraction
        info["visible"] = fraction > 0
        info["fully_visible"] = hidden == 0 and clipped == 0
        info["visible_fraction"] = round(fraction, 3)
        info["covered_fraction"] = round(covered, 3)
        info["clipped_fraction"] = round(clipped_fraction, 3)
        info["occluders"] = [self._summary(o) for o in list(occluders.values())[:5]]

        return info

    def _item_occlusion(self, item: QuickItemLike, ref: str, grid: int) -> OcclusionReply:
        """Occlusion for a QML item: ancestor ``clip``, window bounds, later-painted items."""
        info: OcclusionReply = {"ref": ref, "class": _class_name(item), "z_index": 0}
        parent = item.parentItem()
        info["z_index"] = list(parent.childItems()).index(item) if parent is not None else 0

        if not _quick.effective_visible(item) or item.width() <= 0 or item.height() <= 0:
            info["visible"] = False
            info["reason"] = "hidden or zero size"
            info["visible_fraction"] = 0.0

            return info

        window = _quick.window_of(item)

        if window is None:
            raise ValueError(f"Ref {ref} is not attached to a window")

        w_rect = window_rect(item)
        shown: Rect | None = w_rect
        anc = item.parentItem()

        while anc is not None and shown is not None:
            if anc.clip():
                shown = _intersection(shown, window_rect(anc))

            anc = anc.parentItem()

        shown = _intersection(shown, (0, 0, window.width(), window.height())) if shown else None

        # items painted after ``item`` (DFS order = stacking order) that could cover it
        window_root = _quick.root_item(window)

        if window_root is None:
            raise ValueError(f"Ref {ref} has a window without a root item")

        covers = _items_above(item, window_root)

        total = hidden = clipped = 0
        occluders: dict[int, QuickItemLike] = {}
        n = _grid_size(grid)

        for ix in range(n):
            for iy in range(n):
                px = w_rect[0] + int((ix + 0.5) * w_rect[2] / n)
                py = w_rect[1] + int((iy + 0.5) * w_rect[3] / n)
                total += 1

                if not shown or not (
                    shown[0] <= px < shown[0] + shown[2] and shown[1] <= py < shown[1] + shown[3]
                ):
                    clipped += 1

                    continue

                for cand, r in reversed(covers):
                    if r[0] <= px < r[0] + r[2] and r[1] <= py < r[1] + r[3]:
                        hidden += 1
                        occluders[id(cand)] = cand

                        break

        covered = hidden / total
        clipped_fraction = clipped / total
        fraction = 1.0 - covered - clipped_fraction
        info["visible"] = fraction > 0
        info["fully_visible"] = hidden == 0 and clipped == 0
        info["visible_fraction"] = round(fraction, 3)
        info["covered_fraction"] = round(covered, 3)
        info["clipped_fraction"] = round(clipped_fraction, 3)
        info["occluders"] = [self._summary(o) for o in list(occluders.values())[:5]]

        return info

    def _annotation_root(
        self, full_window: bool, ref: str | None
    ) -> QtWidgets.QWidget | QuickItemLike:
        """Choose the object whose contents get annotated."""
        root: SceneObject | None

        if ref:
            root = self._widget(ref)
        else:
            app = running_app()

            if app is None:
                raise ValueError("No QApplication running")

            root = active_window(app) if not full_window else None

            # Only None means missing; this type's truthiness is not guaranteed.
            if root is None:  # colint: ignore[API-006]
                windows: list[SceneObject] = [w for w in top_level_widgets(app) if w.isVisible()]
                windows += _quick.quick_roots(visible_only=True)

                if not windows:
                    raise ValueError("No visible window")

                root = windows[0]

        return root

    # ----------------------------------------------------------- screenshots
    def screenshot_annotated(
        self,
        ref: str | None = None,
        full_window: bool = False,
        max_width: int = 1920,
        max_height: int = 1080,
        format: str = "png",
        quality: int = 80,
        include_containers: bool = False,
    ) -> AnnotatedScreenshotReply:
        """Screenshot with a numbered box on each widget, plus a legend (number -> ref)."""
        root: SceneObject | None

        root = self._annotation_root(full_window, ref)

        root_w: float
        root_h: float

        if isinstance(root, _QWidget) and not _quick.is_quick_widget(root):
            pixmap = root.grab()
            origin = root.mapTo(root.window(), QtCore.QPoint(0, 0))
            root_w, root_h = root.width(), root.height()
        else:
            root = _quick.root_item(root) or root
            pixmap = _quick.grab_item(root)
            rx, ry, rw, rh = window_rect(root)
            origin = QtCore.QPoint(rx, ry)
            root_w, root_h = rw, rh

        if pixmap.isNull():
            raise ValueError("grab() returned null pixmap")

        budget = Budget()
        found = _candidates(root, include_containers=include_containers, budget=budget)
        widgets = _reading_order(found)[:_MAX_ANNOTATIONS]
        sx = pixmap.width() / max(1, root_w)
        sy = pixmap.height() / max(1, root_h)

        painter = QtGui.QPainter(pixmap)
        legend: list[LegendEntry] = []

        try:
            font = painter.font()
            font.setPixelSize(max(9, int(11 * sx)))
            font.setBold(True)
            painter.setFont(font)

            for n, w in enumerate(widgets, 1):
                r = _safe_window_rect(w)

                if r is None:
                    continue  # item died between gathering and painting; skip its box

                try:
                    obj_name = w.objectName()
                    text = _text(w)
                except RuntimeError:
                    continue

                x = int((r[0] - origin.x()) * sx)
                y = int((r[1] - origin.y()) * sy)
                bw, bh = max(1, int(r[2] * sx)), max(1, int(r[3] * sy))
                color = QtGui.QColor.fromHsv((n * 47) % 360, 220, 230)
                painter.setPen(QtGui.QPen(color, 2))
                painter.drawRect(x, y, bw - 1, bh - 1)
                tag = str(n)
                tw = painter.fontMetrics().horizontalAdvance(tag) + 6
                th = painter.fontMetrics().height() + 2
                painter.fillRect(x, y, tw, th, color)
                painter.setPen(QtGui.QColor(0, 0, 0))
                painter.drawText(x + 3, y + th - 4, tag)
                legend.append(
                    {
                        "n": n,
                        "ref": self._registry.register(w, prefix=_quick.ref_prefix(w)),
                        "class": _class_name(w),
                        "objectName": obj_name,
                        "text": text,
                    }
                )
        finally:
            painter.end()

        if pixmap.width() > max_width or pixmap.height() > max_height:
            pixmap = pixmap.scaled(
                max_width,
                max_height,
                _Qt.AspectRatioMode.KeepAspectRatio,
                _Qt.TransformationMode.SmoothTransformation,
            )

        fmt = "jpeg" if format.lower() in ("jpeg", "jpg") else "png"
        reply: AnnotatedScreenshotReply = {
            "image": _encode(pixmap, fmt, quality),
            "width": pixmap.width(),
            "height": pixmap.height(),
            "format": fmt,
            "legend": legend,
        }

        if budget.truncated:
            reply["truncated"] = True

        return reply


# ------------------------------------------------------------------ rectangles
def _rect_dict(rect: Rect) -> Geometry:
    return {"x": rect[0], "y": rect[1], "width": rect[2], "height": rect[3]}


def window_rect(widget: Scene) -> Rect:
    """Rect relative to the top-level window's client area (widgets, QML items, QWindows)."""
    if _quick.is_item(widget):
        return _quick.item_window_rect(widget)

    if _quick.is_window(widget):
        return (0, 0, widget.width(), widget.height())

    top = widget.mapTo(widget.window(), QtCore.QPoint(0, 0))

    return (top.x(), top.y(), widget.width(), widget.height())


def _screen_rect(widget: Scene) -> Rect:
    """Rect in screen (global) coordinates (widgets, QML items, QWindows)."""
    if _quick.is_item(widget):
        return _quick.item_screen_rect(widget)

    if _quick.is_window(widget):
        return _quick.window_screen_rect(widget)

    top = widget.mapToGlobal(QtCore.QPoint(0, 0))

    return (top.x(), top.y(), widget.width(), widget.height())


def _rect_fields(widget: Scene) -> RectFields:
    """``window_rect`` and ``screen_rect`` entries for a widget summary."""
    try:
        return {
            "window_rect": _rect_dict(window_rect(widget)),
            "screen_rect": _rect_dict(_screen_rect(widget)),
        }
    except RuntimeError:
        return {}


def add_rect_fields(widget: Scene, target: RectFields) -> None:
    """Add ``window_rect`` and ``screen_rect`` to ``target`` in place (none if the object died)."""
    fields = _rect_fields(widget)

    if "window_rect" in fields and "screen_rect" in fields:
        target["window_rect"] = fields["window_rect"]
        target["screen_rect"] = fields["screen_rect"]


def _safe_item_rect(item: QuickItemLike) -> Rect | None:
    """``item_window_rect``, or ``None`` (logged) for a wrapper whose C++ item died."""
    try:
        return _quick.item_window_rect(item)
    except RuntimeError:
        logger.debug("skipping a deleted '%s': its C++ item is gone", type(item).__name__)

        return None


def _safe_window_rect(widget: Scene) -> Rect | None:
    """``window_rect``, or ``None`` for a wrapper whose C++ object died mid-scene.

    Qt Quick Controls rebuild internal items while the scene renders, so a wrapper held
    across loops can outlive its C++ object (PySide2/PySide6 raise ``RuntimeError`` on use).
    """
    try:
        return window_rect(widget)
    except RuntimeError:
        logger.debug("skipping a deleted '%s': its C++ object is gone", type(widget).__name__)

        return None


def _safe_next_in_chain(item: QuickItemLike) -> QuickItemLike | None:
    """The next item of the focus chain, or ``None`` when ``item`` was deleted on the way."""
    try:
        return item.nextItemInFocusChain(True)
    except RuntimeError:
        logger.debug("focus chain ended at a deleted '%s'", type(item).__name__)

        return None


def _safe_is_tab_stop(item: QuickItemLike) -> bool:
    """Whether Tab stops on ``item``; a deleted item is not a stop."""
    try:
        return bool(item.isVisible() and item.isEnabled() and item.activeFocusOnTab())
    except RuntimeError:
        logger.debug("skipping a deleted '%s' in the tab order", type(item).__name__)

        return False


def _register_safe(registry: RefRegistry, widget: SceneObject) -> str | None:
    """A ref for ``widget``, or ``None`` when its C++ object died before it could be named."""
    try:
        return registry.register(widget, prefix=_quick.ref_prefix(widget))
    except RuntimeError:
        logger.debug("no ref for a deleted '%s'", type(widget).__name__)

        return None


def _safe_label_and_flags(widget: SceneObject) -> tuple[str, bool] | None:
    """``(label, enabled)`` of a widget or item, or ``None`` when its C++ object just died."""
    try:
        return _label(widget), bool(widget.isEnabled())
    except RuntimeError:
        logger.debug("skipping a deleted '%s': its C++ object is gone", type(widget).__name__)

        return None


def _safe_screen_rect(widget: Scene) -> Rect | None:
    """``screen_rect`` with the same dead-wrapper guard as :func:`_safe_window_rect`."""
    try:
        return _screen_rect(widget)
    except RuntimeError:
        logger.debug("skipping a deleted '%s': its C++ object is gone", type(widget).__name__)

        return None


def _intersection(a: Rect, b: Rect) -> Rect | None:
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[0] + a[2], b[0] + b[2]), min(a[1] + a[3], b[1] + b[3])

    if x2 <= x1 or y2 <= y1:
        return None

    return (x1, y1, x2 - x1, y2 - y1)


def _contains(outer: Rect, inner: Rect) -> bool:
    return (
        outer[0] <= inner[0]
        and outer[1] <= inner[1]
        and outer[0] + outer[2] >= inner[0] + inner[2]
        and outer[1] + outer[3] >= inner[1] + inner[3]
    )


def _axis_gap(a_start: int, a_len: int, b_start: int, b_len: int) -> int:
    """Distance between two 1-D spans; 0 when they touch or overlap."""
    return max(0, max(b_start - (a_start + a_len), a_start - (b_start + b_len)))


def _distance(a: Rect, b: Rect) -> float:
    return math.hypot(_axis_gap(a[0], a[2], b[0], b[2]), _axis_gap(a[1], a[3], b[1], b[3]))


def _directional(relation: str, ref: Rect, cand: Rect) -> tuple[int, int] | None:
    """``(gap, perpendicular_overlap_px)`` if ``cand`` lies in ``relation`` of ``ref``."""
    if relation == "above":
        gap = ref[1] - (cand[1] + cand[3])
        perp = min(ref[0] + ref[2], cand[0] + cand[2]) - max(ref[0], cand[0])
    elif relation == "below":
        gap = cand[1] - (ref[1] + ref[3])
        perp = min(ref[0] + ref[2], cand[0] + cand[2]) - max(ref[0], cand[0])
    elif relation == "left_of":
        gap = ref[0] - (cand[0] + cand[2])
        perp = min(ref[1] + ref[3], cand[1] + cand[3]) - max(ref[1], cand[1])
    else:  # right_of
        gap = cand[0] - (ref[0] + ref[2])
        perp = min(ref[1] + ref[3], cand[1] + cand[3]) - max(ref[1], cand[1])

    if gap < 0:
        return None

    return gap, max(0, perp)


# --------------------------------------------------------------------- widgets
def _text(widget: Scene) -> str:
    if _quick.is_item(widget):
        return _quick.item_text(widget)[:60]

    for method in ("text", "title", "currentText"):
        fn = getattr(widget, method) if hasattr(widget, method) else None

        if callable(fn):
            try:
                value = fn()
            except Exception:
                continue

            if isinstance(value, str) and value.strip():
                return redact_text(widget, value.strip())[:60]

    return ""  # colint: ignore[API-004]


def _class_name(widget: Scene) -> str:
    return _quick.item_class_name(widget) if _quick.is_item(widget) else type(widget).__name__


def _label(widget: Scene) -> str:
    name = widget.objectName()
    text = _text(widget)
    out = _class_name(widget)

    if name:
        out += f' "{name}"'

    if text:
        out += f" text={text!r}"

    return out


def _is_internal(widget: _QWidget, stop: object) -> bool:
    """True for parts of a compound control (scroll bars, viewport, line edit of a spin box)."""
    parent = widget.parentWidget()

    while parent is not None:
        if isinstance(parent, _INTERNAL_PARENTS):
            return True

        if parent is stop:
            return False

        parent = parent.parentWidget()

    return False


def _is_container(widget: _QWidget) -> bool:
    if isinstance(widget, QtWidgets.QAbstractScrollArea):
        return False

    return widget.layout() is not None or type(widget) in (_QWidget, QtWidgets.QFrame)


def _ancestors(widget: Scene) -> set[int]:
    out: set[int] = set()

    if _quick.is_item(widget):
        item = widget.parentItem()

        while item is not None:
            out.add(id(item))
            item = item.parentItem()

        return out

    if not isinstance(widget, _QWidget):
        return out  # a window has no ancestors to exclude

    parent = widget.parentWidget()

    while parent is not None:
        out.add(id(parent))
        parent = parent.parentWidget()

    return out


def item_is_internal(item: QuickItemLike, stop: object) -> bool:
    """Parts of a compound control: style backgrounds, content labels, indicators.

    Unnamed items inside a leaf control (Button, TextField...) count as internal; items
    inside containers/popups/pages do not, and neither does anything with an objectName.
    """
    chain = _quick.class_chain(item)

    if any(c.startswith(_STYLE_INTERNALS) for c in chain[:2]):
        return True

    if item.objectName():
        return False

    parent = item.parentItem()

    while parent is not None and parent is not stop:
        parent_chain = _quick.class_chain(parent)

        if "QQuickControl" in parent_chain and not any(c in parent_chain for c in _COMPOSITE):
            return True

        parent = parent.parentItem()

    return False


def _covers_pixels(item: QuickItemLike) -> bool:
    """Does the item paint opaque-ish pixels (so it can hide what is under it)?"""
    if item.opacity() < 0.5:
        return False

    chain = _quick.class_chain(item)

    if "QQuickRectangle" in chain:
        color = item.property("color")

        return bool(color is not None and hasattr(color, "alpha") and color.alpha() >= 230)

    return any(c in chain for c in ("QQuickImage", "QQuickText", "QQuickControl"))


def _item_is_container(item: QuickItemLike) -> bool:
    chain = _quick.class_chain(item)

    if "QQuickControl" in chain or "QQuickMouseArea" in chain:
        return False

    leaves = ("QQuickText", "QQuickTextInput", "QQuickTextEdit", "QQuickImage")

    if any(c in chain for c in leaves):
        return False

    # A plain Rectangle/Item with nothing visible inside is a leaf, not a container.
    return any(c.isVisible() and c.width() > 0 and c.height() > 0 for c in _quick.child_items(item))


def _item_candidates(
    root: Scene, *, include_containers: bool, skip_self: bool, budget: Budget | None = None
) -> list[QuickItemLike]:
    start = root if _quick.is_item(root) else _quick.root_item(root)

    if start is None:
        return []

    out: list[QuickItemLike] = []

    for item in _quick.iter_items(start, include_root=not skip_self):
        if budget and budget.spent():
            break

        if not _quick.is_alive(item):
            continue

        # PySide2 can briefly expose a dead QQuickItem wrapper from childItems().
        # Geometry access is the reliable liveness check for that case.
        if _safe_item_rect(item) is None:
            continue

        if not item.isVisible() or item.width() <= 0 or item.height() <= 0:
            continue

        # A named QML item is an intentional application-level target. Keeping it also
        # avoids walking a control's implementation details on PySide2.
        if item.objectName():
            out.append(item)

            continue

        if item is not start and item_is_internal(item, start):
            continue

        if not include_containers and _item_is_container(item):
            continue

        out.append(item)

    return out


def _candidates(
    root: Scene, *, include_containers: bool, skip_self: bool = True, budget: Budget | None = None
) -> list[SceneObject]:
    """Visible, non-empty widgets/items under ``root`` (and optionally ``root`` itself).

    Stops early, with ``budget.truncated`` set, when the time budget is spent.
    """
    if not isinstance(root, _QWidget) or _quick.is_quick_widget(root):
        return [
            *_item_candidates(
                root, include_containers=include_containers, skip_self=skip_self, budget=budget
            )
        ]

    out: list[SceneObject] = []

    for widget in root.findChildren(_QWidget):
        if budget and budget.spent():
            break

        if not widget.isVisible() or widget.width() <= 0 or widget.height() <= 0:
            continue

        if _is_internal(widget, root):
            continue

        if not include_containers and _is_container(widget):
            continue

        out.append(widget)

    if not skip_self and root.isVisible():
        out.insert(0, root)

    return out


def _with_rects(
    widgets: list[QtWidgets.QWidget | QuickItemLike],
) -> list[tuple[QtWidgets.QWidget | QuickItemLike, tuple[int, int, int, int]]]:
    """Pair each widget with its window rectangle."""
    measured: list[tuple[SceneObject, Rect]] = []

    for w in widgets:
        r = _safe_window_rect(w)

        if r is not None:
            measured.append((w, r))

    return measured


def _rows_of(
    widgets: list[QtWidgets.QWidget | QuickItemLike],
) -> list[list[tuple[QtWidgets.QWidget | QuickItemLike, tuple[int, int, int, int]]]]:
    """Group the widgets that have a rectangle into visual rows."""
    measured = _with_rects(widgets)

    return _group_rows(measured)


def _reading_order(widgets: list[SceneObject]) -> list[SceneObject]:
    """Row by row (top to bottom), left to right within a row."""
    rows = _rows_of(widgets)

    return [w for row in rows for w, _r in row]


def _window_title(window: Scene) -> str:
    """Return a title from either a QWidget or a Qt Quick window/item."""
    if _quick.is_item(window):
        qwin = _quick.window_of(window)

        return str(qwin.title()) if qwin is not None else ""

    if _quick.is_window(window):
        return str(window.title())

    return str(window.windowTitle())


def _group_rows(items: list[tuple[SceneObject, Rect]]) -> list[list[tuple[SceneObject, Rect]]]:
    rows: list[list[tuple[SceneObject, Rect]]] = []
    spans: list[tuple[int, int]] = []  # (top, bottom) of each row
    # Rows that can still take an item. Items come in order of their top edge, so a row that
    # ends at or above the current top overlaps nothing from here on: dropping it keeps a tall
    # column of thousands of one-item rows from costing rows x items.
    active: list[int] = []

    for item in sorted(items, key=lambda it: (it[1][1], it[1][0])):
        top, bottom = item[1][1], item[1][1] + item[1][3]
        active = [i for i in active if spans[i][1] > top]

        for i in active:
            r_top, r_bottom = spans[i]
            overlap = min(bottom, r_bottom) - max(top, r_top)

            if overlap > _ROW_OVERLAP * min(bottom - top, r_bottom - r_top):
                rows[i].append(item)
                spans[i] = (min(top, r_top), max(bottom, r_bottom))

                break
        else:
            rows.append([item])
            spans.append((top, bottom))
            active.append(len(rows) - 1)

    order = sorted(range(len(rows)), key=lambda i: spans[i][0])

    return [sorted(rows[i], key=lambda it: it[1][0]) for i in order]


def _encode(pixmap: QtGui.QPixmap, fmt: str, quality: int) -> str:
    buf = _QBuffer()
    buf.open(_QIODevice.OpenModeFlag.WriteOnly)

    if fmt == "jpeg":
        pixmap.save(buf, "JPEG", quality)
    else:
        pixmap.save(buf, "PNG")

    data = bytes(buf.data())
    buf.close()

    return base64.b64encode(data).decode("ascii")


def _grid_size(grid: int) -> int:
    """``grid`` limited to between 2 and ``MAX_OCCLUSION_GRID`` samples per side."""
    return min(max(2, grid), _MAX_OCCLUSION_GRID)


def _measure_candidates(
    budget: Budget, pool: list[QtWidgets.QWidget | QuickItemLike]
) -> list[tuple[QtWidgets.QWidget | QuickItemLike, tuple[int, int, int, int]]]:
    """Pair candidates with their screen rectangles until the budget runs out."""
    measured: list[tuple[SceneObject, Rect]] = []

    for cand in pool:
        if budget.spent():
            break

        c_rect = _safe_screen_rect(cand)

        if c_rect is not None:  # None: wrapper died mid-scene (QML controls rebuild internals)
            measured.append((cand, c_rect))

    return measured


def _measure_and_describe(
    widgets: list[QtWidgets.QWidget | QuickItemLike],
) -> tuple[
    dict[int, tuple[str, bool]],
    list[tuple[QtWidgets.QWidget | QuickItemLike, tuple[int, int, int, int]]],
]:
    """Collect the rectangle and label of every usable widget."""
    measured: list[tuple[SceneObject, Rect]] = []
    described: dict[int, tuple[str, bool]] = {}

    for w in widgets:
        r = _safe_window_rect(w)
        info = _safe_label_and_flags(w) if r is not None else None

        if r is not None and info is not None:
            measured.append((w, r))
            described[id(w)] = info

    return described, measured


def _describe_rows(
    widgets: list[QtWidgets.QWidget | QuickItemLike],
) -> tuple[
    dict[int, tuple[str, bool]],
    list[list[tuple[QtWidgets.QWidget | QuickItemLike, tuple[int, int, int, int]]]],
]:
    """Label the measured widgets and group them into rows."""
    described, measured = _measure_and_describe(widgets)

    rows = _group_rows(measured)

    return described, rows


def _append_rows(
    described: dict[int, tuple[str, bool]],
    lines: list[str],
    reg: RefRegistry,
    rows: list[list[tuple[QtWidgets.QWidget | QuickItemLike, tuple[int, int, int, int]]]],
) -> None:
    """Append the row-by-row layout to the report."""
    lines.append(f"Rows ({len(rows)}), top to bottom; each widget shows x,y WxH in the window:")

    for i, row in enumerate(rows, 1):
        top = min(r[1] for _w, r in row)
        bottom = max(r[1] + r[3] for _w, r in row)
        lines.append(f"  Row {i} (y {top}..{bottom}):")

        for w, r in row:
            row_label, enabled = described[id(w)]
            flags = "" if enabled else " [disabled]"
            w_ref = _register_safe(reg, w)

            if w_ref is None:
                continue

            lines.append(f"    [{w_ref}] {row_label} @{r[0]},{r[1]} {r[2]}x{r[3]}{flags}")


def _append_buddies(
    lines: list[str], reg: RefRegistry, window: QtWidgets.QWidget | QuickItemLike | WindowLike
) -> list[tuple[QtWidgets.QLabel, QtWidgets.QWidget]]:
    """Append the label buddies and return them."""
    buddies: list[tuple[_QLabel, _QWidget]] = []

    for w in (
        window.findChildren(_QLabel)
        if isinstance(window, _QWidget) and not _quick.is_quick_widget(window)
        else []
    ):
        buddy = optional(w.buddy())

        if buddy is not None and w.isVisible():
            buddies.append((w, buddy))

    if buddies:
        lines.append("Label -> buddy:")

        for label, buddy in buddies:
            label_ref = reg.register(label, prefix=_quick.ref_prefix(label))
            lines.append(
                f"  [{label_ref}] {_text(label)!r} -> "
                f"[{reg.register(buddy, prefix=_quick.ref_prefix(buddy))}] {_label(buddy)}"
            )

    return buddies


def _window_titled(window_title: str, windows: list[QtWidgets.QWidget | QuickItemLike]) -> Scene:
    """Return the first window whose title contains the text."""
    needle = window_title.casefold()

    for w in windows:
        title = _window_title(w)

        if needle in title.casefold():
            return w

    raise ValueError(f"No visible window with title containing {window_title!r}")


def _clip_to_ancestors(
    w_rect: tuple[int, int, int, int], widget: QtWidgets.QWidget, window: QtWidgets.QWidget
) -> tuple[int, int, int, int] | None:
    """Clip the widget's rectangle to its ancestors and window."""
    shown: Rect | None = w_rect
    clip = window.rect()
    anc = widget.parentWidget()

    while anc is not None and shown is not None:
        a_rect = window_rect(anc)
        shown = _intersection(shown, a_rect)
        anc = anc.parentWidget()

    return _intersection(shown, (0, 0, clip.width(), clip.height())) if shown else None


def _relative_ids(item: QuickItemLike) -> set[int]:
    """Return the ids of the item's ancestors and descendants."""
    ancestors = _ancestors(item)
    descendants = {id(i) for i in _quick.iter_items(item, include_root=False)}

    return descendants.union(ancestors)


def _visible_rect(item: QuickItemLike) -> tuple[int, int, int, int] | None:
    """Return the window rectangle of a live, visible item."""
    try:
        if not _quick.is_alive(item) or not _quick.effective_visible(item):
            return None

        return window_rect(item)
    except RuntimeError:
        return None  # item deleted mid-scene; it cannot cover anything


def _covering_items(
    item: QuickItemLike, order: list[QuickItemLike]
) -> list[tuple[QuickItemLike, tuple[int, int, int, int]]]:
    """Return the later-painted items that are not relatives."""
    position = {id(i): n for n, i in enumerate(order)}
    mine = position.get(id(item), 0)
    relatives = _relative_ids(item)

    return [
        (i, r)
        for i in order[mine + 1 :]
        if id(i) not in relatives and (r := _visible_rect(i)) is not None and _covers_pixels(i)
    ]


def _items_above(
    item: QuickItemLike, window_root: QuickItemLike
) -> list[tuple[QuickItemLike, tuple[int, int, int, int]]]:
    """Return the items painted over the item, with their rectangles."""
    order = list(_quick.iter_items(window_root))

    return _covering_items(item, order)


def _named_refs(
    reg: RefRegistry, tab: list[QtWidgets.QWidget | QuickItemLike]
) -> list[tuple[str, str]]:
    """Register each widget and pair its ref with its label."""
    named: list[tuple[str, str]] = []

    for w in tab:
        tab_ref = _register_safe(reg, w)
        tab_info = _safe_label_and_flags(w)

        if tab_ref is not None and tab_info is not None:
            named.append((tab_ref, tab_info[0]))

    return named


def _header_lines(window: QtWidgets.QWidget | QuickItemLike | WindowLike) -> list[str]:
    """Start the report with the window's class, title and size."""
    if isinstance(window, _QWidget) and not _quick.is_quick_widget(window):
        title = window.windowTitle()
        lines = [f'Window {type(window).__name__} "{title}" {window.width()}x{window.height()}']
    else:
        title = _window_title(window)
        lines = [f'Window {_class_name(window)} "{title}" {_quick.size_text(window)} (QML)']

    return lines
