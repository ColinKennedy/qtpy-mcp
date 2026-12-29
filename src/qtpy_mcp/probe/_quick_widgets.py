"""Qt Quick (QML) actions for the higher-level tools: views, controls, popups, waits, signals.

Private companion of :mod:`qtpy_mcp.probe._quick_input`. Everything here works on live
``QQuickItem`` / ``QQuickPopup`` objects through their QML properties and methods
(``QQmlExpression``) plus real pointer events from ``QuickInput`` where the user would click.

NOTE: the item/popup lookups here are private stand-ins for the shared QML helpers in
``probe/_quick.py`` (another branch); unify later.
"""

from __future__ import annotations

import json
import logging
import math
import time
from collections.abc import Sequence
from typing import TypeGuard

from qtpy_mcp.json_types import JsonList, JsonObject, as_float, as_int, to_float, to_int
from qtpy_mcp.probe import _quick
from qtpy_mcp.probe import _quick_input as qi
from qtpy_mcp.probe._limits import MAX_STEPS
from qtpy_mcp.probe._qt import QtCore, QtWidgets
from qtpy_mcp.probe._quick_protocols import (
    QtObjectLike,
    QuickItemLike,
    QuickWindowLike,
    SignalSpyLike,
)
from qtpy_mcp.probe.redaction import redact_text
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.reply_types import (
    AnimationInfo,
    ContainerReply,
    FlickValues,
    ItemViewReply,
    MenuEntry,
    MenuPathReply,
    PopupClickReply,
    PopupInfo,
    QmlViewCell,
    QmlViewFindReply,
    QmlViewMatch,
    QmlViewReadReply,
    QmlViewSelectedReply,
    QmlViewSelectReply,
    SetValueReply,
    TooltipReply,
    TriggerActionReply,
)

_log = logging.getLogger(__name__)

_SCAN_LIMIT = 2000
_NUMBER_MODEL_NOTE = (
    "The model is a number, so it has no row data: a model match is a row index, not the text "
    "a delegate shows. find tries the model first and reads delegate text only when nothing "
    "matched (source says which); read lists the indexes."
)


# Controls that "scroll" by changing an index or a position instead of moving a Flickable: a
# wheel event does nothing to them (PathView and ScrollBar ignore it, SwipeView and Tumbler
# keep their own list internal), so ``qt_scroll`` steps them directly.
_STEPPED = ("PathView", "SwipeView", "Tumbler", "ScrollBar")
_SCROLLBAR_DEFAULT_STEP = 0.1


_TEXT_ROLES = ("display", "text", "name", "title", "label", "fileName", "edit")


_CHECKED, _UNCHECKED = 2, 0  # Qt.CheckState values; a tristate CheckBox also has 1 (partial)
_MAX_CHECK_CLICKS = 3


_DIAL_MAX_ARC = 90.0  # degrees per click
_DEFAULT_DIAL_START, _DEFAULT_DIAL_END = -140.0, 140.0  # Qt's own default sweep, in degrees


_MAX_SETTLE_STEPS = 5


class _PythonSignalSpy:
    """A ``QSignalSpy`` stand-in for bindings without QtTest (Maya's PySide6 ships none).

    It connects to the signal by its meta-method signature, which works for signals declared in
    QML, and records every emission's arguments. PyQt has no string-based ``QObject.connect``;
    it exposes a QML-declared signal as an attribute of the object instead.
    """

    def __init__(self, obj: QtObjectLike, name: str, signature: str) -> None:
        self._records: list[tuple[object, ...]] = []

        if hasattr(QtCore.QObject, "connect"):
            QtCore.QObject.connect(obj, "2" + signature, self._record)  # type: ignore[call-overload]
        elif hasattr(obj, name):
            getattr(obj, name).connect(self._record)
        else:
            raise ValueError(f"Cannot connect to {type(obj).__name__}.{name} in this binding")

    def _record(self, *args: object) -> None:
        self._records.append(args)

    def count(self) -> int:
        return len(self._records)

    def at(self, index: int) -> Sequence[object]:
        return self._records[index]


# ----------------------------------------------------------------- flickables


def flickable_of(obj: QtObjectLike) -> QuickItemLike | None:
    """The nearest Flickable (ListView, GridView, TableView, ScrollView content...) at/above."""
    current: QuickItemLike | None = None

    if _quick.is_item(obj):
        current = obj
    elif not _quick.is_quick_window(obj) and hasattr(obj, "parentItem"):
        current = obj.parentItem()

    while current is not None:
        if _quick.is_type(current, "Flickable"):
            return current

        if _quick.is_type(current, "ScrollView"):
            # A Controls ScrollView is a Pane; the Flickable it scrolls is its contentItem.
            inner = _quick.item_property(current, "contentItem")

            if inner is not None and _quick.is_type(inner, "Flickable"):
                return inner

        current = current.parentItem()

    return None


def stepper_of(obj: QtObjectLike) -> QuickItemLike | None:
    """Return the PathView, SwipeView, Tumbler or ScrollBar at or above ``obj``.

    None is found if a plain scrollable (a Flickable that is not the inside of one of those) comes
    first.
    """
    current: QuickItemLike | None = None

    if _quick.is_item(obj):
        current = obj
    elif not _quick.is_quick_window(obj) and hasattr(obj, "parentItem"):
        current = obj.parentItem()

    while current is not None:
        parent = current.parentItem()
        # The list inside a Tumbler or SwipeView (a PathView or ListView) is theirs, not a scroller.
        inside = parent is not None and _quick.is_type(
            parent, "Tumbler", "TumblerView", "SwipeView"
        )

        if _quick.is_type(current, *_STEPPED) and not (
            inside and _quick.is_type(current, "PathView")
        ):
            return current

        if _quick.is_type(current, "Flickable", "ScrollView") and not inside:
            return None  # a real scrollable: wheel / flick it as usual

        current = parent

    return None


def _stepper_value(control: QuickItemLike) -> float:
    """What ``qt_scroll`` moves: ``position`` of a ScrollBar, ``currentIndex`` of the others."""
    name = "position" if _quick.is_type(control, "ScrollBar") else "currentIndex"

    return to_float(control.property(name))


def _require_item_count(control: QuickItemLike) -> int:
    """Return the control's item count, rejecting an empty one."""
    count = to_int(control.property("count"))

    if count <= 0:
        raise ValueError(f"{_quick.qml_type(control)} has no items to scroll through")

    return count


def _target_index(control: QuickItemLike, notches: int, to: str | None, row: int | None) -> int:
    count = _require_item_count(control)

    # An empty string is a value of its own here, not the same as None.
    if to is not None:  # colint: ignore[API-006]
        if to not in ("top", "bottom", "left", "right", "start", "end"):
            raise ValueError("to must be one of top, bottom, left, right, start, end")

        return 0 if to in ("top", "left", "start") else count - 1

    wanted = to_int(control.property("currentIndex")) + notches if row is None else int(row)

    # Zero is a valid value here, not the same as None.
    if row is not None and not 0 <= wanted < count:  # colint: ignore[API-006]
        raise ValueError(f"Row {row} out of range ({_quick.qml_type(control)} has {count} items)")

    # A PathView is a loop; a Tumbler loops when ``wrap`` is set; a SwipeView stops at its ends.
    loops = _quick.is_type(control, "PathView") or bool(control.property("wrap"))

    return wanted % count if loops and row is None else max(0, min(count - 1, wanted))


def step_scroll(
    control: QuickItemLike, notches: int, to: str | None, row: int | None
) -> tuple[float, float]:
    """Scroll ``control`` by ``notches`` (positive = forward), to an end, or to ``row``.

    Returns the value before and after (see :func:`_stepper_value`).
    """
    before = _stepper_value(control)

    if _quick.is_type(control, "ScrollBar"):
        # Zero is a valid value here, not the same as None.
        if row is not None:  # colint: ignore[API-006]
            raise ValueError("A ScrollBar has no rows; give dx/dy or to=")

        size = to_float(control.property("size"))
        last = max(0.0, 1.0 - size)

        # An empty string is a value of its own here, not the same as None.
        if to is not None:  # colint: ignore[API-006]
            if to not in ("top", "bottom", "left", "right", "start", "end"):
                raise ValueError("to must be one of top, bottom, left, right, start, end")

            wanted = 0.0 if to in ("top", "left", "start") else last
        else:
            step = to_float(control.property("stepSize")) or _SCROLLBAR_DEFAULT_STEP
            wanted = min(max(before + notches * step, 0.0), last)

        control.setProperty("position", wanted)
    else:
        index = _target_index(control, notches, to, row)
        control.setProperty("currentIndex", index)

    qi.pump(30)

    return before, _stepper_value(control)


def flick_values(flick: QuickItemLike | None) -> FlickValues | None:
    # Safe to call in any state is this function's contract.
    if not flick:  # colint: ignore[API-001]
        return None

    return {
        "x": round(to_float(flick.property("contentX")), 2),
        "y": round(to_float(flick.property("contentY")), 2),
        "max_x": round(max(0.0, to_float(flick.property("contentWidth")) - flick.width()), 2),
        "max_y": round(max(0.0, to_float(flick.property("contentHeight")) - flick.height()), 2),
    }


def flick_to(flick: QuickItemLike, to: str) -> None:
    if to not in ("top", "bottom", "left", "right", "start", "end"):
        raise ValueError("to must be one of top, bottom, left, right, start, end")

    vertical = to in ("top", "bottom", "start", "end")
    prop = "contentY" if vertical else "contentX"
    origin = to_float(flick.property("originY" if vertical else "originX"))
    extent = to_float(flick.property("contentHeight" if vertical else "contentWidth"))
    size = flick.height() if vertical else flick.width()
    at_start = to in ("top", "left", "start")

    if not at_start and _quick.is_type(flick, "ListView", "GridView"):
        # Delegates are created lazily, so contentHeight is only an estimate until the end
        # has been positioned; the view method makes the estimate exact.
        _quick.qml_eval(flick, "positionViewAtEnd()")
    else:
        flick.setProperty(prop, origin if at_start else origin + max(0.0, extent - size))

    qi.pump(30)


def flick_set(flick: QuickItemLike, x: float | None, y: float | None) -> None:
    """Scroll to ``x``/``y``, clamped to the content.

    A Flickable accepts any ``contentY`` written to it and would then show an empty area past its
    end.
    """
    for axis, wanted, size in (("X", x, flick.width()), ("Y", y, flick.height())):
        if wanted is None:
            continue

        extent = to_float(flick.property("contentWidth" if axis == "X" else "contentHeight"))
        origin = to_float(flick.property(f"origin{axis}"))
        flick.setProperty(
            f"content{axis}", min(max(wanted, origin), origin + max(0.0, extent - size))
        )


def flick_into_view(
    flick: QuickItemLike, obj: QuickItemLike, row: int | None, text: str | None
) -> None:
    # Zero, False and empty values differ from None here.
    if row is not None or text is not None:  # colint: ignore[API-006]
        index = row if row is not None else _row_for_text(flick, str(text))
        _position_at(flick, index)

        return

    item = obj
    content = _quick.item_property(flick, "contentItem")

    if content is None:
        raise ValueError(f"{_quick.qml_type(flick)} has no contentItem")

    pos = content.mapFromItem(item, QtCore.QPointF(0, 0))

    for axis, size_attr, item_size in (("X", flick.width(), item.width()),
                                       ("Y", flick.height(), item.height())):  # fmt: skip
        start = pos.x() if axis == "X" else pos.y()
        current = to_float(flick.property(f"content{axis}"))

        if start < current:
            flick.setProperty(f"content{axis}", start)
        elif start + item_size > current + size_attr:
            flick.setProperty(f"content{axis}", start + item_size - size_attr)

    qi.pump(30)


# ------------------------------------------------------------- views/delegates


def _view_of(item: QtObjectLike) -> QuickItemLike:
    """The ListView/GridView/TableView at or above ``item``."""
    current = item if _quick.is_item(item) else None

    while current is not None:
        if _quick.is_type(current, "ListView", "GridView", "TableView", "Repeater", "PathView"):
            return current

        current = current.parentItem()

    raise ValueError(f"{_quick.qml_type(item)} is not (inside) a ListView/GridView/TableView")


def _columns(view: QuickItemLike) -> int:
    """Columns of a TableView; of a GridView laid out left to right, the cells that fit a row."""
    declared = as_int(view.property("columns"))

    if declared or not _quick.is_type(view, "GridView"):
        return declared or 1

    cell = to_float(view.property("cellWidth"))
    left_to_right = _quick.qml_eval(view, "flow === 0") is True  # GridView.FlowLeftToRight

    return max(1, int(view.width() // cell)) if cell > 0 and left_to_right else 1


def _row_count(view: QuickItemLike) -> int:
    if _quick.is_type(view, "TableView"):
        return as_int(view.property("rows"))

    return as_int(view.property("count"))


def _read_rows(column: int, limit: int, model: QtCore.QAbstractItemModel) -> list[object]:
    """Read up to ``limit`` rows of a model column."""
    rows: list[object] = []
    count = model.rowCount()
    names = {int(k): bytes(v).decode() for k, v in model.roleNames().items()}

    for r in range(min(count, limit)):
        index = model.index(r, column)

        if len(names) > 1 and int(QtCore.Qt.ItemDataRole.DisplayRole) not in names:
            rows.append({n: index.data(role) for role, n in names.items()})
        else:
            rows.append(index.data(QtCore.Qt.ItemDataRole.DisplayRole))

    return rows


def _model_rows(view: QuickItemLike, limit: int = _SCAN_LIMIT, column: int = 0) -> list[object]:
    """Display values of the model rows (strings or the role dict) for the view's model."""
    if _quick.is_type(view, "TreeView"):
        return _tree_rows(view, limit, column)

    model = view.property("model")

    if isinstance(model, int):
        return [str(i) for i in range(min(model, limit))]

    if isinstance(model, (list, tuple)):
        return list(model)[:limit]

    if isinstance(model, QtCore.QAbstractItemModel):
        return _read_rows(column, limit, model)

    raise ValueError(f"Cannot read the model of {_quick.qml_type(view)} ({type(model).__name__})")


def _tree_index(view: QuickItemLike, row: int, column: int) -> QtCore.QModelIndex | None:
    """The model index shown at flattened ``row`` of a TreeView (``None`` if there is none)."""
    index = _quick.qml_eval(view, f"index({int(row)}, {int(column)})")

    return index if isinstance(index, QtCore.QModelIndex) and index.isValid() else None


def _tree_rows(view: QuickItemLike, limit: int, column: int) -> list[object]:
    """Display text of the rows a TreeView shows now (expanded rows only), top to bottom."""
    rows: list[object] = []

    for row in range(min(as_int(view.property("rows")), limit)):
        index = _tree_index(view, row, column)
        rows.append(index.data(QtCore.Qt.ItemDataRole.DisplayRole) if index is not None else None)

    return rows


def _row_text(entry: object) -> str:
    if isinstance(entry, dict):
        # Match what a delegate would show: the usual text roles, not every role of the row
        # (a FolderListModel row also holds paths and dates that would match anything).
        shown = [entry[r] for r in _TEXT_ROLES if r in entry]
        values = shown or list(entry.values())

        return " ".join(str(v) for v in values if v is not None)

    return str(entry)


def _model_row_for_text(view: QuickItemLike, text: str) -> int | None:
    rows = [_row_text(e) for e in _model_rows(view)]
    wanted = text.casefold()

    for match in (lambda r: r.casefold() == wanted, lambda r: wanted in r.casefold()):
        for i, row in enumerate(rows):
            if match(row):
                return i

    return None


def _delegate_for_label(view: QuickItemLike, text: str, column: int) -> tuple[int, QuickItemLike]:
    wanted = text.casefold()

    for i in range(min(_row_count(view), _SCAN_LIMIT)):
        item = delegate(view, i, None, column)
        label = item.property("text")

        if isinstance(label, str) and wanted in label.casefold():
            return i, item

    total = _row_count(view)

    if total > _SCAN_LIMIT:
        raise ValueError(
            f"No row with text {text!r} in the first {_SCAN_LIMIT} of {total} rows (only that many "
            f"are searched); pass row= to scroll to a row by index"
        )

    raise ValueError(f"No row with text {text!r}")


def _row_for_text(view: QuickItemLike, text: str) -> int:
    row = _model_row_for_text(view, text)

    return row if row is not None else _delegate_for_label(view, text, 0)[0]


def _fully_visible(view: QuickItemLike, item: QuickItemLike) -> bool:
    content = _quick.item_property(view, "contentItem")

    if content is None:
        return False

    pos = content.mapFromItem(item, QtCore.QPointF(0, 0))
    x0, y0 = to_float(view.property("contentX")), to_float(view.property("contentY"))

    return bool(
        pos.x() >= x0
        and pos.y() >= y0
        and pos.x() + item.width() <= x0 + view.width()
        and pos.y() + item.height() <= y0 + view.height()
    )


def _position_at(view: QuickItemLike, index: int, column: int = 0) -> None:
    if _quick.is_type(view, "TableView"):
        mode = _quick.enum_value(view, "PositionMode", "Contain")
        _quick.qml_eval(view, f"positionViewAtCell(Qt.point({int(column)}, {int(index)}), {mode})")
    elif _quick.is_type(view, "ListView", "GridView"):
        # ItemView's own PositionMode is not in the meta-object enums; Beginning is 0 in
        # every Qt 5/6 release. An already fully visible delegate is left where it is.
        item = _quick.qml_item(view, f"itemAtIndex({int(index)})")

        if item is None or not _fully_visible(view, item):
            _quick.qml_eval(view, f"positionViewAtIndex({int(index)}, 0)")

    qi.pump(30)


def _create_delegate(column: int, row: int, view: QuickItemLike) -> QuickItemLike | None:
    """Ask the view for a row's delegate, scrolling until it exists."""
    expr = (
        f"itemAtCell(Qt.point({int(column)}, {row}))"
        if _quick.is_type(view, "TableView")
        else f"itemAtIndex({row})"
    )

    if _quick.is_type(view, "Repeater"):
        expr = f"itemAt({row})"

    item = _quick.qml_item(view, expr)
    scrollable = _quick.is_type(view, "Flickable")

    for _ in range(8):  # views create and place delegates asynchronously
        if item is not None and (not scrollable or _fully_visible(view, item)):
            break

        _position_at(view, row, column)
        item = _quick.qml_item(view, expr)

    return item


def _require_delegate(column: int, row: int, view: QuickItemLike) -> QuickItemLike:
    """Scroll to a row if needed and return its delegate."""
    item = _create_delegate(column, row, view)

    if item is None:
        raise ValueError(f"Row {row} has no delegate (is the view's model populated and shown?)")

    return item


def delegate(
    view: QuickItemLike, row: int | None, text: str | None, column: int = 0
) -> QuickItemLike:
    """The instantiated delegate item for ``row`` / ``text`` (scrolled into view if needed)."""
    view = _view_of(view)

    # Zero is a valid value here, not the same as None.
    if row is None:  # colint: ignore[API-006]
        return _named_delegate(view, str(text), column)[1]

    row = int(row)

    if _quick.is_type(view, "ListView", "GridView", "TableView"):
        # The model can already have new indexes while the view still displays last frame's
        # delegate positions. Apply pending model changes before computing a click position.
        _quick.qml_eval(view, "forceLayout()")

    count = _row_count(view)

    if not 0 <= row < count:
        raise ValueError(f"Row {row} out of range (view has {count} rows)")

    return _require_delegate(column, row, view)


def _named_delegate(view: QuickItemLike, text: str, column: int) -> tuple[int, QuickItemLike]:
    row = _model_row_for_text(view, text)

    if row is None:
        return _delegate_for_label(view, text, column)

    # Positioning an offscreen delegate pumps events. A proxy sort or removal can
    # give its old row to a different record before the delegate is returned.
    for _ in range(3):
        item = delegate(view, row, None, column)
        current_row = _model_row_for_text(view, text)

        if current_row == row:
            return row, item

        if current_row is None:
            raise ValueError(f"The view no longer contains a model row with text {text!r}")

        row = current_row

    raise ValueError(f"The model kept changing while locating the row with text {text!r}")


def _matching_tabs(labels: list[str], tab: str) -> list[int]:
    """Return the indexes of the tabs whose label contains the text."""
    matches = [i for i, t in enumerate(labels) if tab.lower() in t.lower()]

    if not matches:
        raise ValueError(f"No tab with text {tab!r}. Tabs: {labels}")

    return matches


def _require_tab_button(item: QuickItemLike, tab: int) -> QuickItemLike:
    """Return the button of a tab."""
    button = _quick.qml_item(item, f"itemAt({int(tab)})")

    if button is None:
        raise ValueError(f"Tab {tab} has no button")

    return button


def _tab_index_by_label(count: int, item: QuickItemLike, tab: str) -> int:
    """Return the index of the first tab whose label contains the text."""
    labels = [str(_quick.qml_eval(item, f"itemAt({i}).text")) for i in range(count)]
    matches = _matching_tabs(labels, tab)

    return matches[0]


def tab_button(item: QuickItemLike, tab: int | str) -> QuickItemLike:
    """The TabButton of a TabBar (or any Container) addressed by index or text."""
    count = as_int(item.property("count"))

    if isinstance(tab, str):
        tab = _tab_index_by_label(count, item, tab)

    if not 0 <= int(tab) < count:
        raise ValueError(f"Tab {tab} out of range (0..{count - 1})")

    return _require_tab_button(item, tab)


# ------------------------------------------------------------------- popups


def _windows() -> list[QuickWindowLike]:
    """Every Quick window, including the internal window of each QQuickWidget."""
    return [*_quick.quick_windows(), *(w.quickWindow() for w in _quick.quick_widgets())]


def _shown(window: QuickWindowLike) -> bool:
    """Whether the user can see ``window``.

    A QQuickWidget's own window never reports visible, its widget does.
    """
    if window.isVisible():
        return True

    host = _quick.quick_widget_for(window)

    return host is not None and host.isVisible()


def _overlay_items(window: QuickWindowLike) -> list[QuickItemLike]:
    """Popup items currently shown in ``window``'s overlay (topmost last)."""
    return [
        item
        for item in _quick.popup_items()
        if _quick.owning_window(item) is window and item.isVisible()
    ]


def _open_popups(window: QuickWindowLike | None = None) -> list[QtObjectLike]:
    """Open ``Popup``/``Dialog``/``Menu`` objects (not items); the topmost is last."""
    popups: list[QtObjectLike] = []

    for win in [window] if window is not None else _windows():
        for popup_item in _overlay_items(win):
            popup = popup_item.parent()

            if popup is not None and popup.property("visible"):
                popups.append(popup)

    return popups


def _popup_kind(popup: QtObjectLike) -> str:
    chain = _quick.type_chain(popup)

    for kind in ("Dialog", "Menu", "ComboBox", "ToolTip", "Drawer"):
        if kind in chain:
            return kind.lower()

    return "popup"


def menu_items(window: QuickWindowLike, text: str) -> list[QuickItemLike]:
    """Visible ``MenuItem``/``Action`` items whose label matches ``text`` in open menus."""
    wanted = text.replace("&", "").strip().casefold()
    found: list[QuickItemLike] = []

    for popup_item in _overlay_items(window):
        stack = [popup_item]

        while stack:
            item = stack.pop()
            label = item.property("text")

            if (
                "MenuItem" in _quick.type_chain(item)
                and isinstance(label, str)
                and label.replace("&", "").strip().casefold() == wanted
                and item.isVisible()
            ):
                found.append(item)

            stack.extend(item.childItems())

    return found


def _popup_buttons(popup: QtObjectLike) -> list[QuickItemLike]:
    """Clickable button items (footer DialogButtonBox / header) of a popup."""
    buttons: list[QuickItemLike] = []
    stack = [_popup_item(popup)]

    while stack:
        item = stack.pop()

        if "AbstractButton" in _quick.type_chain(item) and item.isVisible():
            buttons.append(item)

        stack.extend(item.childItems())

    return buttons


def _popup_item(popup: QtObjectLike) -> QuickItemLike:
    if _quick.is_item(popup):
        return popup

    for window in _windows():
        for item in _overlay_items(window):
            if item.parent() is popup:
                return item

    raise ValueError(f"{_quick.qml_type(popup)} is not open (no popup item in any overlay)")


def _describe_popup(registry: RefRegistry, popup: QtObjectLike) -> PopupInfo:
    info: PopupInfo = {
        "kind": _popup_kind(popup),
        "ref": registry.register(popup),
        "class": _quick.qml_type(popup),
        "object_name": popup.objectName(),
        "visible": bool(popup.property("visible")),
        "modal": bool(popup.property("modal")),
        "opened": bool(popup.property("opened")),
        "buttons": [],
    }
    title = popup.property("title")

    if isinstance(title, str):
        info["title"] = title

    items = _popup_buttons(popup)
    info["buttons"] = [str(b.property("text")) for b in items if b.property("text")]

    return info


def _qobject(obj: object, ref: str) -> QtCore.QObject:
    """``obj`` as a ``QObject``; a registered ref that is not one is an error."""
    if not isinstance(obj, QtCore.QObject):
        raise ValueError(f"Ref {ref} ({type(obj).__name__}) is not a QObject")

    return obj


def _find_popup(registry: RefRegistry, ref: str | None) -> QtObjectLike:
    # An empty string is a value of its own here, not the same as None.
    if ref is not None:  # colint: ignore[API-006]
        obj = _qobject(registry.resolve_or_raise(ref), ref)

        if _quick.is_item(obj) and "PopupItem" in _quick.type_chain(obj):
            owner = obj.parent()

            if owner is None:
                raise ValueError(f"Ref {ref} is a popup item without a Popup")

            return owner

        if "Popup" in _quick.type_chain(obj):
            return obj

        raise ValueError(f"Ref {ref} ({type(obj).__name__}) is not a QML Popup/Dialog/Menu")

    popups = _open_popups()

    if not popups:
        raise ValueError("No QML popup or dialog is open")

    modal = [p for p in popups if p.property("modal")]

    return (modal or popups)[-1]


def has_open_popup() -> bool:
    return _quick.quick_module() is not None and bool(_open_popups())


def is_popup(obj: object) -> bool:
    return (
        isinstance(obj, QtCore.QObject)
        and not _quick.is_item(obj)
        and "Popup" in _quick.type_chain(obj)
    ) or (_quick.is_item(obj) and "PopupItem" in _quick.type_chain(obj))


def popup_action(
    quick_input: qi.QuickInput,
    registry: RefRegistry,
    action: str,
    ref: str | None,
    button: str | None,
    value: object,
) -> PopupInfo | PopupClickReply:
    popup = _find_popup(registry, ref)

    if action == "detect":
        return _describe_popup(registry, popup)

    if action == "fill":
        if value is None:
            raise ValueError("fill needs value (text typed into the popup's text field)")

        _fill_popup(quick_input, popup, value)

        return _describe_popup(registry, popup)

    if action in ("accept", "reject"):
        if popup.property("visible"):  # let the open transition finish before clicking inside
            qi.wait_until(lambda: bool(popup.property("opened")), 3000, "popup to finish opening")

        if value is not None:
            _fill_popup(quick_input, popup, value)

        clicked = None

        # An empty string is a value of its own here, not the same as None.
        if button is not None:  # colint: ignore[API-006]
            wanted = button.replace("&", "").strip().casefold()
            match = next(
                (
                    b
                    for b in _popup_buttons(popup)
                    if str(b.property("text")).replace("&", "").strip().casefold() == wanted
                ),
                None,
            )

            if match is None:
                names = [str(b.property("text")) for b in _popup_buttons(popup)]

                raise ValueError(f"No button {button!r}. Buttons: {names}")

            target = quick_input.target(match)
            quick_input.check(target, force=False)
            quick_input._mouse_call(
                "mouseClick", target, "left", QtCore.Qt.KeyboardModifier.NoModifier
            )
            clicked = str(match.property("text"))
        elif "Dialog" in _quick.type_chain(popup):
            _quick.qml_eval(popup, "accept()" if action == "accept" else "reject()")
        else:
            _quick.qml_eval(popup, "close()")

        qi.wait_until(lambda: not popup.property("visible") or button is not None, 2000, "popup")
        qi.pump(50)

        return {
            "ok": True,
            "kind": _popup_kind(popup),
            "clicked": clicked,
            "visible": bool(popup.property("visible")),
        }

    if action == "open":
        _quick.qml_eval(popup, "open()")
        qi.wait_until(lambda: bool(popup.property("opened")), 3000, "popup to open")

        return _describe_popup(registry, popup)

    raise ValueError(f"Unknown action {action!r} (detect, fill, accept, reject, open)")


def _fill_popup(quick_input: qi.QuickInput, popup: QtObjectLike, value: object) -> None:
    stack = [_popup_item(popup)]

    while stack:
        item = stack.pop()

        if _quick.is_type(item, "TextInput", "TextEdit") and item.isVisible():
            quick_input.keys(
                _registry_ref(quick_input, item), None, "press", str(value), "keys", True, 0
            )

            return

        stack.extend(item.childItems())

    raise ValueError("The popup has no text field to fill")


def _registry_ref(quick_input: qi.QuickInput, item: QuickItemLike) -> str:
    return str(quick_input._registry.register(item))


# --------------------------------------------------------------- controls


def set_value(
    quick_input: qi.QuickInput,
    registry: RefRegistry,
    obj: QtObjectLike,
    value: object,
    step: int | None,
) -> SetValueReply:
    """Slider / SpinBox / Switch / CheckBox / RadioButton / ComboBox / TextField."""
    if not _quick.is_item(obj):
        raise ValueError("set_value needs a QQuickItem control")

    chain = _quick.type_chain(obj)

    if "ComboBox" in chain:
        return _set_combo(quick_input, obj, value, step)

    if "SpinBox" in chain:
        return _set_spin(quick_input, obj, value, step)

    if "RangeSlider" in chain:
        return _set_range_slider(quick_input, obj, value, step)

    if "Slider" in chain:
        return _set_slider(quick_input, obj, value, step)

    if "Dial" in chain:
        return _set_dial(quick_input, obj, value, step)

    if "AbstractButton" in chain and bool(obj.property("checkable")):
        return _set_checkable(quick_input, obj, value)

    if "TextInput" in chain or "TextEdit" in chain or "TextField" in chain or "TextArea" in chain:
        wanted = str(value)
        quick_input.keys(_registry_ref(quick_input, obj), None, "press", wanted, "keys", True, 0)
        actual = str(obj.property("text"))

        # A validator, inputMask or maxLength can change what was typed: ok says whether the
        # field ended up holding exactly the requested text.
        return {"ok": actual == wanted, "text": redact_text(obj, actual), "qml": True}

    raise ValueError(f"set_value does not support {_quick.qml_type(obj)}")


def _check_state(button: QuickItemLike) -> int:
    state = button.property("checkState")

    return to_int(state.value if hasattr(state, "value") else state)


def _wanted_checked(button: QuickItemLike, value: object) -> bool:
    """Decide the checked state to set, rejecting an impossible uncheck."""
    want = bool(value) if value is not None else not bool(button.property("checked"))

    if not want and bool(button.property("autoExclusive")) and bool(button.property("checked")):
        raise ValueError(
            f"{_quick.qml_type(button)} is exclusive: it cannot be unchecked directly. "
            "Check another button of its group instead."
        )

    return want


def _set_checkable(
    quick_input: qi.QuickInput, button: QuickItemLike, value: object
) -> SetValueReply:
    """Switch, CheckBox (also tristate), RadioButton and checkable Buttons."""
    want = _wanted_checked(button, value)

    tristate = bool(button.property("tristate"))

    for _ in range(_MAX_CHECK_CLICKS):
        if tristate:
            reached = _check_state(button) == (_CHECKED if want else _UNCHECKED)
        else:
            reached = bool(button.property("checked")) == want

        if reached:
            break

        _click(quick_input, button)  # a tristate box cycles unchecked -> partial -> checked

    checked = bool(button.property("checked"))
    reply: SetValueReply = {"ok": checked == want, "checked": checked, "qml": True}

    if tristate:
        reply["ok"] = _check_state(button) == (_CHECKED if want else _UNCHECKED)
        reply["value"] = _check_state(button)

    return reply


def _click(quick_input: qi.QuickInput, item: QuickItemLike) -> None:
    # Indicators and delegates may not have a registered ref. PySide can invalidate
    # related wrappers when this temporary target is collected after the click.
    quick_input._registry.hold(item)
    target = quick_input.target(item)
    quick_input.check(target, force=False)
    quick_input._mouse_call("mouseClick", target, "left", QtCore.Qt.KeyboardModifier.NoModifier)
    qi.pump(30)


def _set_combo(
    quick_input: qi.QuickInput, combo: QuickItemLike, value: object, step: int | None
) -> SetValueReply:
    count = to_int(combo.property("count"))
    current = to_int(combo.property("currentIndex"))
    editable = bool(combo.property("editable"))

    if count == 0 and not editable:
        raise ValueError("ComboBox has no entries")

    # Zero is a valid value here, not the same as None.
    if step is not None:  # colint: ignore[API-006]
        index = current + int(step)
    elif isinstance(value, int) and not isinstance(value, bool):
        index = value
    else:
        text = str(value)
        index = to_int(_quick.qml_eval(combo, f"find({_js_str(text)}, Qt.MatchFixedString)"))

        if index < 0:
            index = to_int(_quick.qml_eval(combo, f"find({_js_str(text)}, Qt.MatchContains)"))

        if index < 0 and editable:
            return _type_into_combo(quick_input, combo, text)

        if index < 0:
            names = [str(_quick.qml_eval(combo, f"textAt({i})")) for i in range(count)]

            raise ValueError(f"No combo entry {value!r}. Entries: {names}")

    if not 0 <= index < count:
        raise ValueError(f"Index {index} out of range (0..{count - 1})")

    if index != current:
        opener = _quick.item_property(combo, "indicator") if editable else None
        _click(quick_input, opener or combo)  # open the popup like a user would
        qi.wait_until(lambda: bool(_quick.qml_eval(combo, "popup.opened")), 3000, "combo popup")
        view = _quick.qml_item(combo, "popup.contentItem")

        if view is None:
            raise ValueError("The combo popup has no contentItem")

        item = delegate(view, index, None)
        _click(quick_input, item)
        qi.wait_until(lambda: not _quick.qml_eval(combo, "popup.visible"), 3000, "popup close")

    return {
        "ok": to_int(combo.property("currentIndex")) == index,
        "current": to_int(combo.property("currentIndex")),
        "text": str(combo.property("currentText")),
        "qml": True,
    }


def _type_into_combo(quick_input: qi.QuickInput, combo: QuickItemLike, text: str) -> SetValueReply:
    """An editable ComboBox with no matching entry: type the text and accept it with Enter."""
    editor = _quick.item_property(combo, "contentItem")

    if editor is None:
        raise ValueError("The editable ComboBox has no contentItem to type into")

    ref = _registry_ref(quick_input, editor)
    quick_input.keys(ref, None, "press", text, "keys", True, 0)
    quick_input.keys(ref, "Return", "press", None, "keys", False, 0)
    edit_text = str(combo.property("editText"))

    return {
        "ok": edit_text == text,
        "current": to_int(combo.property("currentIndex")),
        "text": edit_text,
        "qml": True,
    }


def _js_str(text: str) -> str:

    return json.dumps(text)


def _require_indicator(spin: QuickItemLike, which: str) -> QuickItemLike:
    """Return one indicator item of a spin box."""
    indicator = _quick.qml_item(spin, f"{which}.indicator")

    if indicator is None:
        raise ValueError(f"The spin box has no {which} indicator")

    return indicator


def _set_spin(
    quick_input: qi.QuickInput, spin: QuickItemLike, value: object, step: int | None
) -> SetValueReply:
    stepsize = as_float(spin.property("stepSize")) or 1.0
    lo, hi = to_float(spin.property("from")), to_float(spin.property("to"))
    current = to_float(spin.property("value"))
    wrap = bool(spin.property("wrap"))
    goal = current + int(step) * stepsize if step is not None else to_float(value)
    presses = round((goal - current) / stepsize)

    # Zero is a valid value here, not the same as None.
    if wrap and step is not None:  # colint: ignore[API-006]
        # Stepping past either end wraps round to the other: press the indicator ``step`` times
        # and expect the value modulo the range.
        span = hi - lo + stepsize
        goal = lo + (goal - lo) % span
    elif not lo <= goal <= hi:
        raise ValueError(f"Value {goal:g} out of range ({lo:g}..{hi:g})")

    if abs(presses) > MAX_STEPS:
        raise ValueError(
            f"Reaching {goal:g} takes {abs(presses)} clicks (at most {MAX_STEPS}); "
            "use set_property('value') for a far jump"
        )

    which = "up" if presses > 0 else "down"
    indicator = _require_indicator(spin, which)

    for _ in range(abs(presses)):
        _click(quick_input, indicator)

    return {
        "ok": to_float(spin.property("value")) == goal,
        "value": _quick.plain(spin.property("value")),
        "qml": True,
    }


def _set_dial(
    quick_input: qi.QuickInput, dial: QuickItemLike, value: object, step: int | None
) -> SetValueReply:
    """Click the dial at the angle that stands for the wanted value (circular input mode)."""
    mode = _quick.qml_eval(dial, "inputMode")

    if mode is not None and to_int(mode.value if hasattr(mode, "value") else mode) != 0:
        raise ValueError("Only a Dial with the default circular inputMode can be set")

    lo, hi = to_float(dial.property("from")), to_float(dial.property("to"))
    current = to_float(dial.property("value"))

    # Zero is a valid value here, not the same as None.
    if step is not None:  # colint: ignore[API-006]
        goal = current + int(step) * (as_float(dial.property("stepSize")) or 1.0)
    else:
        goal = to_float(value)

    if not lo <= goal <= hi:
        raise ValueError(f"Value {goal:g} out of range ({lo:g}..{hi:g})")

    start = dial.property("startAngle")
    end = dial.property("endAngle")
    first = _DEFAULT_DIAL_START if not isinstance(start, (int, float)) else float(start)
    last = _DEFAULT_DIAL_END if not isinstance(end, (int, float)) else float(end)
    frac = 0.0 if hi == lo else (goal - lo) / (hi - lo)
    target = first + frac * (last - first)  # degrees; 0 is straight up, clockwise
    now = dial.property("angle")
    here = float(now) if isinstance(now, (int, float)) else target
    radius = min(dial.width(), dial.height()) * 0.4
    ref = _registry_ref(quick_input, dial)
    # A press more than half a turn from the handle is read as going the short way round, through
    # the gap, and lands on the nearest end. Walk there in steps well under that.
    stops = max(1, math.ceil(abs(target - here) / _DIAL_MAX_ARC))

    for i in range(1, stops + 1):
        angle = math.radians(here + (target - here) * i / stops)
        point = [
            dial.width() / 2 + radius * math.sin(angle),
            dial.height() / 2 - radius * math.cos(angle),
        ]
        quick_input.mouse(ref, "click", position=point)

    _settle_on_step(quick_input, dial, goal, True)
    tolerance = 1e-6 + (hi - lo) * 0.02

    return {"ok": abs(to_float(dial.property("value")) - goal) < tolerance,
            "value": _quick.plain(dial.property("value")), "qml": True}  # fmt: skip


def _set_slider(
    quick_input: qi.QuickInput, slider: QuickItemLike, value: object, step: int | None
) -> SetValueReply:
    lo, hi = to_float(slider.property("from")), to_float(slider.property("to"))
    current = to_float(slider.property("value"))

    # Zero is a valid value here, not the same as None.
    if step is not None:  # colint: ignore[API-006]
        goal = current + int(step) * (as_float(slider.property("stepSize")) or 1.0)
    else:
        goal = to_float(value)

    if not lo <= goal <= hi:
        raise ValueError(f"Value {goal:g} out of range ({lo:g}..{hi:g})")

    horizontal = bool(_quick.qml_eval(slider, "horizontal"))
    _move_handle(quick_input, slider, "handle", goal, lo, hi, horizontal)
    _settle_on_step(quick_input, slider, goal, horizontal)

    return {"ok": abs(to_float(slider.property("value")) - goal) < 1e-6 + (hi - lo) * 0.02,
            "value": _quick.plain(slider.property("value")), "qml": True}  # fmt: skip


def _require_handle(handle_path: str, slider: QuickItemLike) -> QuickItemLike:
    """Return one handle item of a slider."""
    handle = _quick.qml_item(slider, handle_path)

    if handle is None:
        raise ValueError(f"The slider has no {handle_path}")

    return handle


def _move_handle(
    quick_input: qi.QuickInput,
    slider: QuickItemLike,
    handle_path: str,
    goal: float,
    lo: float,
    hi: float,
    horizontal: bool,
) -> None:
    """Drag the handle at ``handle_path`` (``handle``, ``first.handle``...) to ``goal``."""
    handle = _require_handle(handle_path, slider)

    frac = 0.0 if hi == lo else (goal - lo) / (hi - lo)

    if horizontal:
        span = to_float(slider.property("availableWidth")) - handle.width()
        pad = to_float(slider.property("leftPadding"))
        delta = QtCore.QPointF(pad + frac * span - handle.x(), 0)
    else:
        span = to_float(slider.property("availableHeight")) - handle.height()
        pad = to_float(slider.property("topPadding"))
        delta = QtCore.QPointF(0, pad + (1 - frac) * span - handle.y())

    source: JsonObject = {"ref": _registry_ref(quick_input, handle)}
    quick_input.drag(source, None, [round(delta.x()), round(delta.y())], "left", None, 6, 0)


def _set_range_slider(
    quick_input: qi.QuickInput, slider: QuickItemLike, value: object, step: int | None
) -> SetValueReply:
    """A RangeSlider takes ``[first, second]``; ``None`` leaves that handle where it is."""
    # Zero is a valid value here, not the same as None.
    if step is not None:  # colint: ignore[API-006]
        raise ValueError("step is not supported for a RangeSlider; pass value=[first, second]")

    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError("A RangeSlider needs value=[first, second] (null keeps a handle)")

    lo, hi = to_float(slider.property("from")), to_float(slider.property("to"))
    first = to_float(_quick.qml_eval(slider, "first.value"))
    second = to_float(_quick.qml_eval(slider, "second.value"))
    want_first = first if value[0] is None else to_float(value[0])
    want_second = second if value[1] is None else to_float(value[1])

    for goal in (want_first, want_second):
        if not lo <= goal <= hi:
            raise ValueError(f"Value {goal:g} out of range ({lo:g}..{hi:g})")

    if want_first > want_second:
        raise ValueError(f"first ({want_first:g}) must not exceed second ({want_second:g})")

    horizontal = bool(_quick.qml_eval(slider, "horizontal"))
    # Move the handle that frees the other one's way first, so neither is clamped by its partner.
    moves = [("first", want_first), ("second", want_second)]

    if want_first > second:
        moves.reverse()

    for name, goal in moves:
        if goal != to_float(_quick.qml_eval(slider, f"{name}.value")):
            _move_handle(quick_input, slider, f"{name}.handle", goal, lo, hi, horizontal)

    got = [
        to_float(_quick.qml_eval(slider, "first.value")),
        to_float(_quick.qml_eval(slider, "second.value")),
    ]
    tolerance = 1e-6 + (hi - lo) * 0.02
    ok = abs(got[0] - want_first) < tolerance and abs(got[1] - want_second) < tolerance

    return {"ok": ok, "value": [got[0], got[1]], "qml": True}


def _step_key(horizontal: bool, missing: int) -> str:
    """Choose the arrow key that moves the slider toward the target."""
    forward, backward = ("Right", "Left") if horizontal else ("Up", "Down")

    return forward if missing > 0 else backward


def _settle_on_step(
    quick_input: qi.QuickInput, slider: QuickItemLike, goal: float, horizontal: bool
) -> None:
    """Finish a handle drag exactly on ``goal`` with arrow keys.

    A drag moves by whole pixels, so on a slider with a ``stepSize`` it can end one or two steps
    away from the value asked for. The arrow keys move one step at a time.
    """
    step = as_float(slider.property("stepSize"))

    if step <= 0:
        return

    missing = round((goal - to_float(slider.property("value"))) / step)

    if missing == 0 or abs(missing) > _MAX_SETTLE_STEPS:
        return

    key = _step_key(horizontal, missing)
    ref = _registry_ref(quick_input, slider)

    for _ in range(abs(missing)):
        quick_input.keys(ref, key, "press", None, "keys", False, 0)


# ----------------------------------------------------------- containers: tabs


def container(
    quick_input: qi.QuickInput, obj: QtObjectLike, action: str, target: int | str | None
) -> ContainerReply:
    if _quick.is_item(obj) and _quick.is_type(obj, "StackView"):
        return _stack_view(obj, action)

    if not _quick.is_item(obj) or not _quick.is_type(
        obj, "TabBar", "Container", "SwipeView", "StackLayout"
    ):
        raise ValueError(f"{_quick.qml_type(obj)} is not a TabBar/SwipeView/StackLayout/StackView")

    count = as_int(obj.property("count"))
    labels: list[str] = []

    if _quick.is_type(obj, "TabBar"):
        labels = [str(_quick.qml_eval(obj, f"itemAt({i}).text")) for i in range(count)]

    pages = [] if labels else _page_labels(obj)

    if action == "info":
        info: ContainerReply = {
            "class": _quick.qml_type(obj),
            "tabs": labels,
            "count": count,
            "current": to_int(obj.property("currentIndex")),
            "qml": True,
        }

        if pages:
            info["pages"] = pages

        return info

    if action != "select":
        raise ValueError(f"Unknown action {action!r} for QML containers (info, select)")

    # An empty string is a value of its own here, not the same as None.
    if target is None:  # colint: ignore[API-006]
        raise ValueError("select needs target (text or index)")

    if _quick.is_type(obj, "TabBar"):
        button = tab_button(obj, target)
        _click(quick_input, button)
    else:
        index = _page_index(obj, target, pages)

        if not 0 <= index < count:
            raise ValueError(f"Page {index} out of range (0..{count - 1})")

        obj.setProperty("currentIndex", index)
        qi.pump(30)

    return {"ok": True, "current": to_int(obj.property("currentIndex")), "qml": True}


def _page_items(container_item: QuickItemLike) -> list[QuickItemLike]:
    """The pages of a SwipeView (any Container) or StackLayout, in order."""
    if _quick.is_type(container_item, "Container"):
        count = as_int(container_item.property("count"))
        found = [_quick.qml_item(container_item, f"itemAt({i})") for i in range(count)]

        return [item for item in found if item is not None]

    return list(container_item.childItems())


def _page_label(item: QuickItemLike) -> str:
    """Name a page by its object name, title or text."""
    label = item.objectName()

    for prop in ("title", "text"):
        value = item.property(prop)

        if not label and isinstance(value, str):
            label = value

    return label


def _page_labels(container_item: QuickItemLike) -> list[str]:
    """A name for each page: its ``objectName``, else its ``title`` or ``text``, else its type."""
    labels: list[str] = []

    for item in _page_items(container_item):
        label = _page_label(item)

        labels.append(label or _quick.qml_type(item))

    return labels


def _page_index(container_item: QuickItemLike, target: int | str, labels: list[str]) -> int:
    """A page index from an int, a numeric string, or a page label (see :func:`_page_labels`)."""
    if isinstance(target, int):
        return target

    text = target.strip()

    if text.lstrip("-").isdigit():
        return int(text)

    wanted = text.casefold()

    for match in (
        lambda label: label.casefold() == wanted,
        lambda label: wanted in label.casefold(),
    ):
        for i, label in enumerate(labels):
            if match(label):
                return i

    raise ValueError(f"No page {target!r} in {_quick.qml_type(container_item)}. Pages: {labels}")


def _item_labels(items: list[QuickItemLike | None]) -> list[str]:
    """Name each item by object name or type."""
    labels = []

    for item in items:
        label = item.objectName() if item is not None else ""
        labels.append(label or (_quick.qml_type(item) if item is not None else ""))

    return labels


def _stack_labels(depth: int, stack: QuickItemLike) -> list[str]:
    """Name each item of a stack view."""
    items = [_quick.qml_item(stack, f"get({i})") for i in range(depth)]

    return _item_labels(items)


def _stack_view(stack: QuickItemLike, action: str) -> ContainerReply:
    """A StackView: its pushed pages, bottom first. The application pushes and pops them."""
    if action != "info":
        raise ValueError(
            "StackView pages are pushed and popped by the application; only action='info' is "
            "supported (click its back button or the control that pushes with qt_click)"
        )

    depth = as_int(stack.property("depth"))
    labels = _stack_labels(depth, stack)

    return {"class": _quick.qml_type(stack), "pages": labels, "count": depth,
            "current": depth - 1, "qml": True}  # fmt: skip


# ----------------------------------------------------------------- item views


def _read_model_view(limit: int, view: QuickItemLike) -> ItemViewReply:
    """Read a model-backed view's rows into a reply."""
    rows = _model_rows(view, limit)
    read: QmlViewReadReply = {
        "rows": [_quick.plain_deep(r) for r in rows],
        "total": _row_count(view),
        "qml": True,
    }

    if isinstance(view.property("model"), int):
        read["note"] = _NUMBER_MODEL_NOTE

    return read


def item_view(
    quick_input: qi.QuickInput,
    registry: RefRegistry,
    obj: QtObjectLike,
    action: str,
    text: str | None,
    row: int | None,
    column: int | None,
    exact: bool,
    value: object,
    limit: int,
) -> ItemViewReply:
    view = _view_of(obj)

    if action == "count":
        return {"rows": _row_count(view), "class": _quick.qml_type(view), "qml": True,
                "columns": _columns(view)}  # fmt: skip

    if action == "read":
        return _read_model_view(limit, view)

    if action == "find":
        # An empty string is a value of its own here, not the same as None.
        if text is None:  # colint: ignore[API-006]
            raise ValueError("find needs text")

        wanted = text.casefold()
        hits: list[QmlViewMatch] = []

        def matches(label: str) -> bool:
            return label.casefold() == wanted if exact else wanted in label.casefold()

        source = "model"

        for i, entry in enumerate(_model_rows(view)):
            if matches(_row_text(entry)):
                hits.append({"row": i, "text": _row_text(entry)})

        if not hits:  # the visible text comes from the delegate, not the model data
            source = "delegate"

            for i in range(min(_row_count(view), _SCAN_LIMIT)):
                label = delegate(view, i, None, column or 0).property("text")

                if isinstance(label, str) and matches(label):
                    hits.append({"row": i, "text": label})

        found: QmlViewFindReply = {
            "count": len(hits),
            "matches": hits[:limit],
            "qml": True,
            "source": source,
        }

        if isinstance(view.property("model"), int):
            found["note"] = _NUMBER_MODEL_NOTE
        elif _quick.is_type(view, "TreeView") and not hits:
            found["note"] = (
                "Only rows under expanded parents are searched; expand a collapsed one first."
            )

        total = _row_count(view)

        if total > _SCAN_LIMIT:
            found["searched"] = _SCAN_LIMIT
            found["truncated"] = True

        return found

    if action == "selected":
        return _selected(view)

    if action == "select":
        # Zero is a valid value here, not the same as None.
        if row is None:  # colint: ignore[API-006]
            row, item = _named_delegate(view, str(text), column or 0)
        else:
            item = delegate(view, row, None, column or 0)

        _click(quick_input, item)
        picked: QmlViewSelectReply = {
            "ok": True,
            "qml": True,
            "delegate": qi.describe_item(registry, item),
            "current_index": _quick.plain(view.property("currentIndex")),
        }

        if _quick.is_type(view, "TableView"):
            picked["selected"] = _select_cell(view, row, column or 0)

        return picked

    if action == "edit":
        model = view.property("model")
        index = row if row is not None else _row_for_text(view, str(text))

        if not isinstance(model, QtCore.QAbstractItemModel):
            raise ValueError("edit needs a C++/ListModel (QAbstractItemModel) model")

        names = {bytes(v).decode(): int(k) for k, v in model.roleNames().items()}
        role = names.get("edit") or names.get("display") or next(iter(names.values()))
        ok = model.setData(model.index(int(index), column or 0), value, role)
        qi.pump(30)

        return {"ok": bool(ok), "qml": True}

    raise ValueError(
        f"Action {action!r} is not supported on QML views "
        "(count, read, find, select, selected, edit)"
    )


def _selection_model(view: QuickItemLike) -> QtCore.QItemSelectionModel | None:
    model = view.property("selectionModel") if _quick.is_type(view, "TableView") else None

    return model if isinstance(model, QtCore.QItemSelectionModel) else None


def _selected_cells(
    selection: QtCore.QItemSelectionModel, view: QuickItemLike
) -> list[QmlViewCell]:
    """List the selected cells that the view currently shows."""
    cells: list[QmlViewCell] = []

    for index in selection.selectedIndexes():
        row = _view_row(view, index)

        if row >= 0:  # a cell under a collapsed parent has no row in the view
            cells.append({"row": row, "column": index.column()})

    return cells


def _selected(view: QuickItemLike) -> QmlViewSelectedReply:
    if _quick.is_type(view, "TableView"):
        current = None
    elif _row_count(view) == 0:  # an empty PathView still reports currentIndex 0
        current = -1
    else:
        current = to_int(view.property("currentIndex"))

    reply: QmlViewSelectedReply = {"current_index": current, "qml": True}
    selection = _selection_model(view)

    if selection is not None:
        cells = _selected_cells(selection, view)

        reply["selected"] = sorted(cells, key=lambda c: (c["row"], c["column"]))

    return reply


def _view_row(view: QuickItemLike, index: QtCore.QModelIndex) -> int:
    """Return the row ``index`` is shown at.

    That is its own row, or its flattened row in a TreeView (-1 if a collapsed parent hides it).
    """
    if _quick.is_type(view, "TreeView"):
        return _tree_row_of(view, index)

    return index.row()


def _tree_row_of(view: QuickItemLike, index: QtCore.QModelIndex) -> int:
    for row in range(as_int(view.property("rows"))):
        shown = _tree_index(view, row, index.column())

        if shown is not None and shown == index:
            return row

    return -1


def _select_cell(view: QuickItemLike, row: int, column: int) -> bool:
    """Make sure the clicked cell is in the view's ``selectionModel``.

    A ``TableView`` selects nothing by itself on a click: the delegate or a
    ``SelectionRectangle`` has to do it. When the click left the cell unselected, select it
    through the model, which is what the application's own handler would have done.
    """
    selection = _selection_model(view)
    model = view.property("model")

    if selection is None or not isinstance(model, QtCore.QAbstractItemModel):
        return False

    if _quick.is_type(view, "TreeView"):
        index = _tree_index(view, row, column)  # ``row`` counts expanded rows, not siblings
    else:
        index = model.index(row, column)

    if index is None or not index.isValid():
        return False

    if not selection.isSelected(index):
        flags = (
            QtCore.QItemSelectionModel.SelectionFlag.ClearAndSelect
            | QtCore.QItemSelectionModel.SelectionFlag.Current
        )
        selection.select(index, flags)

    return bool(selection.isSelected(index))


# --------------------------------------------------------- expectations/waits


def read_text(obj: QtObjectLike) -> str:
    for prop in ("text", "currentText", "title", "displayText"):
        value = obj.property(prop)

        if isinstance(value, str):
            return redact_text(obj, value)

    return _quick.item_text(obj)  # no text-bearing property: "" rather than an error


def _require_count(obj: QtObjectLike) -> object:
    """Return the object's count property."""
    count = obj.property("count")

    if count is None:
        raise ValueError(f"{_quick.qml_type(obj)} has no count property")

    return count


def _geometry_value(obj: QuickItemLike) -> tuple[object, bool] | None:
    """Return the item's scene rectangle as an expectation value."""
    x, y, w, h = _quick.item_scene_rect(obj)
    fr = _quick.finite_round

    return {"x": fr(x), "y": fr(y), "width": fr(w), "height": fr(h)}, True


def _actionable_value(obj: QuickItemLike) -> tuple[object, bool] | None:
    """Return whether the item's center can be clicked."""
    center = obj.mapToScene(QtCore.QPointF(obj.width() / 2, obj.height() / 2))
    report = qi.actionability(None, obj, center)

    return report["actionable"], True


def expect_value(
    obj: QtObjectLike, kind: str, property_name: str | None
) -> tuple[object, bool] | None:
    """(actual, applicable) for QML-specific kinds; ``None`` when the generic path applies."""
    if kind == "text":
        return read_text(obj), True

    if kind == "enabled":
        return bool(obj.property("enabled")), True

    if kind == "checked":
        return bool(obj.property("checked")), True

    if kind == "visible":
        return bool(obj.property("visible")), True

    if kind == "focused":
        return bool(obj.property("activeFocus")), True

    if kind == "count":
        count = _require_count(obj)

        return to_int(count), True

    if kind in ("geometry", "actionable") and not _quick.is_item(obj):
        raise ValueError(f"expect kind={kind!r} needs a QML item, not {_quick.qml_type(obj)}")

    if kind == "geometry" and _quick.is_item(obj):
        return _geometry_value(obj)

    if kind == "actionable" and _quick.is_item(obj):
        return _actionable_value(obj)

    return None


def _rows_through(column: int, row: int, view: QuickItemLike) -> list[object]:
    """Read the rows up to and including the requested one."""
    entry = _model_rows(view, row + 1, column)

    if row >= len(entry):
        raise ValueError(f"Row {row} out of range")

    return entry


def model_data(obj: QtObjectLike, row: int, column: int) -> object:
    view = _view_of(obj)
    entry = _rows_through(column, row, view)

    return entry[row]


def _find_in_tree(root: QuickItemLike, object_name: str) -> QuickItemLike | None:
    """Breadth-first search of an item tree by ``objectName`` (includes ``root``)."""
    return next((i for i in _quick.iter_items(root) if i.objectName() == object_name), None)


def find_item(object_name: str) -> QuickItemLike | None:
    """A visible QQuickItem called ``object_name`` in any Qt Quick window, else ``None``."""
    # Safe to call in any state is this function's contract.
    if _quick.quick_module() is None:  # colint: ignore[API-001]
        return None

    for window in _windows():
        if not _shown(window):
            continue

        item = _find_in_tree(window.contentItem(), object_name)

        if item is not None and item.isVisible():
            return item

    return None


def window_count() -> int:
    return len([w for w in _windows() if _shown(w)]) if _quick.quick_module() is not None else 0


def _filter_windows(class_name: str, popups: bool, window_title: str) -> list[QtObjectLike]:
    """Return the windows or popups that match the title and class filters."""
    out: list[QtObjectLike] = _open_popups() if popups else [w for w in _windows() if _shown(w)]
    result: list[QtObjectLike] = []

    for w in out:
        title = str(w.property("title") or "")

        if window_title and window_title.casefold() not in title.casefold():
            continue

        if class_name and class_name.casefold() not in {n.casefold() for n in _quick.type_chain(w)}:
            continue

        result.append(w)

    return result


def windows_matching(window_title: str, class_name: str, popups: bool) -> list[QtObjectLike]:
    """Visible Qt Quick windows (``popups=False``) or open QML popups/dialogs (``True``)."""
    if _quick.quick_module() is None:
        return []

    return _filter_windows(class_name, popups, window_title)


def animation_running(obj: QtObjectLike) -> bool:
    if not _quick.is_item(obj) and "AbstractAnimation" not in _quick.type_chain(obj):
        raise ValueError(f"{_quick.qml_type(obj)} is not a QML animation")

    return bool(obj.property("running"))


def signal_method(obj: QtObjectLike, name: str) -> QtCore.QMetaMethod:
    """Find a signal even when a Python attribute shadows it."""
    meta = obj.metaObject()

    for i in range(meta.methodCount()):
        method = meta.method(i)

        if method.methodType() == QtCore.QMetaMethod.MethodType.Signal and (
            bytes(method.name()).decode() == name
        ):
            return method

    raise ValueError(f"{type(obj).__name__} has no signal {name!r}")


def signal_spy(obj: QtObjectLike, name: str) -> SignalSpyLike:
    """A native spy for a caller waiting for a QML signal (a Python one without QtTest)."""
    method = signal_method(obj, name)
    test = qi.qtest()

    if test is None:
        return _PythonSignalSpy(obj, name, bytes(method.methodSignature()).decode())

    spy: SignalSpyLike = test.QSignalSpy(obj, method)

    return spy


def wait_signal(obj: QtObjectLike, name: str, timeout_ms: int) -> list[str] | None:
    spy = signal_spy(obj, name)
    deadline = time.monotonic() + timeout_ms / 1000.0

    while spy.count() == 0:
        if time.monotonic() >= deadline:
            return None

        QtWidgets.QApplication.processEvents()
        QtCore.QThread.msleep(10)

    return [repr(a) for a in spy.at(0)]


def emit_qml_signal(obj: QtObjectLike, name: str, args: JsonList) -> None:
    """Emit the QML signal ``name`` on ``obj`` (JSON ``args`` become JS literals)."""
    _quick.qml_eval(obj, f"{name}({', '.join(json.dumps(a) for a in args)})")
    qi.pump(0)


def _qml_animations() -> list[QtObjectLike]:
    found: list[QtObjectLike] = []

    for window in _windows():
        for child in window.findChildren(QtCore.QObject):
            if "AbstractAnimation" in _quick.type_chain(child):
                found.append(child)

    return found


def animations(action: str, ms: int) -> list[AnimationInfo]:
    """QML ``Animation`` objects (list, or ``finish`` them via ``complete()``)."""
    out: list[AnimationInfo] = []

    for anim in _qml_animations():
        running = bool(anim.property("running"))

        if action == "finish" and running:
            _quick.qml_eval(anim, "complete()")
            running = bool(anim.property("running"))
        elif action == "advance" and ms:
            _log.debug("advance is not supported for QML animations; use finish")

        out.append(
            {
                "class": _quick.qml_type(anim),
                "object_name": anim.objectName(),
                "state": "Running" if running else "Stopped",
                "current_ms": None,
                "total_ms": as_int(anim.property("duration")) or -1,
                "qml": True,
            }
        )

    return out


# ----------------------------------------------------- menus, actions, tooltips


def _clean(text: object) -> str:
    return str(text or "").replace("&", "").strip()


def _qml_object(obj: QtObjectLike, expression: str) -> QtObjectLike | None:
    """``_qml_call`` for an expression that yields a QObject (a menu, an item); else ``None``."""
    value = _qml_call(obj, expression)

    return value if isinstance(value, QtCore.QObject) else None


def _qml_call(obj: QtObjectLike, expression: str) -> object:
    """``qml_eval`` that reports ``None`` when the expression fails (a missing member)."""
    try:
        return _quick.qml_eval(obj, expression)
    except ValueError:
        _log.debug("QML expression %r failed on '%s'", expression, type(obj).__name__)

        return None


def is_quick_actionable(obj: QtObjectLike) -> bool:
    """A Quick object ``qt_trigger_action`` handles: items, popups (menus) and ``Action``s."""
    if not isinstance(obj, QtCore.QObject) or isinstance(obj, QtWidgets.QWidget):
        return False

    if _quick.quick_module() is None:
        return False

    return _quick.is_quick(obj) or is_popup(obj) or "Action" in _quick.type_chain(obj)


def is_menu(obj: object) -> TypeGuard[QtObjectLike]:
    """A QML ``Menu`` (a popup object, or the item inside its overlay)."""
    if not isinstance(obj, QtCore.QObject) or isinstance(obj, QtWidgets.QWidget):
        return False

    chain = _quick.type_chain(obj)

    return ("Menu" in chain and "MenuBar" not in chain) or "LabsPlatformMenu" in chain


def _is_platform(obj: QtObjectLike) -> bool:
    """A ``Qt.labs.platform`` menu object: native menus that are not items in any scene."""
    return any(name.startswith("LabsPlatform") for name in _quick.type_chain(obj))


def _menu_items_of(menu: QtObjectLike) -> list[QtObjectLike]:
    """The ``MenuItem`` / ``MenuSeparator`` items of a QML ``Menu``, in order."""
    if _is_platform(menu):
        count = as_int(_qml_call(menu, "items.length"))
        items = [_qml_object(menu, f"items[{i}]") for i in range(count)]
    else:
        count = as_int(_qml_call(menu, "count"))
        items = [_qml_object(menu, f"itemAt({i})") for i in range(count)]

    return [item for item in items if item is not None]


def _describe_menu_item(item: QtObjectLike) -> MenuEntry:
    chain = _quick.type_chain(item)
    entry: MenuEntry = {
        "text": _clean(item.property("text") or item.property("title")),
        "enabled": bool(item.property("enabled")),
        "separator": "MenuSeparator" in chain or item.property("separator") is True,
    }

    if bool(item.property("checkable")):
        entry["checked"] = bool(item.property("checked"))

    entry["submenu"] = _qml_call(item, "subMenu") is not None

    return entry


def menu_entries(menu: QtObjectLike) -> list[MenuEntry]:
    """What ``qt_menu_items`` reports for a QML ``Menu``."""
    return [_describe_menu_item(item) for item in _menu_items_of(menu)]


def _pick_item(
    items: list[QtObjectLike], action_text: str | None, action_index: int | None
) -> QtObjectLike:
    # Zero, False and empty values differ from None here.
    if (action_text is None) == (action_index is None):  # colint: ignore[API-006]
        raise ValueError("Provide exactly one of action_text or action_index")

    # Zero is a valid value here, not the same as None.
    if action_index is not None:  # colint: ignore[API-006]
        if not 0 <= action_index < len(items):
            raise ValueError(f"action_index {action_index} out of range (0..{len(items) - 1})")

        return items[action_index]

    wanted = _clean(action_text).casefold()

    for item in items:
        if _clean(item.property("text") or item.property("title")).casefold() == wanted:
            return item

    available = [
        _clean(i.property("text") or i.property("title"))
        for i in items
        if "MenuSeparator" not in _quick.type_chain(i)
    ]

    raise ValueError(f"No action matching {action_text!r}. Available: {available}")


def _trigger_item(quick_input: qi.QuickInput, item: QtObjectLike) -> TriggerActionReply:
    """Trigger a ``MenuItem`` / button: a real click when it is on screen, else its signal."""
    label = _clean(item.property("text"))

    if "MenuSeparator" in _quick.type_chain(item) or item.property("separator") is True:
        raise ValueError("Cannot trigger a separator")

    if not bool(item.property("enabled")):
        raise ValueError(f"Action {label!r} is disabled")

    if _is_platform(item):
        # A native menu item cannot be clicked: do what the platform does when it is chosen.
        if bool(item.property("checkable")):
            item.setProperty("checked", not bool(item.property("checked")))

        _qml_call(item, "triggered()")
    elif _quick.is_item(item) and _quick.effective_visible(item):
        _click(quick_input, item)
    else:
        if bool(item.property("checkable")):
            _qml_call(item, "toggle()")

        if _qml_call(item, "action") is not None:
            _qml_call(item, "action.trigger()")
        else:
            _qml_call(item, "triggered()")

    qi.pump(50)

    return {"ok": True, "action_text": label}


def trigger_action(
    quick_input: qi.QuickInput, obj: QtObjectLike, action_text: str | None, action_index: int | None
) -> TriggerActionReply:
    """``qt_trigger_action`` for a QML ``Menu``, ``Action`` or a control with an ``action``."""
    if _quick.is_item(obj) and "PopupItem" in _quick.type_chain(obj):
        owner = obj.parent()

        if owner is not None:
            obj = owner

    chain = _quick.type_chain(obj)

    if is_menu(obj):
        return _trigger_item(
            quick_input, _pick_item(_menu_items_of(obj), action_text, action_index)
        )

    if "Action" in chain:
        if not bool(obj.property("enabled")):
            raise ValueError(f"Action {_clean(obj.property('text'))!r} is disabled")

        _qml_call(obj, "trigger()")
        qi.pump(50)

        return {"ok": True, "action_text": _clean(obj.property("text"))}

    if _qml_call(obj, "action") is not None:
        _qml_call(obj, "action.trigger()")
        qi.pump(50)

        return {"ok": True, "action_text": _clean(_qml_call(obj, "action.text"))}

    raise ValueError(f"{_quick.qml_type(obj)} has no actions (use a Menu, an Action or a control)")


def _menu_bar_menus(bar: QtObjectLike) -> list[QtObjectLike]:
    if _is_platform(bar):
        total = as_int(_qml_call(bar, "menus.length"))
        found = [_qml_object(bar, f"menus[{i}]") for i in range(total)]

        return [m for m in found if m is not None]

    count = as_int(_qml_call(bar, "count"))

    return [m for m in (_qml_object(bar, f"menuAt({i})") for i in range(count)) if m is not None]


def _menus_of(ref: str, registry: RefRegistry) -> list[QtObjectLike]:
    """Return the menus that a ref to a menu, menu bar or window stands for."""
    obj = registry.resolve_or_raise(ref)

    if _quick.is_item(obj) and "PopupItem" in _quick.type_chain(obj):
        owner = obj.parent()

        if owner is not None:
            obj = owner

    if is_menu(obj):
        return [obj]

    if isinstance(obj, QtCore.QObject) and (
        "MenuBar" in _quick.type_chain(obj) or "LabsPlatformMenuBar" in _quick.type_chain(obj)
    ):
        return _menu_bar_menus(obj)

    if _quick.is_quick_window(obj):
        bar = _qml_object(obj, "menuBar") or _platform_menu_bar(obj)

        if bar is not None:
            return _menu_bar_menus(bar)

    raise ValueError(f"{type(obj).__name__} is not a QML window, MenuBar or Menu")


def _menu_root(registry: RefRegistry, ref: str | None) -> list[QtObjectLike]:
    """The top-level menus for ``qt_menu``: a ``MenuBar``'s menus, or one ``Menu``."""
    # An empty string is a value of its own here, not the same as None.
    if ref is not None:  # colint: ignore[API-006]
        return _menus_of(ref, registry)

    for window in _quick.quick_windows():
        if window.isVisible():
            bar = _qml_object(window, "menuBar") or _platform_menu_bar(window)

            if bar is not None:
                return _menu_bar_menus(bar)

    raise ValueError("No visible QML window with a menu bar; pass ref")


def _platform_menu_bar(window: QuickWindowLike) -> QtObjectLike | None:
    """The ``Qt.labs.platform`` ``MenuBar`` declared under ``window``, if any."""
    for child in window.findChildren(QtCore.QObject):
        if "LabsPlatformMenuBar" in _quick.type_chain(child):
            return child

    return None


def _walk_menu_path(
    menus: list[QtObjectLike], ref: str | None, registry: RefRegistry, segments: list[str]
) -> tuple[QtObjectLike | None, QtObjectLike | None, list[str]]:
    """Follow menu item titles, returning the menu, last item and titles walked."""
    walked: list[str] = []
    current: QtObjectLike | None = None  # the Menu whose items the next segment is looked up in
    found: QtObjectLike | None = None

    for index, segment in enumerate(segments):
        # An empty string is a value of its own here, not the same as None.
        if index == 0 and (
            ref is None or not is_menu(registry.resolve(ref))  # colint: ignore[API-006]
        ):
            candidates = menus  # a MenuBar's menus are matched on their title
            labels = [_clean(m.property("title")) for m in candidates]
        else:
            candidates = _menu_items_of(current if current is not None else menus[0])
            labels = [_clean(i.property("text")) for i in candidates]

        wanted = _clean(segment).casefold()
        match = next(
            (c for c, lab in zip(candidates, labels, strict=True) if lab.casefold() == wanted), None
        )

        if match is None:
            shown = [lab for lab in labels if lab]

            raise ValueError(
                f"No menu item {segment!r} after {' > '.join(walked) or '(root)'}. "
                f"Available: {shown}"
            )

        found = match
        walked.append(_clean(match.property("title") or match.property("text")))

        if is_menu(match):
            current = match
        else:
            sub = _qml_object(match, "subMenu")

            if sub is not None:
                current = sub

    return current, found, walked


def menu_path(
    quick_input: qi.QuickInput, registry: RefRegistry, ref: str | None, path: str, action: str
) -> MenuPathReply:
    """``File > Export > PNG`` through QML ``MenuBar`` / ``Menu`` objects."""
    if action not in ("trigger", "list", "check"):
        raise ValueError(f"Unknown action {action!r} (trigger, list, check)")

    segments = [s.strip() for s in path.split(">") if s.strip()]
    menus = _menu_root(registry, ref)
    current, found, walked = _walk_menu_path(menus, ref, registry, segments)

    if found is None:  # empty path: list the root
        return {
            "ok": True,
            "path": [],
            "items": [{"text": _clean(m.property("title"))} for m in menus],
        }

    opens_menu = is_menu(found) or _qml_call(found, "subMenu") is not None

    if action == "list" or (opens_menu and action != "check"):
        return {
            "ok": True,
            "path": walked,
            "items": menu_entries(current if current is not None else menus[0]),
        }

    if action == "check":
        return _entry_reply(walked, _describe_menu_item(found))

    _trigger_item(quick_input, found)

    return _entry_reply(walked, _describe_menu_item(found))


def _entry_reply(walked: list[str], entry: MenuEntry) -> MenuPathReply:
    """A ``menu_path`` reply describing one menu entry."""
    reply: MenuPathReply = {
        "ok": True,
        "path": walked,
        "text": entry["text"],
        "enabled": entry["enabled"],
        "separator": entry["separator"],
    }

    if "checked" in entry:
        reply["checked"] = entry["checked"]

    if "submenu" in entry:
        reply["submenu"] = entry["submenu"]

    return reply


def _attached_tooltip(obj: QtObjectLike) -> str:
    """Return the text of a child tooltip, if any."""
    text = ""

    for child in obj.children():
        chain = _quick.type_chain(child)

        if "ToolTipAttached" in chain or "ToolTip" in chain:
            value = child.property("text")

            if value:
                text = str(value)

                break

    return text


def tooltip_of(obj: QtObjectLike) -> TooltipReply:
    """The ``ToolTip.text`` declared on a QML item (attached property or child ``ToolTip``)."""
    text = _attached_tooltip(obj)

    return {"text": text, "tooltip": text, "status_tip": "", "qml": True}
