"""Qt Quick (QML) input: deliver mouse, wheel, key and drag events to ``QQuickItem`` targets.

Private to the input tools. ``mouse``/``scroll``/``keys``/``focus``/``drag`` and the click and
typing helpers of the interactor dispatch here when a ref is a ``QQuickItem`` or a
``QQuickWindow`` (or an item hosted by a ``QQuickWidget``). Events are delivered to the
owning ``QQuickWindow`` at the item's scene position (``mapToScene``) with ``QTest`` so Qt
Quick's own pointer grabbing, hover and focus handling runs, exactly as for a real pointer.

NOTE: ``resolve`` / ``quick`` / ``type_chain`` are small private stand-ins for the shared QML
ref/find helpers (``probe/_quick.py``, written on another branch); unify with those later.

QtQuick is imported lazily so a host without it keeps working.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._qt import QtCore, QtGui, QtWidgets, native, scoped
from qtpy_mcp.probe.redaction import redact_text
from qtpy_mcp.probe.ref_registry import RefRegistry

log = logging.getLogger(__name__)

Qt = scoped(QtCore.Qt)
QPointF = QtCore.QPointF
QPoint = QtCore.QPoint
QEvent = scoped(QtCore.QEvent)

_MODULES: dict[str, Any] = {}
SETTLE_MS = 1000


def _module(package: str) -> Any | None:
    """The binding's ``package`` module or ``None`` when it is not installed (cached)."""
    if package not in _MODULES:
        try:
            _MODULES[package] = native(package)
        except ImportError:
            log.debug("%s is not available in this host", package)
            _MODULES[package] = None
    return _MODULES[package]


def qtest() -> Any | None:
    return _module("QtTest")


def pump(ms: int = 0) -> None:
    end = time.monotonic() + ms / 1000.0
    while True:
        QtWidgets.QApplication.processEvents()
        if time.monotonic() >= end:
            return
        QtCore.QThread.msleep(1)


def wait_until(predicate: Any, timeout_ms: int, what: str) -> None:
    """Pump events until ``predicate()`` is true; raise ``TimeoutError`` naming ``what``."""
    deadline = time.monotonic() + timeout_ms / 1000.0
    while not predicate():
        if time.monotonic() > deadline:
            raise TimeoutError(f"Timed out after {timeout_ms}ms waiting for {what}")
        QtWidgets.QApplication.processEvents()
        QtCore.QThread.msleep(5)


def _is_ancestor(maybe_ancestor: Any, item: Any) -> bool:
    current = item
    while current is not None:
        if current is maybe_ancestor:
            return True
        current = _quick.parent_item(current)
    return False


def _sorted_children(item: Any) -> list[Any]:
    children = _quick.child_items(item)
    order = {id(c): i for i, c in enumerate(children)}
    return sorted(children, key=lambda c: (c.z(), order[id(c)]))


def _has_pointer_handler(item: Any) -> bool:
    """True when an enabled ``TapHandler``/``PointerHandler`` is attached to ``item``."""
    for child in item.children():
        if not _quick.is_alive(child):
            continue  # a stale wrapper PySide handed back for a QObject child
        if "PointerHandler" in _quick.type_chain(child) and child.property("enabled") is not False:
            return True
    return False


def _takes_pointer_input(item: Any) -> bool:
    """A MouseArea-style item (accepts buttons) or an item with a pointer handler."""
    return item.acceptedMouseButtons() != Qt.MouseButton.NoButton or _has_pointer_handler(item)


def _receivers(item: Any, scene_pt: Any, out: list[Any]) -> None:
    """Items under ``scene_pt`` that accept mouse buttons, topmost first."""
    if not item.isVisible() or item.opacity() <= 0:
        return
    local = item.mapFromScene(scene_pt)
    if item.clip() and not item.contains(local):
        return
    for child in reversed(_sorted_children(item)):
        _receivers(child, scene_pt, out)
    if _takes_pointer_input(item) and item.contains(local):
        if "Overlay" in _quick.type_chain(item) and not _overlay_blocks(item):
            return  # the overlay only swallows clicks while a modal popup is open
        out.append(item)


def _overlay_blocks(overlay: Any) -> bool:
    for child in _quick.child_items(overlay):
        popup = _quick.popup_object(child)
        if popup is not None and child.isVisible() and popup.property("modal"):
            return True
    return False


def describe_item(registry: RefRegistry | None, item: Any) -> dict[str, Any]:
    info: dict[str, Any] = {
        "class": _quick.qml_type(item),
        "object_name": item.objectName(),
    }
    if registry is not None:
        info["ref"] = registry.register(item)
    text = item.property("text")
    if isinstance(text, str) and text:
        info["text"] = redact_text(item, text)[:80]
    return info


def actionability(registry: RefRegistry | None, item: Any, scene_pt: Any) -> dict[str, Any]:
    """Why a click on ``item`` at ``scene_pt`` would (not) reach it."""
    problems: list[str] = []
    window = item.window()
    if window is None:
        problems.append("not attached to a window")
        return {"actionable": False, "problems": problems}
    if not item.isVisible():
        problems.append("not visible")
    if not item.isEnabled():
        problems.append("disabled")
    if _quick.effective_opacity(item) <= 0.0:
        problems.append("fully transparent (opacity 0)")
    if item.width() <= 0 or item.height() <= 0:
        problems.append("zero size")
    if not (0 <= scene_pt.x() < window.width() and 0 <= scene_pt.y() < window.height()):
        problems.append("point is outside the window")
    touched: list[Any] = [window]  # temporaries PySide must not free yet, see RefRegistry.hold
    current = _quick.parent_item(item)
    while current is not None:
        touched.append(current)
        if current.clip() and not current.contains(current.mapFromScene(scene_pt)):
            problems.append(f"clipped by {_quick.qml_type(current)} {current.objectName()!r}")
            break
        current = _quick.parent_item(current)
    result: dict[str, Any] = {}
    if not problems:
        hits: list[Any] = []
        touched.append(hits)
        _receivers(window.contentItem(), scene_pt, hits)
        top = hits[0] if hits else None
        if top is not None and not (_is_ancestor(top, item) or _is_ancestor(item, top)):
            problems.append(f"covered by {_quick.qml_type(top)} {top.objectName()!r}")
            result["covered_by"] = describe_item(registry, top)
    if registry is not None:
        registry.hold(*touched)
    result["actionable"] = not problems
    result["problems"] = problems
    return result


# ------------------------------------------------------------------- targets


@dataclass
class QuickTarget:
    """Where an event goes: the window (or QQuickWidget host) and the scene point."""

    obj: Any  # the item (or window) the caller named
    item: Any | None
    window: Any
    host: Any | None
    point: Any  # QPointF in window/scene coordinates
    position_is_center: bool = False  # re-derive the point if the item moves while settling

    @property
    def receiver(self) -> Any:
        return self.host if self.host is not None else self.window

    @property
    def qpoint(self) -> Any:
        return QPoint(round(self.point.x()), round(self.point.y()))

    @property
    def local(self) -> Any:
        return self.item.mapFromScene(self.point) if self.item is not None else self.point


class QuickInput:
    """Mouse, wheel, keyboard, focus and drag on Qt Quick targets."""

    def __init__(self, registry: RefRegistry) -> None:
        self._registry = registry
        self._held: list[str] = []
        self._hover_item: Any = None

    # -------------------------------------------------------------- resolve
    def resolve(self, ref: str) -> Any:
        return _quick.resolve_quick(self._registry, ref)

    def wants(self, ref: str | None) -> bool:
        """True when ``ref`` names a Qt Quick object (the caller then uses this class)."""
        return ref is not None and _quick.is_quick(self._registry.resolve(ref))

    def target(
        self,
        obj: Any,
        position: Sequence[float] | None = None,
        row: int | None = None,
        text: str | None = None,
        tab: int | str | None = None,
        column: int = 0,
    ) -> QuickTarget:
        """The event target: ``tab`` (TabBar button), ``row``/``text`` (view delegate),
        ``position`` ([x, y] inside the item; scene coordinates for a window) or the center."""
        from qtpy_mcp.probe import _quick_widgets as qw

        window = _quick.quick_window_of(obj)
        host = _quick.quick_widget_for(window)
        item = None if _quick.is_quick_window(obj) else obj
        if item is not None and tab is not None:
            item = qw.tab_button(item, tab)
        elif item is not None and (row is not None or text is not None):
            item = qw.delegate(item, row, text, column)
        if item is None:
            x, y = (position or [window.width() / 2, window.height() / 2])[:2]
            point = QPointF(float(x), float(y))
        elif position is not None and (tab is None and row is None and text is None):
            point = item.mapToScene(QPointF(float(position[0]), float(position[1])))
        else:
            point = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
        centered = item is not None and (
            position is None or tab is not None or row is not None or text is not None
        )
        return QuickTarget(obj, item, window, host, point, centered)

    def check(self, target: QuickTarget, force: bool) -> dict[str, Any] | None:
        if target.item is None:
            return None
        report = actionability(self._registry, target.item, target.point)
        # Popups and page transitions animate opacity/position: give those a moment to settle
        # (the same idea as the auto-wait before widget actions); a disabled item fails at once.
        deadline = time.monotonic() + SETTLE_MS / 1000.0
        while (
            not report["actionable"]
            and not force
            and "disabled" not in report["problems"]
            and time.monotonic() < deadline
        ):
            pump(30)
            target.point = (
                target.item.mapToScene(QPointF(target.item.width() / 2, target.item.height() / 2))
                if target.position_is_center
                else target.point
            )
            report = actionability(self._registry, target.item, target.point)
        if not report["actionable"] and not force:
            raise ValueError(
                f"{_quick.qml_type(target.item)} {target.item.objectName()!r} is not actionable: "
                f"{'; '.join(report['problems'])} (pass force=true to send the event anyway)"
            )
        return report

    # --------------------------------------------------------------- events
    @staticmethod
    def _qmods(modifiers: list[str] | None) -> Any:
        from qtpy_mcp.probe.interactor import _parse_modifiers

        return _parse_modifiers(modifiers)

    @staticmethod
    def _button(name: str) -> Any:
        from qtpy_mcp.probe.interactor import _BUTTON_MAP

        return _BUTTON_MAP[name]

    def _activate(self, target: QuickTarget) -> None:
        window = target.window
        if target.host is None and not window.isActive():
            window.requestActivate()
            pump(0)

    def _move_pointer(self, receiver: Any, point: Any, buttons: Sequence[str]) -> None:
        """Move the pointer; with buttons held, deliver the move *with* those buttons.

        ``QTest.mouseMove`` on a widget (a ``QQuickWidget`` host) sends a button-less move, which
        Qt Quick treats as hover: the item holding the press never sees the drag.
        """
        if buttons and isinstance(receiver, QtWidgets.QWidget):
            held = Qt.MouseButton.NoButton
            for name in buttons:
                held = held | self._button(name)
            local = QPointF(point)
            event = QtGui.QMouseEvent(
                QEvent.Type.MouseMove,
                local,
                QPointF(receiver.mapToGlobal(point)),
                Qt.MouseButton.NoButton,
                held,
                Qt.KeyboardModifier.NoModifier,
            )
            QtWidgets.QApplication.sendEvent(receiver, event)
            return
        test = qtest()
        if test is None:
            raise ValueError("QtTest is not available in this binding; cannot deliver QML events")
        test.QTest.mouseMove(receiver, point)

    def _mouse_call(self, fn: str, target: QuickTarget, button: str, mods: Any) -> None:
        test = qtest()
        if test is None:
            raise ValueError("QtTest is not available in this binding; cannot deliver QML events")
        getattr(test.QTest, fn)(target.receiver, self._button(button), mods, target.qpoint)

    def mouse(
        self,
        ref: str,
        action: str,
        button: str = "left",
        modifiers: list[str] | None = None,
        position: Sequence[float] | None = None,
        row: int | None = None,
        text: str | None = None,
        tab: int | str | None = None,
        force: bool = False,
        choose: str | None = None,
        timeout_ms: int = 3000,
        input_mode: str = "qt",
    ) -> dict[str, Any]:
        obj = self.resolve(ref)
        target = self.target(obj, position, row, text, tab)
        report = self.check(target, force) if action != "move" else None
        if input_mode == "os":
            return self._os_mouse(ref, target, action, button, modifiers, report)
        mods = self._qmods(modifiers)
        test = qtest()
        if test is None:
            raise ValueError("QtTest is not available in this binding; cannot deliver QML events")
        self._activate(target)
        result: dict[str, Any] = {"ok": True, "action": action, "input_mode": "qt", "qml": True}
        recv = target.receiver
        if action == "click":
            self._mouse_call("mouseClick", target, button, mods)
        elif action == "double_click":
            self._mouse_call("mouseDClick", target, button, mods)
        elif action == "triple_click":
            self._mouse_call("mouseDClick", target, button, mods)
            self._mouse_call("mouseClick", target, button, mods)
        elif action == "press":
            self._mouse_call("mousePress", target, button, mods)
            self._held.append(button)
        elif action == "release":
            self._mouse_call("mouseRelease", target, button, mods)
            if button in self._held:
                self._held.remove(button)
        elif action in ("move", "hover"):
            self._move_pointer(recv, target.qpoint, self._held)
            self._hover_item = target.item
        elif action == "context_menu":
            self._mouse_call("mouseClick", target, "right", mods)
            if choose:
                result["chose"] = self._choose_menu(target.window, choose, timeout_ms)
        else:
            raise ValueError(f"Unknown mouse action {action!r}")
        pump(0)
        if target.item is not None:
            result["target"] = describe_item(self._registry, target.item)
        else:
            result["target"] = {"ref": ref, "class": "QQuickWindow"}
        result["target"]["point"] = [target.point.x(), target.point.y()]
        if report is not None and report["problems"]:
            result["forced_despite"] = report["problems"]
        return result

    def _global(self, target: QuickTarget) -> Any:
        return target.receiver.mapToGlobal(target.qpoint)

    def _os_mouse(
        self,
        ref: str,
        target: QuickTarget,
        action: str,
        button: str,
        modifiers: list[str] | None,
        report: dict[str, Any] | None,
    ) -> dict[str, Any]:
        """Real cursor and buttons (needs a visible, non-offscreen window)."""
        from qtpy_mcp.probe import os_input
        from qtpy_mcp.probe.mouse import OsPointer, modifier_names

        mods = modifier_names(modifiers)
        pointer = OsPointer(os_input.get_backend())
        gpt = self._global(target)
        pointer.modifiers_down(mods)
        try:
            pointer.move(gpt)
            if action in ("click", "double_click", "triple_click", "context_menu"):
                clicks = {"double_click": 2, "triple_click": 3}.get(action, 1)
                for _ in range(clicks):
                    pointer.press(gpt, "right" if action == "context_menu" else button)
                    pointer.release(gpt, "right" if action == "context_menu" else button)
            elif action == "press":
                pointer.press(gpt, button)
            elif action == "release":
                pointer.release(gpt, button)
            elif action not in ("move", "hover"):
                raise ValueError(f"Unknown mouse action {action!r}")
        finally:
            pointer.modifiers_up(mods)
        pump(0)
        result: dict[str, Any] = {"ok": True, "action": action, "input_mode": "os", "qml": True}
        if target.item is not None:
            result["target"] = describe_item(self._registry, target.item)
        if report is not None and report["problems"]:
            result["forced_despite"] = report["problems"]
        return result

    def _choose_menu(self, window: Any, choose: str, timeout_ms: int) -> list[str]:
        """Click ``"File > Export > PNG"`` through the open QML ``Menu`` popups."""
        from qtpy_mcp.probe import _quick_widgets as qw

        picked: list[str] = []
        for wanted in [p.strip() for p in choose.split(">") if p.strip()]:
            found: list[Any] = []

            def look(wanted: str = wanted, found: list[Any] = found) -> bool:
                found[:] = qw.menu_items(window, wanted)
                return bool(found)

            wait_until(look, timeout_ms, f"menu entry {wanted!r}")
            item = found[0]
            center = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
            sub = QuickTarget(item, item, window, _quick.quick_widget_for(window), center)
            self._mouse_call("mouseClick", sub, "left", Qt.KeyboardModifier.NoModifier)
            pump(50)
            picked.append(str(item.property("text")))
        return picked

    # --------------------------------------------------------------- scroll
    def scroll(
        self,
        ref: str,
        dx: int = 0,
        dy: int = 0,
        to: str | None = None,
        into_view: bool = False,
        position: Sequence[float] | None = None,
        row: int | None = None,
        text: str | None = None,
        modifiers: list[str] | None = None,
        input_mode: str = "qt",
    ) -> dict[str, Any]:
        from qtpy_mcp.probe import _quick_widgets as qw

        obj = self.resolve(ref)
        flick = qw.flickable_of(obj)
        before = qw.flick_values(flick)
        if to is not None:
            if flick is None:
                raise ValueError(f"{_quick.qml_type(obj)} is not inside a Flickable/ListView")
            qw.flick_to(flick, to)
        elif into_view:
            if flick is None:
                raise ValueError(f"{_quick.qml_type(obj)} is not inside a Flickable/ListView")
            qw.flick_into_view(flick, obj, row, text)
        else:
            if not dx and not dy:
                raise ValueError("Give dx/dy (notches), to=, or into_view=true")
            target = self.target(obj, position, row, text)
            if input_mode == "os":
                from qtpy_mcp.probe import os_input

                backend = os_input.get_backend()
                gpt = self._global(target)
                backend.move(gpt.x(), gpt.y())
                os_input.pause(0.015)
                backend.wheel(int(dx), int(dy))
                os_input.pause(0.06)
            else:
                self._wheel(target, dx, dy, modifiers)
        pump(0)
        after = qw.flick_values(flick)
        return {
            "ok": True,
            "input_mode": input_mode,
            "qml": True,
            "before": before,
            "after": after,
            "scrolled": before != after,
        }

    def _wheel(self, target: QuickTarget, dx: int, dy: int, modifiers: list[str] | None) -> None:
        from qtpy_mcp.probe.mouse import WHEEL_NOTCH, _make_wheel_event

        mods = self._qmods(modifiers)
        # Position the pointer first so Flickable's wheel handling sees a hovered item.
        qtest().QTest.mouseMove(target.receiver, target.qpoint)  # type: ignore[union-attr]
        sx = (1 if dx > 0 else -1) if dx else 0
        sy = (1 if dy > 0 else -1) if dy else 0
        angle = QPoint(-sx * WHEEL_NOTCH, -sy * WHEEL_NOTCH)
        local = QPointF(target.point)
        gpt = (
            QPointF(target.host.mapToGlobal(target.qpoint))
            if target.host is not None
            else QPointF(target.window.mapToGlobal(target.qpoint))
        )
        for _ in range(max(abs(int(dx)), abs(int(dy)))):
            event = _make_wheel_event(local, gpt, angle, mods)
            QtWidgets.QApplication.sendEvent(target.receiver, event)
            pump(0)
        self._settle(target.item)

    @staticmethod
    def _settle(item: Any) -> None:
        """Wait until a wheel-driven Flickable stops moving (Qt animates wheel scrolling)."""
        from qtpy_mcp.probe import _quick_widgets as qw

        flick = qw.flickable_of(item) if item is not None else None
        if flick is None:
            return
        last = qw.flick_values(flick)
        deadline = time.monotonic() + 1.0
        stable = 0
        while stable < 3 and time.monotonic() < deadline:
            pump(20)
            now = qw.flick_values(flick)
            stable = stable + 1 if now == last else 0
            last = now

    # ------------------------------------------------------------ keyboard
    def key_window(self, obj: Any | None) -> Any:
        """The Qt Quick window that should receive keys (the focus window by default)."""
        if obj is not None:
            return _quick.quick_window_of(obj)
        focus = QtGui.QGuiApplication.focusWindow()
        if _quick.is_quick_window(focus):
            return focus
        for window in QtGui.QGuiApplication.allWindows():
            if _quick.is_quick_window(window) and window.isVisible():
                return window
        raise ValueError("No focused Qt Quick window and no ref provided")

    def focus_item(self, obj: Any) -> None:
        """Give an item active focus (what ``forceActiveFocus`` does in QML)."""
        window = _quick.quick_window_of(obj)
        host = _quick.host_widget(obj)
        if host is not None:
            self._focus_host(host)
        elif not window.isActive():
            window.requestActivate()
            pump(0)
        if _quick.is_item(obj):
            obj.forceActiveFocus()
        pump(0)

    @staticmethod
    def _focus_host(host: Any) -> None:
        """Focus a ``QQuickWidget`` so the scene inside it accepts key events.

        A widget in a host that never made its window active (Houdini keeps focus on its own
        panes) never gets a real focus-in, and its Qt Quick scene then ignores every key. Send
        the focus-in the widget would have received.
        """
        focus_reason = Qt.FocusReason
        host.setFocus(focus_reason.OtherFocusReason)
        if not host.hasFocus():
            event = QtGui.QFocusEvent(QEvent.Type.FocusIn, focus_reason.ActiveWindowFocusReason)
            QtWidgets.QApplication.sendEvent(host, event)
        pump(0)

    def keys(
        self,
        ref: str | None,
        keys: str | list[str] | None,
        action: str,
        text: str | None,
        method: str,
        clear_first: bool,
        delay_ms: int,
    ) -> dict[str, Any]:
        obj = self.resolve(ref) if ref else None
        window = self.key_window(obj)
        if obj is not None:
            self.focus_item(obj)
            if _quick.is_item(obj) and window.activeFocusItem() is None:
                # The scene never got active focus (its host window is in the background, so
                # Qt will not hand it one): deliver keys straight to the item, which is what
                # the window would do for its active-focus item.
                log.debug("no active-focus item in %r; sending keys to %r", window, obj)
                window = obj
        result: dict[str, Any] = {"ok": True, "input_mode": "qt", "qml": True}
        if clear_first:
            self._chord(window, "Ctrl+A", "press")
            self._chord(window, "Delete", "press")
        if text is not None:
            self._text(window, text, method)
            result["typed"] = len(text)
        if keys is not None:
            sent = []
            for chord in [keys] if isinstance(keys, str) else list(keys):
                self._chord(window, chord, action)
                sent.append(chord)
                if delay_ms:
                    pump(delay_ms)
            result["keys"] = sent
        pump(0)
        focus = window.activeFocusItem() if _quick.is_quick_window(window) else window
        result["focus"] = describe_item(self._registry, focus) if focus is not None else None
        return result

    @staticmethod
    def _send_key(window: Any, kind: Any, key: Any, mods: Any, text: str) -> None:
        QtWidgets.QApplication.sendEvent(window, QtGui.QKeyEvent(kind, key, mods, text))

    def _chord(self, window: Any, chord: str, action: str) -> None:
        from qtpy_mcp.probe.interactor import _MODIFIER_MAP
        from qtpy_mcp.probe.keyboard import _MODIFIER_KEYS, _flags, _qt_key, parse_chord

        mods, key = parse_chord(chord)
        code, text = _qt_key(key)
        flags = _flags(mods)
        press, release = QEvent.Type.KeyPress, QEvent.Type.KeyRelease
        held = Qt.KeyboardModifier.NoModifier
        if action in ("press", "down"):
            for name in mods:
                self._send_key(window, press, _MODIFIER_KEYS[name], held | _MODIFIER_MAP[name], "")
                held = held | _MODIFIER_MAP[name]
            self._send_key(window, press, code, flags, text)
        if action in ("press", "up"):
            self._send_key(window, release, code, flags, text)
            for i in reversed(range(len(mods))):
                self._send_key(window, release, _MODIFIER_KEYS[mods[i]], _flags(mods[:i]), "")
        pump(0)

    def _text(self, window: Any, text: str, method: str) -> None:
        from qtpy_mcp.probe.keyboard import _special_char

        if method == "paste":
            clipboard = QtWidgets.QApplication.clipboard()
            previous = clipboard.text()
            try:
                clipboard.setText(text)
                self._chord(window, "Ctrl+V", "press")
            finally:
                clipboard.setText(previous)
        elif method == "ime":
            focus = window.activeFocusItem() if _quick.is_quick_window(window) else window
            if focus is None:
                raise ValueError("No active-focus item to receive the input-method text")
            event = QtGui.QInputMethodEvent()
            event.setCommitString(text)
            QtWidgets.QApplication.sendEvent(focus, event)
        else:
            no_mod = Qt.KeyboardModifier.NoModifier
            for char in text:
                code, key_text = _special_char(char)
                self._send_key(window, QEvent.Type.KeyPress, code, no_mod, key_text)
                self._send_key(window, QEvent.Type.KeyRelease, code, no_mod, key_text)
        pump(0)

    def focus(self, action: str, ref: str | None, steps: int) -> dict[str, Any]:
        obj = self.resolve(ref) if ref else None
        window = self.key_window(obj)
        if action == "set":
            if obj is None:
                raise ValueError("action='set' needs ref")
            self.focus_item(obj)
        elif action in ("next", "prev"):
            if window.activeFocusItem() is None and obj is not None:
                self.focus_item(obj)
            for _ in range(max(1, int(steps))):
                self._chord(window, "Tab" if action == "next" else "Shift+Tab", "press")
        current = window.activeFocusItem()
        return {
            "ok": True,
            "qml": True,
            "focus": describe_item(self._registry, current) if current is not None else None,
            "active_window": window.title(),
        }

    # ----------------------------------------------------------------- drag
    def drag(
        self,
        source: dict[str, Any],
        target: dict[str, Any] | None,
        delta: list[int] | None,
        button: str,
        modifiers: list[str] | None,
        steps: int,
        hold_ms: int,
        force: bool = False,
    ) -> dict[str, Any]:
        src_obj = self.resolve(str(source["ref"]))
        src = self.target(
            src_obj,
            source.get("position"),
            source.get("row"),
            source.get("text"),
            source.get("tab"),
            int(source.get("column", 0)),
        )
        self.check(src, force)
        if target is not None:
            dst_obj = self.resolve(str(target["ref"]))
            dst = self.target(
                dst_obj,
                target.get("position"),
                target.get("row"),
                target.get("text"),
                target.get("tab"),
                int(target.get("column", 0)),
            )
            end = dst.point
        elif delta is not None:
            end = QPointF(src.point.x() + delta[0], src.point.y() + delta[1])
        else:
            raise ValueError("Give a target (ref/row/tab/position) or delta=[dx, dy]")
        mods = self._qmods(modifiers)
        test = qtest()
        if test is None:
            raise ValueError("QtTest is not available in this binding; cannot deliver QML events")
        self._activate(src)
        recv = src.receiver
        start = src.point
        n = max(1, int(steps))
        self._mouse_call("mousePress", src, button, mods)
        try:
            # Qt Quick starts a drag only after the pointer left the start-drag distance.
            slop = QtGui.QGuiApplication.styleHints().startDragDistance() + 2
            dx, dy = end.x() - start.x(), end.y() - start.y()
            length = (dx * dx + dy * dy) ** 0.5
            path = []
            if length > slop + 1:
                path.append(QPoint(round(start.x() + dx / length * slop),
                                   round(start.y() + dy / length * slop)))  # fmt: skip
            path.extend(
                QPoint(round(start.x() + dx * i / n), round(start.y() + dy * i / n))
                for i in range(1, n + 1)
            )
            for pt in path:
                self._move_pointer(recv, pt, [button])
                pump(0)
            if hold_ms:
                pump(hold_ms)
        finally:
            release = QuickTarget(
                src_obj, None, src.window, src.host, QPointF(path[-1] if path else start)
            )
            self._mouse_call("mouseRelease", release, button, mods)
        pump(0)
        result: dict[str, Any] = {
            "ok": True,
            "qml": True,
            "kind": "drag",
            "input_mode": "qt",
            "method": "mouse",
            "from": [start.x(), start.y()],
            "to": [end.x(), end.y()],
        }
        if src.item is not None:
            result["source"] = describe_item(self._registry, src.item)
        return result
