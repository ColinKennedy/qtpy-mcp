"""Interaction primitives: click, type, key press, property set, slot invoke, wait."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from qtpy_mcp.probe import _quick, _quick_widgets
from qtpy_mcp.probe._json import JsonValue, limit_text
from qtpy_mcp.probe._qt import (
    QtCore,
    QtGui,
    QtWidgets,
    key_target_widget,
    optional,
    require_object_thread,
    running_app,
    scoped,
    top_level_widgets,
)
from qtpy_mcp.probe._quick_input import QuickInput
from qtpy_mcp.probe._targets import default_point
from qtpy_mcp.probe.redaction import REDACTED, TEXT_PROPS, is_secret, redact_text
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.slots import invoke as invoke_method
from qtpy_mcp.reply_types import (
    GetTextReply,
    InputReply,
    InvokeResult,
    SetPropertyReply,
    TriggerActionReply,
    WaitReply,
)

if TYPE_CHECKING:
    from qtpy_mcp.probe._quick_protocols import QtObjectLike

_QEvent = scoped(QtCore.QEvent)
_QObject = QtCore.QObject
_QPointF = QtCore.QPointF
_Qt = scoped(QtCore.Qt)
_QThread = QtCore.QThread
_QKeyEvent = QtGui.QKeyEvent
_QMouseEvent = QtGui.QMouseEvent
_QApplication = QtWidgets.QApplication
_QWidget = QtWidgets.QWidget

_DEFAULT_WAIT_TIMEOUT_MS = 5000
_WAIT_POLL_INTERVAL_MS = 50

BUTTON_MAP = {
    "left": _Qt.MouseButton.LeftButton,
    "right": _Qt.MouseButton.RightButton,
    "middle": _Qt.MouseButton.MiddleButton,
}

MODIFIER_MAP = {
    "shift": _Qt.KeyboardModifier.ShiftModifier,
    "ctrl": _Qt.KeyboardModifier.ControlModifier,
    "alt": _Qt.KeyboardModifier.AltModifier,
    "meta": _Qt.KeyboardModifier.MetaModifier,
}

KEY_MAP: dict[str, int] = {
    "return": _Qt.Key.Key_Return,
    "enter": _Qt.Key.Key_Return,
    "escape": _Qt.Key.Key_Escape,
    "esc": _Qt.Key.Key_Escape,
    "tab": _Qt.Key.Key_Tab,
    "backspace": _Qt.Key.Key_Backspace,
    "delete": _Qt.Key.Key_Delete,
    "space": _Qt.Key.Key_Space,
    "up": _Qt.Key.Key_Up,
    "down": _Qt.Key.Key_Down,
    "left": _Qt.Key.Key_Left,
    "right": _Qt.Key.Key_Right,
    "home": _Qt.Key.Key_Home,
    "end": _Qt.Key.Key_End,
    "pageup": _Qt.Key.Key_PageUp,
    "pagedown": _Qt.Key.Key_PageDown,
    "f1": _Qt.Key.Key_F1,
    "f2": _Qt.Key.Key_F2,
    "f3": _Qt.Key.Key_F3,
    "f4": _Qt.Key.Key_F4,
    "f5": _Qt.Key.Key_F5,
    "f6": _Qt.Key.Key_F6,
    "f7": _Qt.Key.Key_F7,
    "f8": _Qt.Key.Key_F8,
    "f9": _Qt.Key.Key_F9,
    "f10": _Qt.Key.Key_F10,
    "f11": _Qt.Key.Key_F11,
    "f12": _Qt.Key.Key_F12,
}


class Interactor:
    """Synthesizes Qt events for widget interaction."""

    def __init__(self, registry: RefRegistry) -> None:
        """Act on refs from the given registry."""
        self._registry = registry
        self._quick = QuickInput(registry)

    def click(
        self,
        ref: str,
        button: str = "left",
        modifiers: list[str] | None = None,
        position: list[int] | None = None,
    ) -> InputReply:
        """Synthesize a mouse click on a widget or QQuickItem (position is item-local)."""
        if self._quick.wants(ref):
            return self._quick.mouse(ref, "click", button, modifiers, position, force=False)

        widget = self._resolve_widget(ref)

        qt_button = BUTTON_MAP.get(button, _Qt.MouseButton.LeftButton)
        qt_mods = parse_modifiers(modifiers)

        if position:
            pos = _QPointF(float(position[0]), float(position[1]))
        else:
            pos = _QPointF(default_point(widget))

        global_pos = _QPointF(widget.mapToGlobal(pos.toPoint()))

        press = _QMouseEvent(
            _QEvent.Type.MouseButtonPress, pos, global_pos, qt_button, qt_button, qt_mods
        )
        release = _QMouseEvent(
            _QEvent.Type.MouseButtonRelease,
            pos,
            global_pos,
            qt_button,
            _Qt.MouseButton.NoButton,
            qt_mods,
        )

        _QApplication.sendEvent(widget, press)
        _QApplication.sendEvent(widget, release)
        _QApplication.processEvents()

        return {"ok": True}

    def type_text(
        self, ref: str, text: str, clear_first: bool = False, use_clipboard: bool = False
    ) -> InputReply:
        """Type text into a widget by sending key events or via clipboard paste.

        Args:
            ref: Widget ref.
            text: Text to insert.
            clear_first: Select-all + delete before inserting.
            use_clipboard: Paste via Ctrl+V instead of character-by-character key events.
                Use this for multi-line text to prevent each newline from acting as
                a submit (e.g. in IPython/terminal widgets).
        """
        if self._quick.wants(ref):
            method = "paste" if use_clipboard else "keys"

            return self._quick.keys(ref, None, "press", text, method, clear_first, 0)

        widget = self._resolve_widget(ref)
        widget.setFocus()
        _QApplication.processEvents()

        if clear_first:
            delete = _select_and_make_delete(widget)
            _QApplication.sendEvent(widget, delete)
            _QApplication.processEvents()

        if use_clipboard:
            _paste_text(text, widget)
        else:
            _type_characters(text, widget)

        _QApplication.processEvents()

        return {"ok": True}

    def key_press(self, key: str, ref: str | None = None) -> InputReply:
        """Send a key event to a widget or the focused widget."""
        if ref and self._quick.wants(ref):
            return self._quick.keys(ref, key, "press", None, "keys", False, 0)

        if ref:
            widget = self._resolve_widget(ref)
        else:
            focused = key_target_widget(running_app())

            if focused is None:
                if _quick.quick_module() is not None:
                    return self._quick.keys(None, key, "press", None, "keys", False, 0)

                raise ValueError("No focused widget and no ref provided")

            widget = focused

        release = _press_and_make_release(key, widget)
        _QApplication.sendEvent(widget, release)
        _QApplication.processEvents()

        return {"ok": True}

    def _require_ref(self, ref: str) -> object:
        """Resolve a ref, rejecting an unknown one."""
        obj = self._registry.resolve(ref)

        if obj is None:
            raise ValueError(f"Ref not found: {ref}")

        return obj

    def _require_qobject_ref(self, ref: str) -> QtCore.QObject:
        """Resolve a ref that must name a QObject."""
        obj = self._require_ref(ref)

        if not isinstance(obj, _QObject):
            raise ValueError(f"Ref {ref} is not a QObject")

        return obj

    def set_property(self, ref: str, property_name: str, value: object) -> SetPropertyReply:
        """Set a Qt property on a QObject."""
        obj = self._require_qobject_ref(ref)

        require_object_thread(obj, f"set property {property_name!r}")
        old_value = _quick.read_value(obj, property_name)
        ok = obj.setProperty(property_name, value)

        if not ok and obj.metaObject().indexOfProperty(property_name) >= 0:
            # Qt answers false for a declared property when the value has the wrong type.
            cls = type(obj).__name__

            raise ValueError(f"{cls} rejected {value!r} for property {property_name!r}: wrong type")

        _QApplication.processEvents()
        shown = repr(old_value)

        if is_secret(obj) and property_name in TEXT_PROPS and old_value:
            shown = REDACTED

        return {"ok": ok, "old_value": shown}

    def invoke_slot(
        self, ref: str, method_name: str, args: list[JsonValue] | None = None
    ) -> InvokeResult:
        """Call a slot, signal or ``Q_INVOKABLE`` with JSON ``args`` converted to its types."""
        obj = self._require_qobject_ref(ref)

        result = invoke_method(obj, method_name, args)
        _QApplication.processEvents()

        return result

    def wait_for(
        self,
        condition: str,
        timeout_ms: int = _DEFAULT_WAIT_TIMEOUT_MS,
        object_name: str | None = None,
        ref: str | None = None,
        property_name: str | None = None,
        value: object = None,
    ) -> WaitReply:
        """Poll for a UI condition within the Qt event loop."""
        app = running_app()

        if app is None:
            raise ValueError("No QApplication running")

        start = time.monotonic()
        deadline = start + timeout_ms / 1000.0

        if condition == "widget_visible":
            if not object_name:
                raise ValueError("object_name required for widget_visible condition")

            while time.monotonic() < deadline:
                app.processEvents()

                if _find_widget_by_name(object_name) or _quick_widgets.find_item(object_name):
                    elapsed = int((time.monotonic() - start) * 1000)

                    return {"ok": True, "elapsed_ms": elapsed}

                _QThread.msleep(_WAIT_POLL_INTERVAL_MS)
                app.processEvents()

        elif condition == "window_count_changed":
            initial = _shown_window_count(app)

            while time.monotonic() < deadline:
                app.processEvents()

                if _shown_window_count(app) != initial:
                    elapsed = int((time.monotonic() - start) * 1000)

                    return {"ok": True, "elapsed_ms": elapsed}

                _QThread.msleep(_WAIT_POLL_INTERVAL_MS)
                app.processEvents()

        elif condition in ("visible", "enabled", "exists"):
            if not ref:
                raise ValueError(f"ref required for {condition} condition")

            while time.monotonic() < deadline:
                app.processEvents()

                if _ref_condition(self._registry, ref, condition):
                    elapsed = int((time.monotonic() - start) * 1000)

                    return {"ok": True, "elapsed_ms": elapsed}

                _QThread.msleep(_WAIT_POLL_INTERVAL_MS)

        elif condition == "property_equals":
            if not ref or not property_name:
                raise ValueError("ref and property_name required for property_equals condition")

            obj = self._require_qobject_ref(ref)

            while time.monotonic() < deadline:
                app.processEvents()
                self._registry.resolve_or_raise(ref)
                current = _quick.read_value(obj, property_name)

                if current == value:
                    elapsed = int((time.monotonic() - start) * 1000)

                    return {"ok": True, "elapsed_ms": elapsed}

                _QThread.msleep(_WAIT_POLL_INTERVAL_MS)
                app.processEvents()

        else:
            raise ValueError(f"Unknown condition: {condition}")

        raise TimeoutError(f"Timed out after {timeout_ms}ms waiting for condition: {condition}")

    def get_text(self, ref: str) -> GetTextReply:
        """Extract text content from a text-bearing widget."""
        obj = self._require_ref(ref)

        if (_quick.is_item(obj) or _quick.is_quick_window(obj)) and isinstance(obj, QtCore.QObject):
            return _qml_text_reply(obj)

        result = _widget_text_reply(obj)

        if hasattr(obj, "isReadOnly"):
            result["read_only"] = obj.isReadOnly()

        return result

    def trigger_action(
        self,
        ref: str,
        action_text: str | None = None,
        action_index: int | None = None,
    ) -> TriggerActionReply:
        """Trigger a QAction by text or index from any widget with actions()."""
        obj = self._require_ref(ref)

        if isinstance(obj, QtCore.QObject) and _quick_widgets.is_quick_actionable(obj):
            return _quick_widgets.trigger_action(self._quick, obj, action_text, action_index)

        if not hasattr(obj, "actions"):
            raise ValueError(f"Widget {type(obj).__name__} has no actions()")

        actions = _require_actions(obj)

        # Zero, False and empty values differ from None here.
        if (action_text is None) == (action_index is None):  # colint: ignore[API-006]
            raise ValueError("Provide exactly one of action_text or action_index")

        target = _pick_action(action_index, action_text, actions)

        action = _require_triggerable(target)

        action.trigger()
        _QApplication.processEvents()

        return {"ok": True, "action_text": action.text()}

    def _require_widget_ref(self, ref: str) -> object:
        """Resolve a widget ref, rejecting an unknown one."""
        obj = self._registry.resolve(ref)

        if obj is None:
            raise ValueError(f"Widget ref not found: {ref}")

        return obj

    def _resolve_widget(self, ref: str) -> _QWidget:
        obj = self._require_widget_ref(ref)

        if not isinstance(obj, _QWidget):
            raise ValueError(f"Ref {ref} ({type(obj).__name__}) is not a QWidget")

        return obj


def _ref_condition(registry: RefRegistry, ref: str, condition: str) -> bool:
    """``visible`` / ``enabled`` / ``exists`` for a widget or QQuickItem ref (False once gone)."""
    obj = registry.resolve(ref)

    if obj is None:
        if condition == "exists":
            return False

        raise ValueError(f"Ref not found: {ref}")

    if (_quick.is_item(obj) or _quick.is_quick_window(obj)) and not _quick.is_alive(obj):
        return False

    if condition == "exists":
        return True

    if condition == "enabled":
        if _quick.is_item(obj) or isinstance(obj, QtWidgets.QWidget):
            return bool(obj.isEnabled())

        raise ValueError(f"{type(obj).__name__} has no enabled state")

    if _quick.is_item(obj):
        return bool(_quick.effective_visible(obj))

    if isinstance(obj, (QtWidgets.QWidget, QtGui.QWindow)):
        return bool(obj.isVisible())

    raise ValueError(f"{type(obj).__name__} has no visibility")


def parse_modifiers(modifiers: list[str] | None) -> QtCore.Qt.KeyboardModifier:
    """Combine modifier names into Qt's modifier flags."""
    result = _Qt.KeyboardModifier.NoModifier

    for m in modifiers or []:
        mod = MODIFIER_MAP.get(m.lower())

        if mod:
            result = result | mod

    return result


def _parse_key(key_str: str) -> tuple[int, QtCore.Qt.KeyboardModifier, str]:
    """Parse key string like 'Ctrl+S' into (qt_key, modifiers, text)."""
    parts = key_str.split("+")
    modifiers = _Qt.KeyboardModifier.NoModifier
    key_part = parts[-1]

    for mod_str in parts[:-1]:
        mod = MODIFIER_MAP.get(mod_str.lower())

        if mod:
            modifiers = modifiers | mod

    key_lower = key_part.lower()

    if key_lower in KEY_MAP:
        return KEY_MAP[key_lower], modifiers, ""

    # Single character
    if len(key_part) == 1:
        char = key_part
        qt_key = ord(char.upper())

        return qt_key, modifiers, char

    return 0, modifiers, key_part


def _find_widget_by_name(name: str) -> _QWidget | None:
    """Find a visible widget by objectName across all top-level widgets."""
    app = running_app()

    if app is None:
        return None

    for tlw in top_level_widgets(app):
        if tlw.objectName() == name and tlw.isVisible():
            return tlw

        # The stubs say findChild() never returns None; it does when nothing matches.
        found = optional(tlw.findChild(_QWidget, name))

        if found is not None and found.isVisible():
            return found

    return None


def _shown_window_count(app: QtCore.QCoreApplication) -> int:
    """Shown top-level windows (widgets and Qt Quick); hidden or merely created ones do not count.

    ``topLevelWidgets()`` also lists every hidden window, so a window that was only hidden went
    unnoticed while the many transient top-level widgets of a big host (Maya) moved the count.
    """
    widgets = [w for w in top_level_widgets(app) if w.isWindow() and w.isVisible()]

    return len(widgets) + _quick_widgets.window_count()


def _select_and_make_delete(widget: QtWidgets.QWidget) -> QtGui.QKeyEvent:
    """Select all text and build the Delete key press."""
    ctrl = _Qt.KeyboardModifier.ControlModifier
    no_mod = _Qt.KeyboardModifier.NoModifier
    select_all = _QKeyEvent(_QEvent.Type.KeyPress, _Qt.Key.Key_A, ctrl, "")
    _QApplication.sendEvent(widget, select_all)

    return _QKeyEvent(_QEvent.Type.KeyPress, _Qt.Key.Key_Delete, no_mod, "")


def _paste_text(text: str, widget: QtWidgets.QWidget) -> None:
    """Type text by pasting it, then restore the clipboard."""
    clipboard = _QApplication.clipboard()
    previous = clipboard.text()

    try:
        clipboard.setText(text)
        ctrl = _Qt.KeyboardModifier.ControlModifier
        paste = _QKeyEvent(_QEvent.Type.KeyPress, _Qt.Key.Key_V, ctrl, "")
        paste_rel = _QKeyEvent(_QEvent.Type.KeyRelease, _Qt.Key.Key_V, ctrl, "")
        _QApplication.sendEvent(widget, paste)
        _QApplication.sendEvent(widget, paste_rel)
        _QApplication.processEvents()
    finally:
        clipboard.setText(previous)  # always restore previous clipboard content


def _type_characters(text: str, widget: QtWidgets.QWidget) -> None:
    """Type text one key event at a time."""
    for char in text:
        key_press = _QKeyEvent(_QEvent.Type.KeyPress, 0, _Qt.KeyboardModifier.NoModifier, char)
        key_release = _QKeyEvent(_QEvent.Type.KeyRelease, 0, _Qt.KeyboardModifier.NoModifier, char)
        _QApplication.sendEvent(widget, key_press)
        _QApplication.sendEvent(widget, key_release)


def _press_and_make_release(key: str, widget: QtWidgets.QWidget) -> QtGui.QKeyEvent:
    """Send the key press and build the matching release."""
    qt_key, qt_mods, text = _parse_key(key)
    press = _QKeyEvent(_QEvent.Type.KeyPress, qt_key, qt_mods, text)
    release = _QKeyEvent(_QEvent.Type.KeyRelease, qt_key, qt_mods, text)
    _QApplication.sendEvent(widget, press)

    return release


def _cut_qml_reply(obj: QtObjectLike, qml_text: str) -> GetTextReply:
    """Fill the reply for a QML object's text, noting any cut."""
    shown, cut = limit_text(qml_text)
    qml_reply: GetTextReply = {
        "text": shown,
        "length": len(qml_text),
        "line_count": qml_text.count(chr(10)) + 1,
        "read_only": bool(obj.property("readOnly")),
        "qml": True,
    }

    if cut:
        qml_reply["truncated"] = True

    return qml_reply


def _qml_text_reply(obj: QtObjectLike) -> GetTextReply:
    """Read a QML object's text into a reply."""
    qml_text = _quick_widgets.read_text(obj)

    return _cut_qml_reply(obj, qml_text)


def _line_count(document: object, obj: object, full_text: str) -> int:
    """Count lines with the widget's document when it has one."""
    if document is None and hasattr(obj, "document"):
        document = obj.document()

    if document is not None and hasattr(document, "lineCount"):
        lines: int = document.lineCount()

        return lines
    elif document is not None and hasattr(document, "blockCount"):
        blocks: int = document.blockCount()

        return blocks

    return full_text.count("\n") + 1


def _cut_text_reply(full_text: str) -> GetTextReply:
    """Start a text reply with the text cut to the reply limit."""
    text_value, cut = limit_text(full_text)
    result: GetTextReply = {"text": text_value, "length": len(full_text), "line_count": 1}

    if cut:
        result["truncated"] = True

    return result


def _describe_text(document: object, obj: object, full_text: str) -> GetTextReply:
    """Build the reply describing a widget's extracted text."""
    result = _cut_text_reply(full_text)
    result["line_count"] = _line_count(document, obj, full_text)

    return result


def _extract_text(obj: object) -> tuple[object, object]:
    """Return the widget's text, and its document if that was needed to get it."""
    text = None
    document = None

    if hasattr(obj, "toPlainText"):
        text = obj.toPlainText()
    elif hasattr(obj, "text") and callable(obj.text):
        text = obj.text()
    elif hasattr(obj, "currentText") and callable(obj.currentText):
        text = obj.currentText()
    elif hasattr(obj, "document"):
        document = obj.document()

        if document is not None and hasattr(document, "toPlainText"):
            text = document.toPlainText()

    if text is None:
        raise ValueError(f"Widget {type(obj).__name__} does not support text extraction")

    return text, document


def _widget_text_reply(obj: object) -> GetTextReply:
    """Read a widget's text into a reply."""
    text, document = _extract_text(obj)

    full_text = redact_text(obj, str(text))

    return _describe_text(document, obj, full_text)


def _require_actions(obj: object) -> list[QtGui.QAction]:
    """Return the widget's actions, rejecting a widget without any."""
    actions: list[QtGui.QAction] = obj.actions()  # type: ignore[attr-defined]  # caller checked

    if not actions:
        raise ValueError("Widget has no actions")

    return actions


def _pick_action(
    action_index: int | None, action_text: str | None, actions: list[QtGui.QAction]
) -> QtGui.QAction | None:
    """Choose an action by index or text."""
    target: QtGui.QAction | None = None

    # Zero is a valid value here, not the same as None.
    if action_index is not None:  # colint: ignore[API-006]
        if action_index < 0 or action_index >= len(actions):
            raise ValueError(f"action_index {action_index} out of range (0..{len(actions) - 1})")

        target = actions[action_index]
    elif action_text is not None:  # colint: ignore[API-006]
        clean = action_text.replace("&", "").strip()

        for action in actions:
            if action.text().replace("&", "").strip() == clean:
                target = action

                break

        if not target:
            available = [a.text() for a in actions if not a.isSeparator()]

            raise ValueError(f"No action matching '{action_text}'. Available: {available}")

    return target


def _require_triggerable(target: QtGui.QAction | None) -> QtGui.QAction:
    """Reject a missing, separator or disabled action."""
    if not target:
        raise ValueError("Provide exactly one of action_text or action_index")

    if target.isSeparator():
        raise ValueError("Cannot trigger a separator")

    if not target.isEnabled():
        raise ValueError(f"Action '{target.text()}' is disabled")

    return target
