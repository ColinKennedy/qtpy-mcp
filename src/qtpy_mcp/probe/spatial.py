"""Spatial understanding: where widgets are, what is next to what, what covers what.

Provides window/screen rectangles, relation search ("the button below the name field"),
neighbours with pixel gaps, a text layout map, occlusion checks and numbered-box
annotated screenshots.

Runs inside the target app: standard library + Qt.py only. This module must not import
``finder`` or ``introspector`` at import time (they import it).
"""

from __future__ import annotations

import base64
import math
import re
from typing import Any

from qtpy_mcp.probe._qt import QtCore, QtGui, QtWidgets, scoped
from qtpy_mcp.probe.ref_registry import RefRegistry

QWidget = QtWidgets.QWidget
QLabel = QtWidgets.QLabel
QBuffer = QtCore.QBuffer
QIODevice = scoped(QtCore.QIODevice)
Qt = scoped(QtCore.Qt)

RELATIONS = (
    "above",
    "below",
    "left_of",
    "right_of",
    "inside",
    "contains",
    "overlaps",
    "nearest",
)
DIRECTIONS = ("above", "below", "left_of", "right_of")
MAX_LAYOUT_WIDGETS = 300
MAX_ANNOTATIONS = 150
ROW_OVERLAP = 0.5  # share of the shorter widget's height that must overlap a row
ALIGN_TOLERANCE = 2  # px for "same left edge" columns
_REF = re.compile(r"^[A-Za-z]+\d+$")

# Rect = (x, y, width, height)
Rect = tuple[int, int, int, int]


# ------------------------------------------------------------------ rectangles
def _rect_dict(rect: Rect) -> dict[str, int]:
    return {"x": rect[0], "y": rect[1], "width": rect[2], "height": rect[3]}


def window_rect(widget: Any) -> Rect:
    """Rect relative to the widget's top-level window's client area."""
    top = widget.mapTo(widget.window(), QtCore.QPoint(0, 0))
    return (top.x(), top.y(), widget.width(), widget.height())


def screen_rect(widget: Any) -> Rect:
    """Rect in screen (global) coordinates."""
    top = widget.mapToGlobal(QtCore.QPoint(0, 0))
    return (top.x(), top.y(), widget.width(), widget.height())


def rect_fields(widget: Any) -> dict[str, dict[str, int]]:
    """``window_rect`` and ``screen_rect`` entries for a widget summary."""
    try:
        return {
            "window_rect": _rect_dict(window_rect(widget)),
            "screen_rect": _rect_dict(screen_rect(widget)),
        }
    except RuntimeError:
        return {}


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
def _text(widget: Any) -> str:
    for method in ("text", "title", "currentText"):
        fn = getattr(widget, method, None)
        if callable(fn):
            try:
                value = fn()
            except Exception:
                continue
            if isinstance(value, str) and value.strip():
                return value.strip()[:60]
    return ""


def _label(widget: Any) -> str:
    name = widget.objectName()
    text = _text(widget)
    out = type(widget).__name__
    if name:
        out += f' "{name}"'
    if text:
        out += f" text={text!r}"
    return out


_INTERNAL_PARENTS = (
    QtWidgets.QAbstractScrollArea,
    QtWidgets.QAbstractSpinBox,
    QtWidgets.QComboBox,
    QtWidgets.QTabBar,
    QtWidgets.QAbstractButton,
    QtWidgets.QLineEdit,
)


def _is_internal(widget: Any, stop: Any) -> bool:
    """True for parts of a compound control (scroll bars, viewport, line edit of a spin box)."""
    parent = widget.parentWidget()
    while parent is not None:
        if isinstance(parent, _INTERNAL_PARENTS):
            return True
        if parent is stop:
            return False
        parent = parent.parentWidget()
    return False


def _is_container(widget: Any) -> bool:
    if isinstance(widget, QtWidgets.QAbstractScrollArea):
        return False
    return widget.layout() is not None or type(widget) in (QWidget, QtWidgets.QFrame)


def _ancestors(widget: Any) -> set[int]:
    out: set[int] = set()
    parent = widget.parentWidget()
    while parent is not None:
        out.add(id(parent))
        parent = parent.parentWidget()
    return out


def _candidates(root: Any, *, include_containers: bool, skip_self: bool = True) -> list[Any]:
    """Visible, non-empty widgets under ``root`` (and optionally ``root`` itself)."""
    out: list[Any] = []
    for widget in root.findChildren(QWidget):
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


def _reading_order(widgets: list[Any]) -> list[Any]:
    """Row by row (top to bottom), left to right within a row."""
    rows = _group_rows([(w, window_rect(w)) for w in widgets])
    return [w for row in rows for w, _r in row]


def _group_rows(items: list[tuple[Any, Rect]]) -> list[list[tuple[Any, Rect]]]:
    rows: list[list[tuple[Any, Rect]]] = []
    spans: list[tuple[int, int]] = []  # (top, bottom) of each row
    for item in sorted(items, key=lambda it: (it[1][1], it[1][0])):
        top, bottom = item[1][1], item[1][1] + item[1][3]
        for i, (r_top, r_bottom) in enumerate(spans):
            overlap = min(bottom, r_bottom) - max(top, r_top)
            if overlap > ROW_OVERLAP * min(bottom - top, r_bottom - r_top):
                rows[i].append(item)
                spans[i] = (min(top, r_top), max(bottom, r_bottom))
                break
        else:
            rows.append([item])
            spans.append((top, bottom))
    order = sorted(range(len(rows)), key=lambda i: spans[i][0])
    return [sorted(rows[i], key=lambda it: it[1][0]) for i in order]


def _encode(pixmap: Any, fmt: str, quality: int) -> str:
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    if fmt == "jpeg":
        pixmap.save(buf, "JPEG", quality)
    else:
        pixmap.save(buf, "PNG")
    data = bytes(buf.data())
    buf.close()
    return base64.b64encode(data).decode("ascii")


class SpatialInspector:
    """Relations, neighbours, layout maps, occlusion and annotated screenshots."""

    def __init__(self, registry: RefRegistry, finder: Any) -> None:
        self._registry = registry
        self._finder = finder

    # --------------------------------------------------------------- helpers
    def _widget(self, ref: str) -> Any:
        obj = self._registry.resolve_or_raise(ref)
        if not isinstance(obj, QWidget):
            raise ValueError(f"Ref {ref} is not a QWidget")
        return obj

    def _resolve_to(self, to: str) -> Any:
        """``to`` is a ref (w12) or a free-text description of the reference widget."""
        if not to:
            raise ValueError("'to' is required: a ref (e.g. w12) or a description")
        if _REF.match(to) and self._registry.resolve(to) is not None:
            return self._widget(to)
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
        return hits[0][0]

    def _summary(self, widget: Any) -> dict[str, Any]:
        from qtpy_mcp.probe.finder import _summary

        return _summary(self._registry.register(widget, prefix="w"), widget)

    # ------------------------------------------------------------- relations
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
    ) -> dict[str, Any]:
        """Widgets in ``relation`` to the reference ``to``, nearest first, with pixel gaps."""
        if relation not in RELATIONS:
            raise ValueError(f"relation must be one of {RELATIONS}")
        ref_widget = self._resolve_to(to)
        ref_rect = screen_rect(ref_widget)
        window = ref_widget.window()
        filtered = bool(describe or window_title or class_name or object_name)

        if filtered:
            allowed = {
                id(h[0]): h[1]
                for h in self._finder._search(
                    describe=describe,
                    window_title=window_title,
                    class_name=class_name,
                    object_name=object_name,
                    search_fields=search_fields,
                    min_score=min_score,
                    visible_only=visible_only,
                    root_ref=root_ref or self._registry.register(window, prefix="w"),
                )
            }
            pool = [w for w in [window, *window.findChildren(QWidget)] if id(w) in allowed]
        else:
            containers = include_containers or relation == "contains"
            pool = _candidates(window, include_containers=containers, skip_self=False)

        ref_ancestors = _ancestors(ref_widget)
        ranked: list[tuple[tuple[float, ...], Any, dict[str, Any]]] = []
        for cand in pool:
            if cand is ref_widget:
                continue
            c_rect = screen_rect(cand)
            is_ancestor = id(cand) in ref_ancestors
            is_descendant = id(ref_widget) in _ancestors(cand)
            info: dict[str, Any] = {"relation": relation}
            if relation in DIRECTIONS:
                if is_ancestor or is_descendant:
                    continue
                hit = _directional(relation, ref_rect, c_rect)
                if hit is None:
                    continue
                gap, perp = hit
                info.update(gap=gap, aligned=perp > 0)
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
        out = []
        for _key, cand, info in ranked[:max_results]:
            item = self._summary(cand)
            item.update(info)
            out.append(item)
        return {
            "widgets": out,
            "count": len(out),
            "relation": relation,
            "reference": self._summary(ref_widget),
        }

    def neighbors(self, ref: str, include_containers: bool = False) -> dict[str, Any]:
        """Closest widget in each direction, with the pixel gap."""
        widget = self._widget(ref)
        result: dict[str, Any] = {"reference": self._summary(widget)}
        for direction in DIRECTIONS:
            found = self.find_relative(
                direction, ref, max_results=1, include_containers=include_containers
            )["widgets"]
            result[direction] = found[0] if found else None
        return result

    # ---------------------------------------------------------------- layout
    def describe_layout(self, ref: str | None = None, window_title: str = "") -> dict[str, Any]:
        """Text map of a window: rows, columns, tab order and label/buddy pairs."""
        window = self._pick_window(ref, window_title)
        widgets = _candidates(window, include_containers=False)
        truncated = len(widgets) > MAX_LAYOUT_WIDGETS
        widgets = widgets[:MAX_LAYOUT_WIDGETS]
        reg = self._registry
        rows = _group_rows([(w, window_rect(w)) for w in widgets])

        title = window.windowTitle()
        lines = [f'Window {type(window).__name__} "{title}" {window.width()}x{window.height()}']
        lines.append(f"Rows ({len(rows)}), top to bottom; each widget shows x,y WxH in the window:")
        for i, row in enumerate(rows, 1):
            top = min(r[1] for _w, r in row)
            bottom = max(r[1] + r[3] for _w, r in row)
            lines.append(f"  Row {i} (y {top}..{bottom}):")
            for w, r in row:
                flags = "" if w.isEnabled() else " [disabled]"
                lines.append(
                    f"    [{reg.register(w, prefix='w')}] {_label(w)} "
                    f"@{r[0]},{r[1]} {r[2]}x{r[3]}{flags}"
                )

        columns = self._columns(rows)
        if columns:
            lines.append("Columns (widgets sharing a left edge):")
            for x, members in columns:
                refs = ", ".join(reg.register(w, prefix="w") for w in members)
                lines.append(f"  x={x}: {refs}")

        tab = self._tab_order(window)
        if tab:
            lines.append("Tab order:")
            for n, w in enumerate(tab, 1):
                lines.append(f"  {n}. [{reg.register(w, prefix='w')}] {_label(w)}")

        buddies = []
        for w in window.findChildren(QLabel):
            buddy = w.buddy()
            if buddy is not None and w.isVisible():
                buddies.append((w, buddy))
        if buddies:
            lines.append("Label -> buddy:")
            for label, buddy in buddies:
                lines.append(
                    f"  [{reg.register(label, prefix='w')}] {_text(label)!r} -> "
                    f"[{reg.register(buddy, prefix='w')}] {_label(buddy)}"
                )
        if truncated:
            lines.append(f"(only the first {MAX_LAYOUT_WIDGETS} widgets are listed)")
        return {
            "text": "\n".join(lines),
            "rows": len(rows),
            "widgets": len(widgets),
            "tab_order": [reg.register(w, prefix="w") for w in tab],
            "buddies": [
                {"label": reg.register(a, prefix="w"), "buddy": reg.register(b, prefix="w")}
                for a, b in buddies
            ],
        }

    def _pick_window(self, ref: str | None, window_title: str) -> Any:
        if ref:
            return self._widget(ref).window()
        app = QtWidgets.QApplication.instance()
        windows = [w for w in (app.topLevelWidgets() if app else []) if w.isVisible()]
        if window_title:
            needle = window_title.casefold()
            for w in windows:
                if needle in w.windowTitle().casefold():
                    return w
            raise ValueError(f"No visible window with title containing {window_title!r}")
        active = app.activeWindow() if app else None
        if active is not None:
            return active
        if not windows:
            raise ValueError("No visible window")
        return windows[0]

    @staticmethod
    def _columns(rows: list[list[tuple[Any, Rect]]]) -> list[tuple[int, list[Any]]]:
        by_x: list[tuple[int, list[Any]]] = []
        for row in rows:
            for w, r in row:
                for entry in by_x:
                    if abs(entry[0] - r[0]) <= ALIGN_TOLERANCE:
                        entry[1].append(w)
                        break
                else:
                    by_x.append((r[0], [w]))
        return sorted((e for e in by_x if len(e[1]) > 1), key=lambda e: e[0])

    @staticmethod
    def _tab_order(window: Any) -> list[Any]:
        """Widgets reachable with Tab, in focus-chain order."""
        policy = Qt.FocusPolicy
        tabbable = (policy.TabFocus, policy.StrongFocus, policy.WheelFocus)
        order: list[Any] = []
        seen: set[int] = set()
        current = window.nextInFocusChain()
        guard = 0
        while current is not None and id(current) not in seen and guard < 5000:
            seen.add(id(current))
            guard += 1
            if (
                current.isVisible()
                and current.isEnabled()
                and current.focusPolicy() in tabbable
                and (current is window or window.isAncestorOf(current))
            ):
                order.append(current)
            current = current.nextInFocusChain()
        return order

    # ------------------------------------------------------------- occlusion
    def occlusion(self, ref: str, grid: int = 7) -> dict[str, Any]:
        """Is the widget actually visible: not hidden, not clipped, not covered?"""
        widget = self._widget(ref)
        info: dict[str, Any] = {"ref": ref, "class": type(widget).__name__}
        parent = widget.parentWidget()
        info["z_index"] = (
            [c for c in parent.children() if isinstance(c, QWidget)].index(widget)
            if parent is not None
            else 0
        )
        if not widget.isVisible() or widget.width() <= 0 or widget.height() <= 0:
            info.update(visible=False, reason="hidden or zero size", visible_fraction=0.0)
            return info

        window = widget.window()
        w_rect = window_rect(widget)
        # clip by every ancestor's client area (scroll areas, tab pages, splitters ...)
        shown: Rect | None = w_rect
        clip = window.rect()
        anc = widget.parentWidget()
        while anc is not None and shown is not None:
            a_rect = window_rect(anc)
            shown = _intersection(shown, a_rect)
            anc = anc.parentWidget()
        shown = _intersection(shown, (0, 0, clip.width(), clip.height())) if shown else None

        total = hidden = clipped = 0
        occluders: dict[int, Any] = {}
        n = max(2, grid)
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
        info.update(
            visible=fraction > 0,
            fully_visible=hidden == 0 and clipped == 0,
            visible_fraction=round(fraction, 3),
            covered_fraction=round(covered, 3),
            clipped_fraction=round(clipped_fraction, 3),
            occluders=[self._summary(o) for o in list(occluders.values())[:5]],
        )
        return info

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
    ) -> dict[str, Any]:
        """Screenshot with a numbered box on each widget, plus a legend (number -> ref)."""
        if ref:
            root = self._widget(ref)
        else:
            app = QtWidgets.QApplication.instance()
            if app is None:
                raise ValueError("No QApplication running")
            root = app.activeWindow() if not full_window else None
            if root is None:
                windows = [w for w in app.topLevelWidgets() if w.isVisible()]
                if not windows:
                    raise ValueError("No visible window")
                root = windows[0]
        pixmap = root.grab()
        if pixmap.isNull():
            raise ValueError("grab() returned null pixmap")

        origin = root.mapTo(root.window(), QtCore.QPoint(0, 0))
        found = _candidates(root, include_containers=include_containers)
        widgets = _reading_order(found)[:MAX_ANNOTATIONS]
        sx = pixmap.width() / max(1, root.width())
        sy = pixmap.height() / max(1, root.height())

        painter = QtGui.QPainter(pixmap)
        legend = []
        try:
            font = painter.font()
            font.setPixelSize(max(9, int(11 * sx)))
            font.setBold(True)
            painter.setFont(font)
            for n, w in enumerate(widgets, 1):
                r = window_rect(w)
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
                        "ref": self._registry.register(w, prefix="w"),
                        "class": type(w).__name__,
                        "objectName": w.objectName(),
                        "text": _text(w),
                    }
                )
        finally:
            painter.end()

        if pixmap.width() > max_width or pixmap.height() > max_height:
            pixmap = pixmap.scaled(
                max_width,
                max_height,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        fmt = "jpeg" if format.lower() in ("jpeg", "jpg") else "png"
        return {
            "image": _encode(pixmap, fmt, quality),
            "width": pixmap.width(),
            "height": pixmap.height(),
            "format": fmt,
            "legend": legend,
        }
