"""Interaction primitives: click, type, key press, property set, slot invoke, wait."""

from __future__ import annotations

import time

from qtpy_mcp.probe import _quick, _quick_widgets
from qtpy_mcp.probe._json import JsonValue
from qtpy_mcp.probe._qt import (
    QtCore,
    QtGui,
    QtWidgets,
    focus_widget,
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

QEvent = scoped(QtCore.QEvent)
QObject = QtCore.QObject
QPointF = QtCore.QPointF
Qt = scoped(QtCore.Qt)
QThread = QtCore.QThread
QKeyEvent = QtGui.QKeyEvent
QMouseEvent = QtGui.QMouseEvent
QApplication = QtWidgets.QApplication
QWidget = QtWidgets.QWidget

DEFAULT_WAIT_TIMEOUT_MS = 5000
WAIT_POLL_INTERVAL_MS = 50

_BUTTON_MAP = {
    "left": Qt.MouseButton.LeftButton,
    "right": Qt.MouseButton.RightButton,
    "middle": Qt.MouseButton.MiddleButton,
}

_MODIFIER_MAP = {
    "shift": Qt.KeyboardModifier.ShiftModifier,
    "ctrl": Qt.KeyboardModifier.ControlModifier,
    "alt": Qt.KeyboardModifier.AltModifier,
    "meta": Qt.KeyboardModifier.MetaModifier,
}

_KEY_MAP: dict[str, int] = {
    "return": Qt.Key.Key_Return,
    "enter": Qt.Key.Key_Return,
    "escape": Qt.Key.Key_Escape,
    "esc": Qt.Key.Key_Escape,
    "tab": Qt.Key.Key_Tab,
    "backspace": Qt.Key.Key_Backspace,
    "delete": Qt.Key.Key_Delete,
    "space": Qt.Key.Key_Space,
    "up": Qt.Key.Key_Up,
    "down": Qt.Key.Key_Down,
    "left": Qt.Key.Key_Left,
    "right": Qt.Key.Key_Right,
    "home": Qt.Key.Key_Home,
    "end": Qt.Key.Key_End,
    "pageup": Qt.Key.Key_PageUp,
    "pagedown": Qt.Key.Key_PageDown,
    "f1": Qt.Key.Key_F1,
    "f2": Qt.Key.Key_F2,
    "f3": Qt.Key.Key_F3,
    "f4": Qt.Key.Key_F4,
    "f5": Qt.Key.Key_F5,
    "f6": Qt.Key.Key_F6,
    "f7": Qt.Key.Key_F7,
    "f8": Qt.Key.Key_F8,
    "f9": Qt.Key.Key_F9,
    "f10": Qt.Key.Key_F10,
    "f11": Qt.Key.Key_F11,
    "f12": Qt.Key.Key_F12,
}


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


def _parse_modifiers(modifiers: list[str] | None) -> QtCore.Qt.KeyboardModifier:
    result = Qt.KeyboardModifier.NoModifier
    for m in modifiers or []:
        mod = _MODIFIER_MAP.get(m.lower())
        if mod:
            result = result | mod
    return result


def _parse_key(key_str: str) -> tuple[int, QtCore.Qt.KeyboardModifier, str]:
    """Parse key string like 'Ctrl+S' into (qt_key, modifiers, text)."""
    parts = key_str.split("+")
    modifiers = Qt.KeyboardModifier.NoModifier
    key_part = parts[-1]
    for mod_str in parts[:-1]:
        mod = _MODIFIER_MAP.get(mod_str.lower())
        if mod:
            modifiers = modifiers | mod

    key_lower = key_part.lower()
    if key_lower in _KEY_MAP:
        return _KEY_MAP[key_lower], modifiers, ""

    # Single character
    if len(key_part) == 1:
        char = key_part
        qt_key = ord(char.upper())
        return qt_key, modifiers, char

    return 0, modifiers, key_part


def _find_widget_by_name(name: str) -> QWidget | None:
    """Find a visible widget by objectName across all top-level widgets."""
    app = running_app()
    if app is None:
        return None
    for tlw in top_level_widgets(app):
        if tlw.objectName() == name and tlw.isVisible():
            return tlw
        # The stubs say findChild() never returns None; it does when nothing matches.
        found = optional(tlw.findChild(QWidget, name))
        if found is not None and found.isVisible():
            return found
    return None


class Interactor:
    """Synthesizes Qt events for widget interaction."""

    def __init__(self, registry: RefRegistry) -> None:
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

        qt_button = _BUTTON_MAP.get(button, Qt.MouseButton.LeftButton)
        qt_mods = _parse_modifiers(modifiers)

        if position:
            pos = QPointF(float(position[0]), float(position[1]))
        else:
            pos = QPointF(default_point(widget))

        global_pos = QPointF(widget.mapToGlobal(pos.toPoint()))

        press = QMouseEvent(
            QEvent.Type.MouseButtonPress, pos, global_pos, qt_button, qt_button, qt_mods
        )
        release = QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            pos,
            global_pos,
            qt_button,
            Qt.MouseButton.NoButton,
            qt_mods,
        )

        QApplication.sendEvent(widget, press)
        QApplication.sendEvent(widget, release)
        QApplication.processEvents()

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
        QApplication.processEvents()

        if clear_first:
            ctrl = Qt.KeyboardModifier.ControlModifier
            no_mod = Qt.KeyboardModifier.NoModifier
            select_all = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_A, ctrl, "")
            QApplication.sendEvent(widget, select_all)
            delete = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Delete, no_mod, "")
            QApplication.sendEvent(widget, delete)
            QApplication.processEvents()

        if use_clipboard:
            clipboard = QApplication.clipboard()
            previous = clipboard.text()
            try:
                clipboard.setText(text)
                ctrl = Qt.KeyboardModifier.ControlModifier
                paste = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_V, ctrl, "")
                paste_rel = QKeyEvent(QEvent.Type.KeyRelease, Qt.Key.Key_V, ctrl, "")
                QApplication.sendEvent(widget, paste)
                QApplication.sendEvent(widget, paste_rel)
                QApplication.processEvents()
            finally:
                clipboard.setText(previous)  # always restore previous clipboard content
        else:
            for char in text:
                key_press = QKeyEvent(QEvent.Type.KeyPress, 0, Qt.KeyboardModifier.NoModifier, char)
                key_release = QKeyEvent(
                    QEvent.Type.KeyRelease, 0, Qt.KeyboardModifier.NoModifier, char
                )
                QApplication.sendEvent(widget, key_press)
                QApplication.sendEvent(widget, key_release)

        QApplication.processEvents()
        return {"ok": True}

    def key_press(self, key: str, ref: str | None = None) -> InputReply:
        """Send a key event to a widget or the focused widget."""
        if ref and self._quick.wants(ref):
            return self._quick.keys(ref, key, "press", None, "keys", False, 0)
        if ref:
            widget = self._resolve_widget(ref)
        else:
            focused = focus_widget(running_app())
            if focused is None:
                if _quick.quick_module() is not None:
                    return self._quick.keys(None, key, "press", None, "keys", False, 0)
                raise ValueError("No focused widget and no ref provided")
            widget = focused

        qt_key, qt_mods, text = _parse_key(key)
        press = QKeyEvent(QEvent.Type.KeyPress, qt_key, qt_mods, text)
        release = QKeyEvent(QEvent.Type.KeyRelease, qt_key, qt_mods, text)
        QApplication.sendEvent(widget, press)
        QApplication.sendEvent(widget, release)
        QApplication.processEvents()

        return {"ok": True}

    def set_property(self, ref: str, property_name: str, value: object) -> SetPropertyReply:
        """Set a Qt property on a QObject."""
        obj = self._registry.resolve(ref)
        if obj is None:
            raise ValueError(f"Ref not found: {ref}")
        if not isinstance(obj, QObject):
            raise ValueError(f"Ref {ref} is not a QObject")

        require_object_thread(obj, f"set property {property_name!r}")
        old_value = _quick.read_value(obj, property_name)
        ok = obj.setProperty(property_name, value)
        QApplication.processEvents()
        shown = repr(old_value)
        if is_secret(obj) and property_name in TEXT_PROPS and old_value:
            shown = REDACTED
        return {"ok": ok, "old_value": shown}

    def invoke_slot(
        self, ref: str, method_name: str, args: list[JsonValue] | None = None
    ) -> InvokeResult:
        """Call a slot, signal or ``Q_INVOKABLE`` with JSON ``args`` converted to its types."""
        obj = self._registry.resolve(ref)
        if obj is None:
            raise ValueError(f"Ref not found: {ref}")
        if not isinstance(obj, QObject):
            raise ValueError(f"Ref {ref} is not a QObject")
        result = invoke_method(obj, method_name, args)
        QApplication.processEvents()
        return result

    def wait_for(
        self,
        condition: str,
        timeout_ms: int = DEFAULT_WAIT_TIMEOUT_MS,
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
                QThread.msleep(WAIT_POLL_INTERVAL_MS)
                app.processEvents()

        elif condition == "window_count_changed":
            initial = len(top_level_widgets(app)) + _quick_widgets.window_count()
            while time.monotonic() < deadline:
                app.processEvents()
                if len(top_level_widgets(app)) + _quick_widgets.window_count() != initial:
                    elapsed = int((time.monotonic() - start) * 1000)
                    return {"ok": True, "elapsed_ms": elapsed}
                QThread.msleep(WAIT_POLL_INTERVAL_MS)
                app.processEvents()

        elif condition in ("visible", "enabled", "exists"):
            if not ref:
                raise ValueError(f"ref required for {condition} condition")
            while time.monotonic() < deadline:
                app.processEvents()
                if _ref_condition(self._registry, ref, condition):
                    elapsed = int((time.monotonic() - start) * 1000)
                    return {"ok": True, "elapsed_ms": elapsed}
                QThread.msleep(WAIT_POLL_INTERVAL_MS)

        elif condition == "property_equals":
            if not ref or not property_name:
                raise ValueError("ref and property_name required for property_equals condition")
            obj = self._registry.resolve(ref)
            if obj is None:
                raise ValueError(f"Ref not found: {ref}")
            if not isinstance(obj, QObject):
                raise ValueError(f"Ref {ref} is not a QObject")
            while time.monotonic() < deadline:
                app.processEvents()
                try:
                    current = _quick.read_value(obj, property_name)
                    if current == value:
                        elapsed = int((time.monotonic() - start) * 1000)
                        return {"ok": True, "elapsed_ms": elapsed}
                except (RuntimeError, TypeError):
                    if not self._registry.resolve(ref):
                        raise ValueError(f"Ref not found: {ref}") from None
                QThread.msleep(WAIT_POLL_INTERVAL_MS)
                app.processEvents()

        else:
            raise ValueError(f"Unknown condition: {condition}")

        raise TimeoutError(f"Timed out after {timeout_ms}ms waiting for condition: {condition}")

    def get_text(self, ref: str) -> GetTextReply:
        """Extract text content from a text-bearing widget."""
        obj = self._registry.resolve(ref)
        if obj is None:
            raise ValueError(f"Ref not found: {ref}")
        if (_quick.is_item(obj) or _quick.is_quick_window(obj)) and isinstance(obj, QtCore.QObject):
            qml_text = _quick_widgets.read_text(obj)
            return {
                "text": qml_text,
                "length": len(qml_text),
                "line_count": qml_text.count(chr(10)) + 1,
                "read_only": bool(obj.property("readOnly")),
                "qml": True,
            }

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

        text_value = redact_text(obj, str(text))
        result: GetTextReply = {"text": text_value, "length": len(text_value), "line_count": 1}

        if document is None and hasattr(obj, "document"):
            document = obj.document()

        if document is not None and hasattr(document, "lineCount"):
            result["line_count"] = document.lineCount()
        elif document is not None and hasattr(document, "blockCount"):
            result["line_count"] = document.blockCount()
        else:
            result["line_count"] = text_value.count("\n") + 1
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
        obj = self._registry.resolve(ref)
        if obj is None:
            raise ValueError(f"Ref not found: {ref}")
        if isinstance(obj, QtCore.QObject) and _quick_widgets.is_quick_actionable(obj):
            return _quick_widgets.trigger_action(self._quick, obj, action_text, action_index)
        if not hasattr(obj, "actions"):
            raise ValueError(f"Widget {type(obj).__name__} has no actions()")

        actions = obj.actions()
        if not actions:
            raise ValueError("Widget has no actions")

        if (action_text is None) == (action_index is None):
            raise ValueError("Provide exactly one of action_text or action_index")

        target: QtGui.QAction | None = None
        if action_index is not None:
            if action_index < 0 or action_index >= len(actions):
                raise ValueError(
                    f"action_index {action_index} out of range (0..{len(actions) - 1})"
                )
            target = actions[action_index]
        elif action_text is not None:
            clean = action_text.replace("&", "").strip()
            for action in actions:
                if action.text().replace("&", "").strip() == clean:
                    target = action
                    break
            if target is None:
                available = [a.text() for a in actions if not a.isSeparator()]
                raise ValueError(f"No action matching '{action_text}'. Available: {available}")
        if target is None:
            raise ValueError("Provide exactly one of action_text or action_index")
        if target.isSeparator():
            raise ValueError("Cannot trigger a separator")
        if not target.isEnabled():
            raise ValueError(f"Action '{target.text()}' is disabled")

        target.trigger()
        QApplication.processEvents()
        return {"ok": True, "action_text": target.text()}

    def _resolve_widget(self, ref: str) -> QWidget:
        obj = self._registry.resolve(ref)
        if obj is None:
            raise ValueError(f"Widget ref not found: {ref}")
        if not isinstance(obj, QWidget):
            raise ValueError(f"Ref {ref} ({type(obj).__name__}) is not a QWidget")
        return obj
