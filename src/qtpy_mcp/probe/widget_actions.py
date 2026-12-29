"""Widget-specific actions: set values, containers (tabs, pages...), menus by path, hints."""

from __future__ import annotations

from typing import TYPE_CHECKING, TypeGuard

from qtpy_mcp.json_types import JSON, to_qt_float, to_qt_int
from qtpy_mcp.probe import _quick, _quick_input, _quick_widgets
from qtpy_mcp.probe._qt import (
    QtCore,
    QtGui,
    QtWidgets,
    active_window,
    running_app,
    scoped,
    top_level_widgets,
)
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.reply_types import (
    ContainerReply,
    MenuAction,
    MenuPathReply,
    SetValueExtra,
    SetValueReply,
    StatusReply,
    TooltipReply,
)

if TYPE_CHECKING:
    from qtpy_mcp.probe._quick_protocols import QuickItemLike, QuickWindowLike

_QApplication = QtWidgets.QApplication
_QWidget = QtWidgets.QWidget
_QComboBox = QtWidgets.QComboBox
_QSpinBox = QtWidgets.QSpinBox
_QDoubleSpinBox = QtWidgets.QDoubleSpinBox
_QAbstractSlider = QtWidgets.QAbstractSlider
_QDateTimeEdit = QtWidgets.QDateTimeEdit
_QCheckBox = QtWidgets.QCheckBox
_QGroupBox = QtWidgets.QGroupBox
_QTabWidget = QtWidgets.QTabWidget
_QTabBar = QtWidgets.QTabBar
_QStackedWidget = QtWidgets.QStackedWidget
_QToolBox = QtWidgets.QToolBox
_QAbstractScrollArea = QtWidgets.QAbstractScrollArea
_QScrollArea = QtWidgets.QScrollArea
_QMenu = QtWidgets.QMenu
_QMenuBar = QtWidgets.QMenuBar
_QMainWindow = QtWidgets.QMainWindow
_QToolButton = QtWidgets.QToolButton
_QToolTip = QtWidgets.QToolTip
_QDate = QtCore.QDate
_QTime = QtCore.QTime
_QDateTime = QtCore.QDateTime
_QPoint = QtCore.QPoint
_QEvent = scoped(QtCore.QEvent)
_QHelpEvent = QtGui.QHelpEvent
_Qt = scoped(QtCore.Qt)


class WidgetActions:
    """Higher-level actions that know about specific Qt widget classes."""

    def __init__(self, registry: RefRegistry) -> None:
        """Act on refs from the given registry."""
        self._registry = registry
        self._quick = _quick_input.QuickInput(registry)

    # ------------------------------------------------------------------ helpers

    def _widget(self, ref: str) -> _QWidget:
        obj = self._registry.resolve_or_raise(ref)

        if not isinstance(obj, _QWidget):
            raise ValueError(f"Ref {ref} ({type(obj).__name__}) is not a QWidget")

        return obj

    # --------------------------------------------------------------- set_value

    def set_value(self, ref: str, value: object = None, step: int | None = None) -> SetValueReply:
        """Set (or step) the value of a combo box, spin box, slider, dial, date/time edit.

        ``value`` meaning depends on the widget: combo box takes item text (str) or index
        (int); spin box/slider/dial a number; date/time edits an ISO string
        (``2024-05-01``, ``13:45:00``, ``2024-05-01T13:45:00``); check boxes a bool.
        ``step`` instead moves relative to the current value by that many steps.
        """
        # Zero is a valid value here, not the same as None.
        if value is None and step is None:  # colint: ignore[API-006]
            raise ValueError("Provide value or step")

        if self._quick.wants(ref):
            return _quick_widgets.set_value(
                self._quick, self._registry, self._quick.resolve(ref), value, step
            )

        widget = self._widget(ref)
        cls = type(widget).__name__
        old: JSON
        extra: SetValueExtra

        if isinstance(widget, _QComboBox):
            old = widget.currentText()

            # Zero is a valid value here, not the same as None.
            if step is not None and value is None:  # colint: ignore[API-006]
                count = _require_combo_count(widget)

                widget.setCurrentIndex(max(0, min(count - 1, widget.currentIndex() + int(step))))
            else:
                widget.setCurrentIndex(self._combo_index(widget, value))

            new: JSON = widget.currentText()
            extra = {"index": widget.currentIndex()}

            if new != old:
                # A user's pick also emits ``activated``; apps (Maya's ``optionMenu``
                # ``changeCommand``) listen to that and not to ``currentIndexChanged``.
                widget.activated.emit(widget.currentIndex())
                widget.textActivated.emit(widget.currentText())
        elif isinstance(widget, _QDateTimeEdit):
            old = widget.dateTime().toString(_Qt.DateFormat.ISODate)

            if value is not None:
                self._set_datetime(widget, str(value))
            else:
                widget.stepBy(int(step or 0))

            new = widget.dateTime().toString(_Qt.DateFormat.ISODate)
            extra = {}
        elif isinstance(widget, (_QSpinBox, _QDoubleSpinBox)):
            old = widget.value()

            if value is not None:
                if isinstance(widget, _QDoubleSpinBox):
                    widget.setValue(to_qt_float(value))
                else:
                    widget.setValue(to_qt_int(value))
            else:
                widget.stepBy(int(step or 0))

            new = widget.value()
            extra = {"min": widget.minimum(), "max": widget.maximum()}
        elif isinstance(widget, _QAbstractSlider):
            old = widget.value()

            if value is not None:
                widget.setValue(to_qt_int(value))
            else:
                widget.setValue(widget.value() + int(step or 0) * widget.singleStep())

            new = widget.value()
            extra = {"min": widget.minimum(), "max": widget.maximum()}
        elif isinstance(widget, (_QCheckBox, QtWidgets.QAbstractButton)) and widget.isCheckable():
            old = widget.isChecked()
            widget.setChecked(bool(value))
            new = widget.isChecked()
            extra = {}
        else:
            raise ValueError(f"qt_set_value does not support {cls}")

        _QApplication.processEvents()
        reply: SetValueReply = {"ok": True, "class": cls, "old": _plain(old), "new": _plain(new)}

        if "index" in extra:
            reply["index"] = extra["index"]

        if "min" in extra:
            reply["min"] = extra["min"]

        if "max" in extra:
            reply["max"] = extra["max"]

        return reply

    @staticmethod
    def _combo_index(combo: _QComboBox, value: object) -> int:
        if isinstance(value, int) and not isinstance(value, bool):
            if value < 0 or value >= combo.count():
                raise ValueError(f"index {value} out of range (0..{combo.count() - 1})")

            return value

        wanted = str(value)
        index = combo.findText(wanted)

        if index < 0:
            lowered = wanted.casefold()

            for i in range(combo.count()):
                if combo.itemText(i).casefold() == lowered:
                    index = i

                    break

        if index < 0:
            index = combo.findData(value)

        if index < 0:
            items = [combo.itemText(i) for i in range(combo.count())]

            raise ValueError(f"No combo item {wanted!r}. Items: {items}")

        return int(index)

    @staticmethod
    def _set_datetime(edit: _QDateTimeEdit, text: str) -> None:
        iso = _Qt.DateFormat.ISODate
        dt = _QDateTime.fromString(text, iso)

        if dt.isValid():
            edit.setDateTime(dt)

            return

        date = _QDate.fromString(text, iso)

        if date.isValid():
            edit.setDate(date)

            return

        time = _QTime.fromString(text, iso)

        if time.isValid():
            edit.setTime(time)

            return

        raise ValueError(f"Cannot parse {text!r}; use ISO format (2024-05-01, 13:45:00)")

    # --------------------------------------------------------------- container

    def container(
        self,
        ref: str,
        action: str = "info",
        target: int | str | None = None,
        checked: bool | None = None,
        x: int | None = None,
        y: int | None = None,
        child_ref: str | None = None,
    ) -> ContainerReply | SetValueReply:
        """Tabs, stacked pages, tool boxes, group boxes and scroll areas.

        ``action``: ``info`` (state), ``select`` (page ``target`` by text/index/objectName),
        ``toggle`` (group box checked, optional ``checked``), ``scroll`` (to ``x``/``y`` or
        so ``child_ref`` becomes visible).
        """
        if self._quick.wants(ref):
            return self._quick_container(ref, action, target, x, y, child_ref)

        widget = self._widget(ref)

        if action == "info":
            return self._container_info(widget)

        if action == "select":
            return self._container_select(widget, target)

        if action == "toggle":
            if not isinstance(widget, _QGroupBox):
                raise ValueError(f"toggle needs a QGroupBox, got {type(widget).__name__}")

            if not widget.isCheckable():
                raise ValueError("Group box is not checkable")

            widget.setChecked(not widget.isChecked() if checked is None else bool(checked))
            _QApplication.processEvents()

            return {"ok": True, "checked": widget.isChecked()}

        if action == "scroll":
            return self._container_scroll(widget, x, y, child_ref)

        raise ValueError(f"Unknown action {action!r} (info, select, toggle, scroll)")

    def _require_child_item(self, child_ref: str) -> QuickItemLike:
        """Resolve a ref that must name a QML item."""
        child = self._quick.resolve(child_ref)

        if not _quick.is_item(child):
            raise ValueError(f"{child_ref} is not a QML item")

        return child

    def _quick_container(
        self,
        ref: str,
        action: str,
        target: int | str | None,
        x: int | None,
        y: int | None,
        child_ref: str | None,
    ) -> ContainerReply | SetValueReply:
        obj = self._quick.resolve(ref)

        if action == "scroll":
            flick = _require_flickable(obj)

            # An empty string is a value of its own here, not the same as None.
            if child_ref is not None:  # colint: ignore[API-006]
                child = self._require_child_item(child_ref)

                _quick_widgets.flick_into_view(flick, child, None, None)

            _quick_widgets.flick_set(
                flick, None if x is None else float(x), None if y is None else float(y)
            )
            _quick_input.pump(30)

            return _flick_reply(flick)

        if action == "toggle":
            if not _quick.is_item(obj) or not obj.property("checkable"):
                raise ValueError("toggle needs a checkable QML control")

            want = (not obj.property("checked")) if x is None else bool(x)

            return _quick_widgets.set_value(self._quick, self._registry, obj, want, None)

        return _quick_widgets.container(self._quick, obj, action, target)

    def _container_info(self, widget: _QWidget) -> ContainerReply:
        cls = type(widget).__name__

        if isinstance(widget, _QTabWidget):
            tabs = [widget.tabText(i) for i in range(widget.count())]

            return {"class": cls, "tabs": tabs, "current": widget.currentIndex()}

        if isinstance(widget, _QTabBar):
            tabs = [widget.tabText(i) for i in range(widget.count())]

            return {"class": cls, "tabs": tabs, "current": widget.currentIndex()}

        if isinstance(widget, _QToolBox):
            pages = [widget.itemText(i) for i in range(widget.count())]

            return {"class": cls, "pages": pages, "current": widget.currentIndex()}

        if isinstance(widget, _QStackedWidget):
            pages = _page_names(widget)

            return {"class": cls, "pages": pages, "current": widget.currentIndex()}

        if isinstance(widget, _QGroupBox):
            return {
                "class": cls,
                "title": widget.title(),
                "checkable": widget.isCheckable(),
                "checked": widget.isChecked(),
            }

        if isinstance(widget, _QAbstractScrollArea):
            return _scroll_area_info(cls, widget)

        raise ValueError(f"{cls} is not a tab/stack/toolbox/group box/scroll area")

    def _container_select(self, widget: _QWidget, target: int | str | None) -> ContainerReply:
        # An empty string is a value of its own here, not the same as None.
        if target is None:  # colint: ignore[API-006]
            raise ValueError("select needs target (text, index or objectName)")

        if isinstance(widget, (_QTabWidget, _QTabBar)):
            labels = [widget.tabText(i) for i in range(widget.count())]
        elif isinstance(widget, _QToolBox):
            labels = [widget.itemText(i) for i in range(widget.count())]
        elif isinstance(widget, _QStackedWidget):
            labels = _page_names(widget)
        else:
            raise ValueError(f"select not supported on {type(widget).__name__}")

        index = _require_page_index(labels, target)

        widget.setCurrentIndex(index)
        _QApplication.processEvents()

        return {"ok": True, "current": widget.currentIndex(), "label": labels[index]}

    def _container_scroll(
        self, widget: _QWidget, x: int | None, y: int | None, child_ref: str | None
    ) -> ContainerReply:
        if not isinstance(widget, _QAbstractScrollArea):
            raise ValueError(f"scroll needs a scroll area, got {type(widget).__name__}")

        # An empty string is a value of its own here, not the same as None.
        if child_ref is not None:  # colint: ignore[API-006]
            child = self._widget(child_ref)

            if isinstance(widget, _QScrollArea):
                widget.ensureWidgetVisible(child)
            else:
                raise ValueError("child_ref needs a QScrollArea; use x/y instead")

        # Zero is a valid value here, not the same as None.
        if x is not None:  # colint: ignore[API-006]
            widget.horizontalScrollBar().setValue(int(x))

        # Zero is a valid value here, not the same as None.
        if y is not None:  # colint: ignore[API-006]
            widget.verticalScrollBar().setValue(int(y))

        _QApplication.processEvents()

        return {
            "ok": True,
            "x": widget.horizontalScrollBar().value(),
            "y": widget.verticalScrollBar().value(),
        }

    # -------------------------------------------------------------------- menus

    def _walk_menu_path(
        self, root: QtWidgets.QMenu | QtWidgets.QMenuBar, segments: list[str]
    ) -> tuple[QtWidgets.QMenu | QtWidgets.QMenuBar, QtGui.QAction | None, list[str]]:
        """Follow action texts, returning the menu, last action and texts walked."""
        current: _QMenu | _QMenuBar = root
        found: QtGui.QAction | None = None
        walked: list[str] = []

        for segment in segments:
            candidate = self._find_action(current, segment)

            if candidate is None:
                raise ValueError(
                    f"No menu item {segment!r} after {' > '.join(walked) or '(root)'}. "
                    f"Available: {self._action_labels(current)}"
                )

            found = candidate
            walked.append(_clean(candidate.text()))
            sub = candidate.menu()

            if sub is not None:
                # Apps such as Maya fill a menu from its aboutToShow handler, so a menu that
                # was never opened is empty until it is told it is about to be.
                sub.aboutToShow.emit()
                current = sub

        return current, found, walked

    def menu_path(
        self, path: str = "", ref: str | None = None, action: str = "trigger"
    ) -> MenuPathReply:
        """Walk ``File > Export > PNG`` from a menu bar, menu or tool button.

        ``ref`` may be a QMainWindow, QMenuBar, QMenu or QToolButton with a menu; default
        is the active (or first visible) main window's menu bar. ``action`` is ``trigger``
        (default), ``list`` (items at that path) or ``check`` (state of the action).
        """
        if self._quick_menu_wanted(ref):
            return _quick_widgets.menu_path(self._quick, self._registry, ref, path, action)

        root = self._menu_root(ref)
        segments = [s.strip() for s in path.split(">") if s.strip()]
        current, found, walked = self._walk_menu_path(root, segments)

        if action == "list" or (found is None) or (found.menu() is not None and action != "check"):
            menu = current

            return {"ok": True, "path": walked, "items": self._describe_actions(menu)}

        if action == "check":
            return self._action_reply(walked, found)

        if action != "trigger":
            raise ValueError(f"Unknown action {action!r} (trigger, list, check)")

        if not found.isEnabled():
            raise ValueError(f"Menu item {' > '.join(walked)!r} is disabled")

        found.trigger()
        _QApplication.processEvents()

        return self._action_reply(walked, found)

    def _action_reply(self, walked: list[str], act: QtGui.QAction) -> MenuPathReply:
        info = self._describe_action(act)

        return {
            "ok": True,
            "path": walked,
            "text": info["text"],
            "enabled": info["enabled"],
            "checkable": info["checkable"],
            "checked": info["checked"],
            "submenu": info["submenu"],
            "shortcut": info["shortcut"],
        }

    def _quick_menu_wanted(self, ref: str | None) -> bool:
        """Whether ``qt_menu`` should walk QML menus: a Quick ref, or no ref and no widget menu."""
        # An empty string is a value of its own here, not the same as None.
        if ref is not None:  # colint: ignore[API-006]
            obj = self._registry.resolve(ref)

            return (
                obj is not None
                and not isinstance(obj, QtWidgets.QWidget)
                and (
                    _quick.is_quick(obj)
                    or _quick_widgets.is_menu(obj)
                    or (_quick.is_item(obj) and "PopupItem" in _quick.type_chain(obj))
                )
            )

        try:
            self._menu_root(None)
        except ValueError:
            return _quick.quick_module() is not None and bool(_quick.quick_windows())

        return False

    def _menu_bar_of_ref(self, ref: str) -> _QMenu | _QMenuBar:
        """Return the menu or menu bar that a ref stands for."""
        obj = self._registry.resolve_or_raise(ref)
        _quick.reject_quick(
            obj,
            ref,
            "a window, menu bar or menu",
            "Choose from a Quick Menu with qt_mouse(action='context_menu', choose=...) "
            "or qt_dialog.",
        )

        if _is_main_window(obj):
            bar = _main_window_menu_bar(obj)

            if bar is None:
                raise ValueError(f"{type(obj).__name__} has no menu bar")

            return bar

        if isinstance(obj, _QToolButton):
            menu = obj.menu()

            if menu is None:
                raise ValueError("Tool button has no menu")

            return menu

        if isinstance(obj, (_QMenu, _QMenuBar)):
            return obj

        raise ValueError(f"{type(obj).__name__} is not a window, menu bar, menu or tool button")

    def _menu_root(self, ref: str | None) -> _QMenu | _QMenuBar:
        # An empty string is a value of its own here, not the same as None.
        if ref is not None:  # colint: ignore[API-006]
            return self._menu_bar_of_ref(ref)

        windows = _main_windows()

        return _first_menu_bar(windows)

    @staticmethod
    def _find_action(container: _QMenu | _QMenuBar, label: str) -> QtGui.QAction | None:
        wanted = _norm(label)

        for act in container.actions():
            if not act.isSeparator() and _norm(act.text()) == wanted:
                return act

        return None

    @staticmethod
    def _action_labels(container: _QMenu | _QMenuBar) -> list[str]:
        return [_clean(a.text()) for a in container.actions() if not a.isSeparator()]

    @staticmethod
    def _describe_action(act: QtGui.QAction) -> MenuAction:
        return {
            "text": _clean(act.text()),
            "enabled": act.isEnabled(),
            "checkable": act.isCheckable(),
            "checked": act.isChecked(),
            "submenu": act.menu() is not None,
            "shortcut": act.shortcut().toString(),
        }

    def _describe_actions(self, container: _QMenu | _QMenuBar) -> list[MenuAction]:
        return [self._describe_action(a) for a in container.actions() if not a.isSeparator()]

    # -------------------------------------------------------------------- hints

    def _read_tooltip(self, ref: str | None) -> StatusReply | TooltipReply:
        """Read the tooltip of a widget or QML object."""
        # An empty string is a value of its own here, not the same as None.
        if ref is None:  # colint: ignore[API-006]
            raise ValueError("tooltip needs ref")

        if self._quick.wants(ref):
            return _quick_widgets.tooltip_of(self._quick.resolve(ref))

        widget = self._widget(ref)
        text = widget.toolTip()
        shown = _show_tooltip(widget)

        return {"text": shown or text, "tooltip": text, "status_tip": widget.statusTip()}

    def read_hint(self, kind: str = "status", ref: str | None = None) -> StatusReply | TooltipReply:
        """Read the status bar (``kind=status``) or a widget's tooltip (``kind=tooltip``).

        Tooltip reading sends a real tooltip event to the widget first, so dynamic
        tooltips (``event()`` overrides) are honoured; falls back to ``toolTip()``.
        """
        if kind == "status":
            return self._status(ref)

        if kind == "tooltip":
            return self._read_tooltip(ref)

        raise ValueError(f"Unknown kind {kind!r} (status, tooltip)")

    def _status(self, ref: str | None) -> StatusReply:
        window = self._widget(ref).window() if ref is not None else self._menu_window()
        bar = _require_status_bar(window)

        labels = [lbl.text() for lbl in bar.findChildren(QtWidgets.QLabel) if lbl.text()]

        return {"text": bar.currentMessage(), "widgets": labels, "visible": bar.isVisible()}

    def _menu_window(self) -> _QWidget:
        app = running_app()
        active = active_window(app) if app is not None else None

        if active is not None and _is_main_window(active):
            return active

        for w in top_level_widgets(app) if app is not None else []:
            if _is_main_window(w) and w.isVisible():
                return w

        raise ValueError("No visible main window; pass ref")


def _clean(text: str) -> str:
    return text.replace("&", "").strip()


def _norm(text: str) -> str:
    return _clean(text).casefold()


def _is_main_window(obj: object) -> TypeGuard[_QWidget]:
    """Whether ``obj`` is a ``QMainWindow``, even when its Python wrapper is a plain ``QWidget``.

    Maya's main window is a C++ ``TmainWindow`` (a ``QMainWindow``) that PySide has no type for, so
    shiboken hands out a ``QWidget`` wrapper and ``isinstance(obj, QMainWindow)`` is false. Qt's
    own meta object still knows the class chain.
    """
    if isinstance(obj, _QMainWindow):
        return True

    return isinstance(obj, _QWidget) and obj.inherits("QMainWindow")


def _main_window_menu_bar(window: _QWidget) -> _QMenuBar | None:
    """The menu bar of a main window (a direct child when the wrapper lacks ``menuBar()``)."""
    if isinstance(window, _QMainWindow):
        return window.menuBar()

    for child in window.children():
        if isinstance(child, _QMenuBar):
            return child

    return None


def _main_window_status_bar(window: _QWidget) -> QtWidgets.QStatusBar | None:
    """The status bar of a main window (a direct child when the wrapper lacks ``statusBar()``)."""
    if isinstance(window, _QMainWindow):
        return window.statusBar()

    for child in window.children():
        if isinstance(child, QtWidgets.QStatusBar):
            return child

    return None


def _page_names(stack: QtWidgets.QStackedWidget) -> list[str]:
    """``objectName`` of every page of a stacked widget (empty string for a missing page)."""
    pages = (stack.widget(i) for i in range(stack.count()))

    return [page.objectName() if page is not None else "" for page in pages]


def _require_combo_count(widget: QtWidgets.QComboBox) -> int:
    """Return the combo box's item count, rejecting an empty one."""
    count = widget.count()

    if count == 0:
        raise ValueError("Combo box has no items")

    return count


def _require_flickable(obj: QuickItemLike | QuickWindowLike) -> QuickItemLike:
    """Return the Flickable behind a QML object."""
    flick = _quick_widgets.flickable_of(obj)

    if flick is None:
        raise ValueError(f"{_quick.qml_type(obj)} is not a Flickable/ListView")

    return flick


def _scroll_area_info(cls: str, widget: QtWidgets.QAbstractScrollArea) -> ContainerReply:
    """Describe the scroll bars of a scroll area."""
    h, v = widget.horizontalScrollBar(), widget.verticalScrollBar()

    return {
        "class": cls,
        "h": {"value": h.value(), "min": h.minimum(), "max": h.maximum()},
        "v": {"value": v.value(), "min": v.minimum(), "max": v.maximum()},
    }


def _index_of_label(labels: list[str], target: bool | str) -> int:
    """Return the index of the matching label, or -1."""
    wanted = _norm(str(target))
    matches = [i for i, t in enumerate(labels) if _norm(t) == wanted]

    return matches[0] if matches else -1


def _container_index(labels: list[str], target: int | str) -> int:
    """Turn a label or index into an index, or -1 for no match."""
    if isinstance(target, int) and not isinstance(target, bool):
        index = target
    else:
        index = _index_of_label(labels, target)

    return index


def _main_windows() -> list[QtWidgets.QWidget]:
    """Return the main windows, the active one first."""
    app = running_app()
    active = active_window(app) if app is not None else None
    windows = [active] if _is_main_window(active) else []

    if app is not None:
        windows += [w for w in top_level_widgets(app) if _is_main_window(w)]

    return windows


def _first_menu_bar(windows: list[QtWidgets.QWidget]) -> _QMenu | _QMenuBar:
    """Return the menu bar of the first visible main window."""
    for window in windows:
        bar = _main_window_menu_bar(window) if window.isVisible() else None

        if bar is not None:
            return bar

    raise ValueError("No visible main window with a menu bar; pass ref")


def _require_status_bar(window: QtWidgets.QWidget) -> QtWidgets.QStatusBar:
    """Return the window's status bar."""
    bar = _main_window_status_bar(window) if _is_main_window(window) else None

    if bar is None:
        raise ValueError("Window has no status bar")

    return bar


def _flick_reply(flick: QuickItemLike) -> ContainerReply:
    """Report the Flickable's scroll position."""
    reply: ContainerReply = {"ok": True, "qml": True}
    values = _quick_widgets.flick_values(flick)

    if values is not None:
        reply["x"] = values["x"]
        reply["y"] = values["y"]
        reply["max_x"] = values["max_x"]
        reply["max_y"] = values["max_y"]

    return reply


def _require_page_index(labels: list[str], target: int | str) -> int:
    """Return the page index, rejecting an unknown page."""
    index = _container_index(labels, target)

    if index < 0 or index >= len(labels):
        raise ValueError(f"No page {target!r}. Pages: {labels}")

    return index


def _show_tooltip(widget: QtWidgets.QWidget) -> str:
    """Trigger the widget's tooltip event and read the shown text."""
    shown = ""

    try:
        pos = widget.rect().center()
        event = _QHelpEvent(_QEvent.Type.ToolTip, pos, widget.mapToGlobal(pos))
        _QApplication.sendEvent(widget, event)
        _QApplication.processEvents()
        shown = _QToolTip.text() if hasattr(_QToolTip, "text") else ""
        _QToolTip.hideText()
    except (RuntimeError, TypeError):
        # NOTE: the tooltip could not be shown; report what is known without it.
        pass

    return shown


def _plain(value: object) -> JSON:
    if isinstance(value, (bool, int, float, str)) or value is None:
        return value

    return str(value)
