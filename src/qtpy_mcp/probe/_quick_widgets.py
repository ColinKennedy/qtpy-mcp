"""Qt Quick (QML) actions for the higher-level tools: views, controls, popups, waits, signals.

Private companion of :mod:`qtpy_mcp.probe._quick_input`. Everything here works on live
``QQuickItem`` / ``QQuickPopup`` objects through their QML properties and methods
(``QQmlExpression``) plus real pointer events from ``QuickInput`` where the user would click.

NOTE: the item/popup lookups here are private stand-ins for the shared QML helpers in
``probe/_quick.py`` (another branch); unify later.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from qtpy_mcp.probe import _quick
from qtpy_mcp.probe import _quick_input as qi
from qtpy_mcp.probe._qt import QtCore, QtWidgets
from qtpy_mcp.probe.redaction import redact_text
from qtpy_mcp.probe.ref_registry import RefRegistry

log = logging.getLogger(__name__)

SCAN_LIMIT = 2000
DEFAULT_LIMIT = 50


# ----------------------------------------------------------------- flickables


def flickable_of(obj: Any) -> Any | None:
    """The nearest Flickable (ListView, GridView, TableView, ScrollView content...) at/above."""
    current = None if _quick.is_quick_window(obj) else obj
    while current is not None:
        if _quick.is_type(current, "Flickable"):
            return current
        current = current.parentItem()
    return None


def flick_values(flick: Any | None) -> dict[str, Any] | None:
    if flick is None:
        return None
    return {
        "x": round(float(flick.property("contentX")), 2),
        "y": round(float(flick.property("contentY")), 2),
        "max_x": round(max(0.0, float(flick.property("contentWidth")) - flick.width()), 2),
        "max_y": round(max(0.0, float(flick.property("contentHeight")) - flick.height()), 2),
    }


def flick_to(flick: Any, to: str) -> None:
    if to not in ("top", "bottom", "left", "right", "start", "end"):
        raise ValueError("to must be one of top, bottom, left, right, start, end")
    vertical = to in ("top", "bottom", "start", "end")
    prop = "contentY" if vertical else "contentX"
    origin = float(flick.property("originY" if vertical else "originX"))
    extent = float(flick.property("contentHeight" if vertical else "contentWidth"))
    size = flick.height() if vertical else flick.width()
    at_start = to in ("top", "left", "start")
    if not at_start and _quick.is_type(flick, "ListView", "GridView"):
        # Delegates are created lazily, so contentHeight is only an estimate until the end
        # has been positioned; the view method makes the estimate exact.
        _quick.qml_eval(flick, "positionViewAtEnd()")
    else:
        flick.setProperty(prop, origin if at_start else origin + max(0.0, extent - size))
    qi.pump(30)


def flick_into_view(flick: Any, obj: Any, row: int | None, text: str | None) -> None:
    if row is not None or text is not None:
        index = row if row is not None else row_for_text(flick, str(text))
        position_at(flick, index)
        return
    item = obj
    pos = flick.property("contentItem").mapFromItem(item, QtCore.QPointF(0, 0))
    for axis, size_attr, item_size in (("X", flick.width(), item.width()),
                                       ("Y", flick.height(), item.height())):  # fmt: skip
        start = pos.x() if axis == "X" else pos.y()
        current = float(flick.property(f"content{axis}"))
        if start < current:
            flick.setProperty(f"content{axis}", start)
        elif start + item_size > current + size_attr:
            flick.setProperty(f"content{axis}", start + item_size - size_attr)
    qi.pump(30)


# ------------------------------------------------------------- views/delegates


def is_view(item: Any) -> bool:
    return _quick.is_type(item, "ListView", "GridView", "TableView", "Repeater", "PathView")


def view_of(item: Any) -> Any:
    """The ListView/GridView/TableView at or above ``item``."""
    current = item
    while current is not None:
        if _quick.is_item(current) and _quick.is_type(current, "ListView", "GridView", "TableView",
                                              "Repeater", "PathView"):  # fmt: skip
            return current
        current = current.parentItem() if _quick.is_item(current) else None
    raise ValueError(f"{_quick.qml_type(item)} is not (inside) a ListView/GridView/TableView")


def row_count(view: Any) -> int:
    if _quick.is_type(view, "TableView"):
        return int(view.property("rows"))
    value = view.property("count")
    return int(value) if value is not None else 0


def model_rows(view: Any, limit: int = SCAN_LIMIT, column: int = 0) -> list[Any]:
    """Display values of the model rows (strings or the role dict) for the view's model."""
    model = view.property("model")
    if isinstance(model, int):
        return [str(i) for i in range(min(model, limit))]
    if isinstance(model, (list, tuple)):
        return list(model)[:limit]
    if isinstance(model, QtCore.QAbstractItemModel):
        rows = []
        count = model.rowCount()
        names = {int(k): bytes(v).decode() for k, v in model.roleNames().items()}
        for r in range(min(count, limit)):
            index = model.index(r, column)
            if len(names) > 1 and int(QtCore.Qt.ItemDataRole.DisplayRole) not in names:
                rows.append({n: index.data(role) for role, n in names.items()})
            else:
                rows.append(index.data(QtCore.Qt.ItemDataRole.DisplayRole))
        return rows
    raise ValueError(f"Cannot read the model of {_quick.qml_type(view)} ({type(model).__name__})")


def _row_text(entry: Any) -> str:
    if isinstance(entry, dict):
        return " ".join(str(v) for v in entry.values() if v is not None)
    return str(entry)


def row_for_text(view: Any, text: str) -> int:
    rows = [_row_text(e) for e in model_rows(view)]
    wanted = text.casefold()
    for match in (lambda r: r.casefold() == wanted, lambda r: wanted in r.casefold()):
        for i, row in enumerate(rows):
            if match(row):
                return i
    # No model data matched (a delegate-built label): look at the instantiated delegates.
    for i in range(min(row_count(view), SCAN_LIMIT)):
        item = delegate(view, i, None, 0)
        label = item.property("text") if item is not None else None
        if isinstance(label, str) and wanted in label.casefold():
            return i
    raise ValueError(f"No row with text {text!r}")


def _fully_visible(view: Any, item: Any) -> bool:
    pos = view.property("contentItem").mapFromItem(item, QtCore.QPointF(0, 0))
    x0, y0 = float(view.property("contentX")), float(view.property("contentY"))
    return bool(
        pos.x() >= x0
        and pos.y() >= y0
        and pos.x() + item.width() <= x0 + view.width()
        and pos.y() + item.height() <= y0 + view.height()
    )


def position_at(view: Any, index: int, column: int = 0) -> None:
    if _quick.is_type(view, "TableView"):
        mode = _quick.enum_value(view, "PositionMode", "Contain")
        _quick.qml_eval(view, f"positionViewAtCell(Qt.point({int(column)}, {int(index)}), {mode})")
    elif _quick.is_type(view, "ListView", "GridView"):
        # ItemView's own PositionMode is not in the meta-object enums; Beginning is 0 in
        # every Qt 5/6 release. An already fully visible delegate is left where it is.
        item = _quick.qml_eval(view, f"itemAtIndex({int(index)})")
        if item is None or not _fully_visible(view, item):
            _quick.qml_eval(view, f"positionViewAtIndex({int(index)}, 0)")
    qi.pump(30)


def delegate(view: Any, row: int | None, text: str | None, column: int = 0) -> Any:
    """The instantiated delegate item for ``row`` / ``text`` (scrolled into view if needed)."""
    view = view_of(view)
    if row is None:
        row = row_for_text(view, str(text))
    row = int(row)
    count = row_count(view)
    if not 0 <= row < count:
        raise ValueError(f"Row {row} out of range (view has {count} rows)")
    expr = (
        f"itemAtCell(Qt.point({int(column)}, {row}))"
        if _quick.is_type(view, "TableView")
        else f"itemAtIndex({row})"
    )
    if _quick.is_type(view, "Repeater"):
        expr = f"itemAt({row})"
    item = _quick.qml_eval(view, expr)
    scrollable = _quick.is_type(view, "Flickable")
    for _ in range(8):  # views create and place delegates asynchronously
        if item is not None and (not scrollable or _fully_visible(view, item)):
            break
        position_at(view, row, column)
        item = _quick.qml_eval(view, expr)
    if item is None:
        raise ValueError(f"Row {row} has no delegate (is the view's model populated and shown?)")
    return item


def tab_button(item: Any, tab: int | str) -> Any:
    """The TabButton of a TabBar (or any Container) addressed by index or text."""
    count = int(item.property("count") or 0)
    if isinstance(tab, str):
        labels = [str(_quick.qml_eval(item, f"itemAt({i}).text")) for i in range(count)]
        matches = [i for i, t in enumerate(labels) if tab.lower() in t.lower()]
        if not matches:
            raise ValueError(f"No tab with text {tab!r}. Tabs: {labels}")
        tab = matches[0]
    if not 0 <= int(tab) < count:
        raise ValueError(f"Tab {tab} out of range (0..{count - 1})")
    return _quick.qml_eval(item, f"itemAt({int(tab)})")


# ------------------------------------------------------------------- popups


def _windows() -> list[Any]:
    """Every Quick window, including the internal window of each QQuickWidget."""
    return [*_quick.quick_windows(), *(w.quickWindow() for w in _quick.quick_widgets())]


def overlay_items(window: Any) -> list[Any]:
    """Popup items currently shown in ``window``'s overlay (topmost last)."""
    return [
        item
        for item in _quick.popup_items()
        if _quick.owning_window(item) is window and item.isVisible()
    ]


def open_popups(window: Any | None = None) -> list[Any]:
    """Open ``Popup``/``Dialog``/``Menu`` objects (not items); the topmost is last."""
    popups: list[Any] = []
    for win in [window] if window is not None else _windows():
        for popup_item in overlay_items(win):
            popup = popup_item.parent()
            if popup is not None and popup.property("visible"):
                popups.append(popup)
    return popups


def popup_kind(popup: Any) -> str:
    chain = _quick.type_chain(popup)
    for kind in ("Dialog", "Menu", "ComboBox", "ToolTip", "Drawer"):
        if kind in chain:
            return kind.lower()
    return "popup"


def menu_items(window: Any, text: str) -> list[Any]:
    """Visible ``MenuItem``/``Action`` items whose label matches ``text`` in open menus."""
    wanted = text.replace("&", "").strip().casefold()
    found = []
    for popup_item in overlay_items(window):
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


def _popup_buttons(popup: Any) -> list[Any]:
    """Clickable button items (footer DialogButtonBox / header) of a popup."""
    buttons = []
    stack = [_popup_item(popup)]
    while stack:
        item = stack.pop()
        if "AbstractButton" in _quick.type_chain(item) and item.isVisible():
            buttons.append(item)
        stack.extend(item.childItems())
    return buttons


def _popup_item(popup: Any) -> Any:
    if _quick.is_item(popup):
        return popup
    for window in _windows():
        for item in overlay_items(window):
            if item.parent() is popup:
                return item
    raise ValueError(f"{_quick.qml_type(popup)} is not open (no popup item in any overlay)")


def describe_popup(registry: RefRegistry, popup: Any) -> dict[str, Any]:
    info: dict[str, Any] = {
        "kind": popup_kind(popup),
        "ref": registry.register(popup),
        "class": _quick.qml_type(popup),
        "object_name": popup.objectName(),
        "visible": bool(popup.property("visible")),
        "modal": bool(popup.property("modal")),
        "opened": bool(popup.property("opened")),
    }
    title = popup.property("title")
    if isinstance(title, str):
        info["title"] = title
    items = _popup_buttons(popup)
    info["buttons"] = [str(b.property("text")) for b in items if b.property("text")]
    return info


def find_popup(registry: RefRegistry, ref: str | None) -> Any:
    if ref is not None:
        obj: Any = registry.resolve_or_raise(ref)
        if _quick.is_item(obj) and "PopupItem" in _quick.type_chain(obj):
            return obj.parent()
        if "Popup" in _quick.type_chain(obj):
            return obj
        raise ValueError(f"Ref {ref} ({type(obj).__name__}) is not a QML Popup/Dialog/Menu")
    popups = open_popups()
    if not popups:
        raise ValueError("No QML popup or dialog is open")
    modal = [p for p in popups if p.property("modal")]
    return (modal or popups)[-1]


def has_open_popup() -> bool:
    return _quick.quick_module() is not None and bool(open_popups())


def is_popup(obj: Any) -> bool:
    return (
        obj is not None
        and isinstance(obj, QtCore.QObject)
        and not _quick.is_item(obj)
        and "Popup" in _quick.type_chain(obj)
    ) or (_quick.is_item(obj) and "PopupItem" in _quick.type_chain(obj))


def popup_action(
    quick_input: Any,
    registry: RefRegistry,
    action: str,
    ref: str | None,
    button: str | None,
    value: Any,
) -> dict[str, Any]:
    popup = find_popup(registry, ref)
    if action == "detect":
        return describe_popup(registry, popup)
    if action == "fill":
        if value is None:
            raise ValueError("fill needs value (text typed into the popup's text field)")
        _fill_popup(quick_input, popup, value)
        return describe_popup(registry, popup)
    if action in ("accept", "reject"):
        if popup.property("visible"):  # let the open transition finish before clicking inside
            qi.wait_until(lambda: bool(popup.property("opened")), 3000, "popup to finish opening")
        if value is not None:
            _fill_popup(quick_input, popup, value)
        clicked = None
        if button is not None:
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
            "kind": popup_kind(popup),
            "clicked": clicked,
            "visible": bool(popup.property("visible")),
        }
    if action == "open":
        _quick.qml_eval(popup, "open()")
        qi.wait_until(lambda: bool(popup.property("opened")), 3000, "popup to open")
        return describe_popup(registry, popup)
    raise ValueError(f"Unknown action {action!r} (detect, fill, accept, reject, open)")


def _fill_popup(quick_input: Any, popup: Any, value: Any) -> None:
    stack = [_popup_item(popup)]
    while stack:
        item = stack.pop()
        if _quick.is_type(item, "TextInput", "TextEdit") and item.isVisible():
            quick_input.keys(
                registry_ref(quick_input, item), None, "press", str(value), "keys", True, 0
            )
            return
        stack.extend(item.childItems())
    raise ValueError("The popup has no text field to fill")


def registry_ref(quick_input: Any, item: Any) -> str:
    return str(quick_input._registry.register(item))


# --------------------------------------------------------------- controls


def set_value(
    quick_input: Any, registry: RefRegistry, obj: Any, value: Any, step: int | None
) -> dict[str, Any]:
    """Slider / SpinBox / Switch / CheckBox / RadioButton / ComboBox / TextField."""
    if not _quick.is_item(obj):
        raise ValueError("set_value needs a QQuickItem control")
    chain = _quick.type_chain(obj)
    if "ComboBox" in chain:
        return _set_combo(quick_input, obj, value, step)
    if "SpinBox" in chain:
        return _set_spin(quick_input, obj, value, step)
    if "Slider" in chain or "RangeSlider" in chain:
        return _set_slider(quick_input, obj, value, step)
    if "Dial" in chain:
        raise ValueError("Dial is not supported; set it with set_property('value')")
    if "AbstractButton" in chain and bool(obj.property("checkable")):
        want = bool(value) if value is not None else not bool(obj.property("checked"))
        if bool(obj.property("checked")) != want:
            _click(quick_input, obj)
        return {"ok": True, "checked": bool(obj.property("checked")), "qml": True}
    if "TextInput" in chain or "TextEdit" in chain or "TextField" in chain or "TextArea" in chain:
        quick_input.keys(registry_ref(quick_input, obj), None, "press", str(value), "keys", True, 0)
        return {"ok": True, "text": redact_text(obj, str(obj.property("text"))), "qml": True}
    raise ValueError(f"set_value does not support {_quick.qml_type(obj)}")


def _click(quick_input: Any, item: Any) -> None:
    target = quick_input.target(item)
    quick_input.check(target, force=False)
    quick_input._mouse_call("mouseClick", target, "left", QtCore.Qt.KeyboardModifier.NoModifier)
    qi.pump(30)


def _set_combo(quick_input: Any, combo: Any, value: Any, step: int | None) -> dict[str, Any]:
    count = int(combo.property("count"))
    current = int(combo.property("currentIndex"))
    if step is not None:
        index = current + int(step)
    elif isinstance(value, int) and not isinstance(value, bool):
        index = value
    else:
        text = str(value)
        index = int(_quick.qml_eval(combo, f"find({_js_str(text)}, Qt.MatchFixedString)"))
        if index < 0:
            index = int(_quick.qml_eval(combo, f"find({_js_str(text)}, Qt.MatchContains)"))
        if index < 0:
            names = [str(_quick.qml_eval(combo, f"textAt({i})")) for i in range(count)]
            raise ValueError(f"No combo entry {value!r}. Entries: {names}")
    if not 0 <= index < count:
        raise ValueError(f"Index {index} out of range (0..{count - 1})")
    if index != current:
        _click(quick_input, combo)  # open the popup like a user would
        qi.wait_until(lambda: bool(_quick.qml_eval(combo, "popup.opened")), 3000, "combo popup")
        view = _quick.qml_eval(combo, "popup.contentItem")
        item = delegate(view, index, None)
        _click(quick_input, item)
        qi.wait_until(lambda: not _quick.qml_eval(combo, "popup.visible"), 3000, "popup close")
    return {
        "ok": int(combo.property("currentIndex")) == index,
        "current": int(combo.property("currentIndex")),
        "text": str(combo.property("currentText")),
        "qml": True,
    }


def _js_str(text: str) -> str:
    import json

    return json.dumps(text)


def _set_spin(quick_input: Any, spin: Any, value: Any, step: int | None) -> dict[str, Any]:
    stepsize = float(spin.property("stepSize") or 1)
    lo, hi = float(spin.property("from")), float(spin.property("to"))
    current = float(spin.property("value"))
    goal = current + int(step) * stepsize if step is not None else float(value)
    if not lo <= goal <= hi:
        raise ValueError(f"Value {goal:g} out of range ({lo:g}..{hi:g})")
    presses = round((goal - current) / stepsize)
    which = "up" if presses > 0 else "down"
    indicator = _quick.qml_eval(spin, f"{which}.indicator")
    for _ in range(abs(presses)):
        _click(quick_input, indicator)
    return {
        "ok": float(spin.property("value")) == goal,
        "value": spin.property("value"),
        "qml": True,
    }


def _set_slider(quick_input: Any, slider: Any, value: Any, step: int | None) -> dict[str, Any]:
    lo, hi = float(slider.property("from")), float(slider.property("to"))
    current = float(slider.property("value"))
    goal = current + int(step) * float(slider.property("stepSize") or 1) if step is not None \
        else float(value)  # fmt: skip
    if not lo <= goal <= hi:
        raise ValueError(f"Value {goal:g} out of range ({lo:g}..{hi:g})")
    handle = _quick.qml_eval(slider, "handle")
    horizontal = bool(_quick.qml_eval(slider, "horizontal"))
    frac = 0.0 if hi == lo else (goal - lo) / (hi - lo)
    if horizontal:
        span = float(slider.property("availableWidth")) - handle.width()
        pad = float(slider.property("leftPadding"))
        delta = QtCore.QPointF(pad + frac * span - handle.x(), 0)
    else:
        span = float(slider.property("availableHeight")) - handle.height()
        pad = float(slider.property("topPadding"))
        delta = QtCore.QPointF(0, pad + (1 - frac) * span - handle.y())
    source = {"ref": registry_ref(quick_input, handle)}
    quick_input.drag(source, None, [round(delta.x()), round(delta.y())], "left", None, 6, 0)
    return {"ok": abs(float(slider.property("value")) - goal) < 1e-6 + (hi - lo) * 0.02,
            "value": slider.property("value"), "qml": True}  # fmt: skip


# ----------------------------------------------------------- containers (tabs)


def container(quick_input: Any, obj: Any, action: str, target: Any) -> dict[str, Any]:
    if not _quick.is_item(obj) or not _quick.is_type(
        obj, "TabBar", "Container", "SwipeView", "StackLayout"
    ):
        raise ValueError(f"{_quick.qml_type(obj)} is not a TabBar/SwipeView/StackLayout")
    count = int(obj.property("count") or 0)
    labels = []
    if _quick.is_type(obj, "TabBar"):
        labels = [str(_quick.qml_eval(obj, f"itemAt({i}).text")) for i in range(count)]
    if action == "info":
        return {"class": _quick.qml_type(obj), "tabs": labels, "count": count,
                "current": int(obj.property("currentIndex")), "qml": True}  # fmt: skip
    if action != "select":
        raise ValueError(f"Unknown action {action!r} for QML containers (info, select)")
    if target is None:
        raise ValueError("select needs target (text or index)")
    if _quick.is_type(obj, "TabBar"):
        button = tab_button(obj, target)
        _click(quick_input, button)
    else:
        index = int(target)
        if not 0 <= index < count:
            raise ValueError(f"Page {index} out of range (0..{count - 1})")
        obj.setProperty("currentIndex", index)
        qi.pump(30)
    return {"ok": True, "current": int(obj.property("currentIndex")), "qml": True}


# ----------------------------------------------------------------- item views


def item_view(
    quick_input: Any,
    registry: RefRegistry,
    obj: Any,
    action: str,
    text: str | None,
    row: int | None,
    column: int | None,
    exact: bool,
    value: Any,
    limit: int,
) -> dict[str, Any]:
    view = view_of(obj)
    if action == "count":
        return {"rows": row_count(view), "class": _quick.qml_type(view), "qml": True,
                "columns": int(view.property("columns") or 1)}  # fmt: skip
    if action == "read":
        rows = model_rows(view, limit)
        return {"rows": rows, "total": row_count(view), "qml": True}
    if action == "find":
        if text is None:
            raise ValueError("find needs text")
        wanted = text.casefold()
        hits = []

        def matches(label: str) -> bool:
            return label.casefold() == wanted if exact else wanted in label.casefold()

        for i, entry in enumerate(model_rows(view)):
            if matches(_row_text(entry)):
                hits.append({"row": i, "text": _row_text(entry)})
        if not hits:  # the visible text comes from the delegate, not the model data
            for i in range(min(row_count(view), SCAN_LIMIT)):
                label = delegate(view, i, None, column or 0).property("text")
                if isinstance(label, str) and matches(label):
                    hits.append({"row": i, "text": label})
        return {"count": len(hits), "matches": hits[:limit], "qml": True}
    if action == "selected":
        return {"current_index": int(view.property("currentIndex")) if not
                _quick.is_type(view, "TableView") else None, "qml": True}  # fmt: skip
    if action == "select":
        item = delegate(view, row, text, column or 0)
        _click(quick_input, item)
        return {"ok": True, "qml": True, "delegate": qi.describe_item(registry, item),
                "current_index": view.property("currentIndex")}  # fmt: skip
    if action == "edit":
        model = view.property("model")
        index = row if row is not None else row_for_text(view, str(text))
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


# --------------------------------------------------------- expectations/waits


def read_text(obj: Any) -> str:
    for prop in ("text", "currentText", "title", "displayText"):
        value = obj.property(prop)
        if isinstance(value, str):
            return redact_text(obj, value)
    return _quick.item_text(obj)  # no text-bearing property: "" rather than an error


def expect_value(obj: Any, kind: str, property_name: str | None) -> tuple[Any, bool] | None:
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
        count = obj.property("count")
        if count is None:
            raise ValueError(f"{_quick.qml_type(obj)} has no count property")
        return int(count), True
    if kind == "geometry":
        x, y, w, h = _quick.item_scene_rect(obj)
        return {"x": round(x), "y": round(y), "width": round(w), "height": round(h)}, True
    if kind == "actionable":
        center = obj.mapToScene(QtCore.QPointF(obj.width() / 2, obj.height() / 2))
        report = qi.actionability(None, obj, center)
        return report["actionable"], True
    return None


def model_data(obj: Any, row: int, column: int) -> Any:
    view = view_of(obj)
    entry = model_rows(view, row + 1, column)
    if row >= len(entry):
        raise ValueError(f"Row {row} out of range")
    return entry[row]


def find_in_tree(root: Any, object_name: str) -> Any | None:
    """Breadth-first search of an item tree by ``objectName`` (includes ``root``)."""
    return next((i for i in _quick.iter_items(root) if i.objectName() == object_name), None)


def find_item(object_name: str) -> Any | None:
    """A visible QQuickItem called ``object_name`` in any Qt Quick window, else ``None``."""
    if _quick.quick_module() is None:
        return None
    for window in _windows():
        if not window.isVisible():
            continue
        item = find_in_tree(window.contentItem(), object_name)
        if item is not None and item.isVisible():
            return item
    return None


def window_count() -> int:
    return len([w for w in _windows() if w.isVisible()]) if _quick.quick_module() is not None else 0


def windows_matching(window_title: str, class_name: str, popups: bool) -> list[Any]:
    """Visible Qt Quick windows (``popups=False``) or open QML popups/dialogs (``True``)."""
    if _quick.quick_module() is None:
        return []
    out = open_popups() if popups else [w for w in _windows() if w.isVisible()]
    result = []
    for w in out:
        title = str(w.property("title") or "")
        if window_title and window_title.casefold() not in title.casefold():
            continue
        if class_name and class_name.casefold() not in {n.casefold() for n in _quick.type_chain(w)}:
            continue
        result.append(w)
    return result


def animation_running(obj: Any) -> bool:
    if not _quick.is_item(obj) and "AbstractAnimation" not in _quick.type_chain(obj):
        raise ValueError(f"{_quick.qml_type(obj)} is not a QML animation")
    return bool(obj.property("running"))


def signal_spy(obj: Any, name: str) -> Any:
    """A ``QSignalSpy`` on a QML/QObject signal by name (works for QML-declared signals)."""
    test = qi.qtest()
    if test is None:
        raise ValueError("QtTest is not available; cannot watch QML signals")
    meta = obj.metaObject()
    for i in range(meta.methodCount()):
        method = meta.method(i)
        if method.methodType() == QtCore.QMetaMethod.MethodType.Signal and (
            bytes(method.name()).decode() == name
        ):
            return test.QSignalSpy(obj, method)
    raise ValueError(f"{type(obj).__name__} has no signal {name!r}")


def wait_signal(obj: Any, name: str, timeout_ms: int) -> list[Any] | None:
    spy = signal_spy(obj, name)
    deadline = time.monotonic() + timeout_ms / 1000.0
    while spy.count() == 0:
        if time.monotonic() >= deadline:
            return None
        QtWidgets.QApplication.processEvents()
        QtCore.QThread.msleep(10)
    return [repr(a) for a in spy.at(0)]


def emit_qml_signal(obj: Any, name: str, args: list[Any]) -> None:
    """Emit the QML signal ``name`` on ``obj`` (JSON ``args`` become JS literals)."""
    import json

    _quick.qml_eval(obj, f"{name}({', '.join(json.dumps(a) for a in args)})")
    qi.pump(0)


def _qml_animations() -> list[Any]:
    found: list[Any] = []
    for window in _windows():
        for child in window.findChildren(QtCore.QObject):
            if "AbstractAnimation" in _quick.type_chain(child):
                found.append(child)
    return found


def animations(action: str, ms: int) -> list[dict[str, Any]]:
    """QML ``Animation`` objects (list, or ``finish`` them via ``complete()``)."""
    out = []
    for anim in _qml_animations():
        running = bool(anim.property("running"))
        if action == "finish" and running:
            _quick.qml_eval(anim, "complete()")
            running = bool(anim.property("running"))
        elif action == "advance" and ms:
            log.debug("advance is not supported for QML animations; use finish")
        out.append(
            {
                "class": _quick.qml_type(anim),
                "object_name": anim.objectName(),
                "state": "Running" if running else "Stopped",
                "current_ms": None,
                "total_ms": int(anim.property("duration") or -1),
                "qml": True,
            }
        )
    return out


# ----------------------------------------------------- menus, actions, tooltips


def _clean(text: Any) -> str:
    return str(text or "").replace("&", "").strip()


def _qml_call(obj: Any, expression: str) -> Any:
    """``qml_eval`` that reports ``None`` when the expression fails (a missing member)."""
    try:
        return _quick.qml_eval(obj, expression)
    except ValueError:
        log.debug("QML expression %r failed on %s", expression, type(obj).__name__)
        return None


def is_quick_actionable(obj: Any) -> bool:
    """A Quick object ``qt_trigger_action`` handles: items, popups (menus) and ``Action``s."""
    if not isinstance(obj, QtCore.QObject) or isinstance(obj, QtWidgets.QWidget):
        return False
    if _quick.quick_module() is None:
        return False
    return _quick.is_quick(obj) or is_popup(obj) or "Action" in _quick.type_chain(obj)


def is_menu(obj: Any) -> bool:
    """A QML ``Menu`` (a popup object, or the item inside its overlay)."""
    if not isinstance(obj, QtCore.QObject) or isinstance(obj, QtWidgets.QWidget):
        return False
    return "Menu" in _quick.type_chain(obj) and "MenuBar" not in _quick.type_chain(obj)


def menu_items_of(menu: Any) -> list[Any]:
    """The ``MenuItem`` / ``MenuSeparator`` items of a QML ``Menu``, in order."""
    count = int(_qml_call(menu, "count") or 0)
    items = [_qml_call(menu, f"itemAt({i})") for i in range(count)]
    return [item for item in items if item is not None]


def describe_menu_item(item: Any) -> dict[str, Any]:
    chain = _quick.type_chain(item)
    entry: dict[str, Any] = {
        "text": _clean(item.property("text") or item.property("title")),
        "enabled": bool(item.property("enabled")),
        "separator": "MenuSeparator" in chain,
    }
    if bool(item.property("checkable")):
        entry["checked"] = bool(item.property("checked"))
    entry["submenu"] = _qml_call(item, "subMenu") is not None
    return entry


def menu_entries(menu: Any) -> list[dict[str, Any]]:
    """What ``qt_menu_items`` reports for a QML ``Menu``."""
    return [describe_menu_item(item) for item in menu_items_of(menu)]


def _pick_item(items: list[Any], action_text: str | None, action_index: int | None) -> Any:
    if (action_text is None) == (action_index is None):
        raise ValueError("Provide exactly one of action_text or action_index")
    if action_index is not None:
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


def trigger_item(quick_input: Any, item: Any) -> dict[str, Any]:
    """Trigger a ``MenuItem`` / button: a real click when it is on screen, else its signal."""
    label = _clean(item.property("text"))
    if "MenuSeparator" in _quick.type_chain(item):
        raise ValueError("Cannot trigger a separator")
    if not bool(item.property("enabled")):
        raise ValueError(f"Action {label!r} is disabled")
    if _quick.effective_visible(item):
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
    quick_input: Any, obj: Any, action_text: str | None, action_index: int | None
) -> dict[str, Any]:
    """``qt_trigger_action`` for a QML ``Menu``, ``Action`` or a control with an ``action``."""
    if _quick.is_item(obj) and "PopupItem" in _quick.type_chain(obj):
        obj = obj.parent()
    chain = _quick.type_chain(obj)
    if is_menu(obj):
        return trigger_item(quick_input, _pick_item(menu_items_of(obj), action_text, action_index))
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


def _menu_bar_menus(bar: Any) -> list[Any]:
    count = int(_qml_call(bar, "count") or 0)
    return [m for m in (_qml_call(bar, f"menuAt({i})") for i in range(count)) if m is not None]


def menu_root(registry: RefRegistry, ref: str | None) -> list[Any]:
    """The top-level menus for ``qt_menu``: a ``MenuBar``'s menus, or one ``Menu``."""
    obj: Any = None
    if ref is not None:
        obj = registry.resolve_or_raise(ref)
        if _quick.is_item(obj) and "PopupItem" in _quick.type_chain(obj):
            obj = obj.parent()
        if is_menu(obj):
            return [obj]
        if _quick.is_item(obj) and "MenuBar" in _quick.type_chain(obj):
            return _menu_bar_menus(obj)
        if _quick.is_quick_window(obj):
            bar = _qml_call(obj, "menuBar")
            if bar is not None:
                return _menu_bar_menus(bar)
        raise ValueError(f"{type(obj).__name__} is not a QML window, MenuBar or Menu")
    for window in _quick.quick_windows():
        if window.isVisible():
            bar = _qml_call(window, "menuBar")
            if bar is not None:
                return _menu_bar_menus(bar)
    raise ValueError("No visible QML window with a menu bar; pass ref")


def menu_path(
    quick_input: Any, registry: RefRegistry, ref: str | None, path: str, action: str
) -> dict[str, Any]:
    """``File > Export > PNG`` through QML ``MenuBar`` / ``Menu`` objects."""
    if action not in ("trigger", "list", "check"):
        raise ValueError(f"Unknown action {action!r} (trigger, list, check)")
    segments = [s.strip() for s in path.split(">") if s.strip()]
    menus = menu_root(registry, ref)
    walked: list[str] = []
    current: Any = None  # the Menu whose items the next segment is looked up in
    found: Any = None
    for index, segment in enumerate(segments):
        if index == 0 and (ref is None or not is_menu(registry.resolve(ref))):
            candidates = menus  # a MenuBar's menus are matched on their title
            labels = [_clean(m.property("title")) for m in candidates]
        else:
            candidates = menu_items_of(current if current is not None else menus[0])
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
            sub = _qml_call(match, "subMenu")
            if sub is not None:
                current = sub
    if found is None:  # empty path: list the root
        return {
            "ok": True,
            "path": [],
            "items": [{"text": _clean(m.property("title"))} for m in menus],
        }
    opens_menu = is_menu(found) or _qml_call(found, "subMenu") is not None
    if action == "list" or (opens_menu and action != "check"):
        return {"ok": True, "path": walked, "items": menu_entries(current)}
    if action == "check":
        return {"ok": True, "path": walked, **describe_menu_item(found)}
    trigger_item(quick_input, found)
    return {"ok": True, "path": walked, **describe_menu_item(found)}


def tooltip_of(obj: Any) -> dict[str, Any]:
    """The ``ToolTip.text`` declared on a QML item (attached property or child ``ToolTip``)."""
    text = ""
    for child in obj.children():
        chain = _quick.type_chain(child)
        if "ToolTipAttached" in chain or "ToolTip" in chain:
            value = child.property("text")
            if value:
                text = str(value)
                break
    return {"text": text, "tooltip": text, "status_tip": "", "qml": True}
