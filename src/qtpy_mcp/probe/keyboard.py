"""Keyboard input: key down/up, chords, sequences, Unicode text, paste, focus walking.

``keys`` is the single entry point; ``focus`` reads and moves keyboard focus. With
``input_mode="os"`` the same operations go through real OS key events.
"""

from __future__ import annotations

import logging
import time

from qtpy_mcp.probe import _quick, os_input
from qtpy_mcp.probe._activation import qt_active_window
from qtpy_mcp.probe._qt import (
    QT_MODULE,
    QtCore,
    QtGui,
    QtWidgets,
    active_window,
    focus_widget,
    optional,
    running_app,
    scoped,
)
from qtpy_mcp.probe._quick_input import QuickInput, describe_item
from qtpy_mcp.probe._quick_protocols import QuickItemLike, WindowLike
from qtpy_mcp.probe._targets import check_mode, describe, pump, resolve_widget
from qtpy_mcp.probe.interactor import _KEY_MAP, _MODIFIER_MAP
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.reply_types import (
    InputReply,
    TargetInfo,
)

logger = logging.getLogger(__name__)

QuickOwner = QtWidgets.QWidget | WindowLike
_FOREGROUND_WAIT_S = 1.0

QEvent = scoped(QtCore.QEvent)
Qt = scoped(QtCore.Qt)
QApplication = QtWidgets.QApplication
QKeyEvent = QtGui.QKeyEvent

KEY_ACTIONS = ("press", "down", "up")
TEXT_METHODS = ("keys", "paste", "ime")
FOCUS_ACTIONS = ("get", "set", "next", "prev")

_MODIFIER_KEYS = {
    "shift": Qt.Key.Key_Shift,
    "ctrl": Qt.Key.Key_Control,
    "alt": Qt.Key.Key_Alt,
    "meta": Qt.Key.Key_Meta,
}
_MODIFIER_ALIASES = {
    "control": "ctrl",
    "cmd": "meta",
    "command": "meta",
    "win": "meta",
    "super": "meta",
    "option": "alt",
}
_EXTRA_KEYS: dict[str, int] = {
    "insert": Qt.Key.Key_Insert,
    "backtab": Qt.Key.Key_Backtab,
    "menu": Qt.Key.Key_Menu,
    "plus": Qt.Key.Key_Plus,
    "minus": Qt.Key.Key_Minus,
    "ctrl": Qt.Key.Key_Control,
    "shift": Qt.Key.Key_Shift,
    "alt": Qt.Key.Key_Alt,
    "meta": Qt.Key.Key_Meta,
}


def parse_chord(chord: str) -> tuple[list[str], str]:
    """``"Ctrl+Shift+P"`` -> (["ctrl", "shift"], "P"); ``"Ctrl++"`` -> (["ctrl"], "+")."""
    text = chord.strip()
    if not text:
        raise ValueError("Empty key")
    if text.endswith("+") and len(text) > 1:
        head, key = text[:-1].rstrip("+"), "+"
        names = [p for p in head.split("+") if p]
    else:
        parts = text.split("+") if len(text) > 1 else [text]
        names, key = parts[:-1], parts[-1]
    mods: list[str] = []
    for name in names:
        lower = _MODIFIER_ALIASES.get(name.strip().lower(), name.strip().lower())
        if lower not in _MODIFIER_MAP:
            raise ValueError(f"Unknown modifier {name!r} in {chord!r}; use shift, ctrl, alt, meta")
        if lower not in mods:
            mods.append(lower)
    return mods, key


def _qt_key(key: str) -> tuple[int, str]:
    """(Qt key code, event text) for a key name or a single character."""
    lower = key.lower()
    if lower in _KEY_MAP:
        return _KEY_MAP[lower], ""
    if lower in _EXTRA_KEYS:
        return _EXTRA_KEYS[lower], ""
    if len(key) == 1:
        code = ord(key.upper()) if key.isascii() else 0
        return code, key
    raise ValueError(f"Unknown key {key!r}")


def _flags(mods: list[str]) -> QtCore.Qt.KeyboardModifier:
    result = Qt.KeyboardModifier.NoModifier
    for name in mods:
        result = result | _MODIFIER_MAP[name]
    return result


def _send_key(
    widget: QtCore.QObject,
    kind: QtCore.QEvent.Type,
    key: int,
    mods: QtCore.Qt.KeyboardModifier,
    text: str,
) -> None:
    QApplication.sendEvent(widget, QKeyEvent(kind, key, mods, text))


class KeyboardInput:
    """``keys`` and ``focus`` RPC methods."""

    def __init__(self, registry: RefRegistry) -> None:
        self._registry = registry
        self._quick = QuickInput(registry)

    def _is_quick_focus(self, ref: str | None) -> bool:
        """Keys go to Qt Quick: the ref is a QQuickItem/QQuickWindow, or (no ref) the focus
        window is a Qt Quick window and no widget has focus."""
        if ref:
            return self._quick.wants(ref)
        return focus_widget(running_app()) is None and _quick.is_quick_window(
            QtGui.QGuiApplication.focusWindow()
        )

    # ------------------------------------------------------------------ keys
    def keys(
        self,
        keys: str | list[str] | None = None,
        ref: str | None = None,
        action: str = "press",
        text: str | None = None,
        method: str = "keys",
        clear_first: bool = False,
        delay_ms: int = 0,
        input_mode: str = "qt",
    ) -> InputReply:
        """Press/hold/release keys or chords, run a sequence, or type/paste text.

        ``keys`` is one chord ("Ctrl+Shift+P", "Return", "a") or a list sent in order (a key
        sequence). ``action`` "press" = down then up; "down"/"up" hold and release (modifiers
        are held while the key is down). ``text`` types (method "keys"), pastes through the
        clipboard ("paste") or commits through the input method ("ime"); any Unicode works.
        """
        check_mode(input_mode)
        if action not in KEY_ACTIONS:
            raise ValueError(f"action must be one of {KEY_ACTIONS}, got {action!r}")
        if method not in TEXT_METHODS:
            raise ValueError(f"method must be one of {TEXT_METHODS}, got {method!r}")
        if keys is None and text is None and not clear_first:
            raise ValueError("Give keys= and/or text=")

        widget: QtWidgets.QWidget | None = None
        if self._is_quick_focus(ref):
            if input_mode == "qt":
                return self._quick.keys(ref, keys, action, text, method, clear_first, delay_ms)
            if ref:  # real keys still need the item focused first
                item = self._quick.resolve(ref)
                self._quick.focus_item(item)
                self._require_os_foreground(self._quick_owner(item), ref)
        else:
            widget = self._target(ref)
            if widget is None:
                raise ValueError("No focused widget and no ref provided")
            if ref:
                widget.setFocus()
                pump(0)
            if input_mode == "os":
                self._require_os_foreground(optional(widget.window()), ref)
        result: InputReply = {"ok": True, "input_mode": input_mode}
        sent: list[str] = []

        if clear_first:
            self._chord(widget, "Ctrl+A", "press", input_mode)
            self._chord(widget, "Delete", "press", input_mode)
        if text is not None:
            self._text(widget, text, method, input_mode)
            result["typed"] = len(text)
        if keys is not None:
            chords = [keys] if isinstance(keys, str) else list(keys)
            for chord in chords:
                self._chord(widget, chord, action, input_mode)
                sent.append(chord)
                if delay_ms:
                    pump(delay_ms)
            result["keys"] = sent
        pump(0)
        focus = focus_widget(running_app())
        result["focus"] = describe(self._registry, focus) if focus is not None else None
        return result

    @staticmethod
    def _quick_owner(obj: object) -> QuickOwner | None:
        """The native window that shows a Qt Quick object: its host widget's top level, else the
        ``QQuickWindow`` itself."""
        host = _quick.host_widget(obj)
        if isinstance(host, QtWidgets.QWidget):
            return optional(host.window())
        return _quick.quick_window_of(obj)

    @staticmethod
    def _is_foreground(owner: QuickOwner) -> bool:
        if isinstance(owner, QtWidgets.QWidget):
            return owner.isActiveWindow()
        return owner.isActive()

    def _require_os_foreground(self, owner: QuickOwner | None, ref: str | None) -> None:
        """Real OS keys go to whatever window the OS has focused, not to ``ref``.

        Activate the target's window and confirm it took the foreground; refuse otherwise,
        before any key is injected (the keys would land in another window).
        """
        if owner is None or self._is_foreground(owner):
            return
        if isinstance(owner, QtWidgets.QWidget):
            owner.raise_()
            owner.activateWindow()
        else:
            owner.requestActivate()
        deadline = time.monotonic() + _FOREGROUND_WAIT_S
        while time.monotonic() < deadline:
            pump(10)
            if self._is_foreground(owner):
                return
        title = owner.windowTitle() if isinstance(owner, QtWidgets.QWidget) else owner.title()
        raise ValueError(
            f"Target window {title!r} (ref={ref}) is not the OS foreground window and could not "
            "be activated (the OS may deny focus changes); real OS keys would go to another "
            "window, so nothing was sent. Bring the window to the front, or use input_mode='qt'."
        )

    def _target(self, ref: str | None) -> QtWidgets.QWidget | None:
        if ref:
            return resolve_widget(self._registry, ref)
        return focus_widget(running_app())

    def _chord(
        self, widget: QtWidgets.QWidget | None, chord: str, action: str, input_mode: str
    ) -> None:
        mods, key = parse_chord(chord)
        code, text = _qt_key(key)
        if input_mode == "os":
            self._os_chord(mods, key, action)
            return
        if widget is None:
            raise ValueError("No focused widget to send keys to")
        flags = _flags(mods)
        with qt_active_window(optional(widget.window())):
            self._deliver_chord(widget, mods, key, code, text, flags, action)

    @staticmethod
    def _deliver_chord(
        widget: QtWidgets.QWidget,
        mods: list[str],
        key: str,
        code: int,
        text: str,
        flags: QtCore.Qt.KeyboardModifier,
        action: str,
    ) -> None:
        press, release = QEvent.Type.KeyPress, QEvent.Type.KeyRelease
        if action == "press" and KeyboardInput._qtest_click(widget, key, code, flags):
            return
        held = Qt.KeyboardModifier.NoModifier
        if action in ("press", "down"):
            for name in mods:  # each modifier goes down with the ones before it
                _send_key(widget, press, _MODIFIER_KEYS[name], held | _MODIFIER_MAP[name], "")
                held = held | _MODIFIER_MAP[name]
            _send_key(widget, press, code, flags, text)
        if action in ("press", "up"):
            _send_key(widget, release, code, flags, text)
            for i in reversed(range(len(mods))):
                remaining = _flags(mods[:i])
                _send_key(widget, release, _MODIFIER_KEYS[mods[i]], remaining, "")

    @staticmethod
    def _qtest_click(
        widget: QtWidgets.QWidget, key: str, code: int, flags: QtCore.Qt.KeyboardModifier
    ) -> bool:
        """QTest also runs the shortcut map, so global shortcuts and mnemonics fire."""
        if not hasattr(QT_MODULE, "QtTest"):
            logger.debug("QtTest is unavailable in this binding; skipping QTest key click")
            return False
        try:
            QT_MODULE.QtTest.QTest.keyClick(widget, Qt.Key(code), flags)
        except (TypeError, ValueError, AttributeError):
            return False
        return True

    def _os_chord(self, mods: list[str], key: str, action: str) -> None:
        backend = os_input.get_backend()
        if action in ("press", "down"):
            for name in mods:
                backend.key(name, True)
            backend.key(key, True)
            os_input.pause(0.01)
        if action in ("press", "up"):
            backend.key(key, False)
            for name in reversed(mods):
                backend.key(name, False)
            os_input.pause(0.01)

    # ------------------------------------------------------------------ text
    def _text(
        self, widget: QtWidgets.QWidget | None, text: str, method: str, input_mode: str
    ) -> None:
        if input_mode == "os":
            os_input.get_backend().text(text)
            os_input.pause(0.02)
            return
        if method == "paste":
            clipboard = QApplication.clipboard()
            previous = clipboard.text()
            try:
                clipboard.setText(text)
                self._chord(widget, "Ctrl+V", "press", "qt")
                pump(0)
            finally:
                clipboard.setText(previous)
        elif widget is None:
            raise ValueError("No focused widget to type into")
        elif method == "ime":
            event = QtGui.QInputMethodEvent()
            event.setCommitString(text)
            QApplication.sendEvent(widget, event)
        else:
            no_mod = Qt.KeyboardModifier.NoModifier
            for char in text:
                code, key_text = _special_char(char)
                _send_key(widget, QEvent.Type.KeyPress, code, no_mod, key_text)
                _send_key(widget, QEvent.Type.KeyRelease, code, no_mod, key_text)

    # ----------------------------------------------------------------- focus
    def focus(
        self, action: str = "get", ref: str | None = None, steps: int = 1, input_mode: str = "qt"
    ) -> InputReply:
        """Read or move keyboard focus: get, set (ref), next/prev (Tab / Shift+Tab walks)."""
        check_mode(input_mode)
        if action not in FOCUS_ACTIONS:
            raise ValueError(f"action must be one of {FOCUS_ACTIONS}, got {action!r}")
        path: list[TargetInfo] = []
        if self._is_quick_focus(ref) and input_mode == "qt":
            return self._quick.focus(action, ref, steps)
        if action == "set":
            if not ref:
                raise ValueError("action='set' needs ref")
            widget = resolve_widget(self._registry, ref)
            # Active only while we look: the reply names the focus the user would see, then the
            # previously active window is restored (the OS foreground is never touched).
            with qt_active_window(optional(widget.window())):
                widget.setFocus()
                pump(0)
                return self._focus_reply(path)
        elif action in ("next", "prev"):
            for _ in range(max(1, int(steps))):
                current = focus_widget(running_app())
                if current is None:
                    start = (
                        resolve_widget(self._registry, ref) if ref else active_window(running_app())
                    )
                    if start is None:
                        raise ValueError("No focus and no active window; pass ref or activate one")
                    start.setFocus()
                    pump(0)
                    current = focus_widget(running_app())
                    if current is None:
                        raise ValueError("Could not give focus to the starting widget")
                    path.append(describe(self._registry, current))
                    continue
                if input_mode == "os":
                    self._os_chord(*_tab_args(action))
                else:
                    self._focus_step(current, action == "next")
                pump(0)
                after = focus_widget(running_app())
                if after is not None:
                    path.append(describe(self._registry, after))
        return self._focus_reply(path)

    def _focus_reply(self, path: list[TargetInfo]) -> InputReply:
        current = focus_widget(running_app())
        active = active_window(running_app())
        inside = self._quick_focus_inside(current)
        focus: TargetInfo | None = None
        if inside is not None:
            focus = describe_item(self._registry, inside)
        elif current is not None:
            focus = describe(self._registry, current)
        return {
            "ok": True,
            "focus": focus,
            "path": path,
            "active_window": active.windowTitle() if active is not None else None,
        }

    @staticmethod
    def _quick_focus_inside(widget: QtWidgets.QWidget | None) -> QuickItemLike | None:
        """The QML item with active focus inside a focused ``QQuickWidget`` (else ``None``)."""
        if widget is None or not _quick.is_quick_widget(widget):
            return None
        item = widget.quickWindow().activeFocusItem()
        # The scene's root item holds focus when nothing inside it does: that is the widget.
        return item if item is not None and item is not widget.rootObject() else None

    @staticmethod
    def _focus_step(current: QtWidgets.QWidget, forward: bool) -> None:
        """Tab / Shift+Tab as the focused widget would see it (Qt walks the focus chain)."""
        no_mod = Qt.KeyboardModifier.NoModifier
        if forward:
            event = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Tab, no_mod, "")
        else:
            event = QKeyEvent(
                QEvent.Type.KeyPress, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier, ""
            )
        QApplication.sendEvent(current, event)


def _tab_args(action: str) -> tuple[list[str], str, str]:
    return (["shift"] if action == "prev" else []), "tab", "press"


def _special_char(char: str) -> tuple[int, str]:
    if char == "\n":
        return Qt.Key.Key_Return, "\r"
    if char == "\t":
        return Qt.Key.Key_Tab, "\t"
    return 0, char
