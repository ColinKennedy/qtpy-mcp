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
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from types import ModuleType

from qtpy_mcp.json_types import (
    JsonObject,
    json_int,
    opt_float_list,
    opt_int,
    opt_str,
    opt_tab,
    to_int,
)
from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._activation import activate_quick_window
from qtpy_mcp.probe._qt import QtCore, QtGui, QtWidgets, native, scoped
from qtpy_mcp.probe._quick_protocols import (
    QtObjectLike,
    QuickItemLike,
    QuickWidgetLike,
    QuickWindowLike,
)
from qtpy_mcp.probe.redaction import redact_text
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.reply_types import (
    ActionabilityReport,
    InputReply,
    TargetInfo,
)

_log = logging.getLogger(__name__)

_Qt = scoped(QtCore.Qt)
_QPointF = QtCore.QPointF
_QPoint = QtCore.QPoint
_QEvent = scoped(QtCore.QEvent)

_MODULES: dict[str, ModuleType | None] = {}
_SETTLE_MS = 1000


# ------------------------------------------------------------------- targets


@dataclass
class QuickTarget:
    """Where an event goes: the window (or QQuickWidget host) and the scene point."""

    obj: QtObjectLike  # the item (or window) the caller named
    item: QuickItemLike | None
    window: QuickWindowLike
    host: QuickWidgetLike | None
    point: QtCore.QPointF  # in window/scene coordinates
    position_is_center: bool = False  # re-derive the point if the item moves while settling

    @property
    def receiver(self) -> QuickWidgetLike | QuickWindowLike:
        return self.host if self.host is not None else self.window

    @property
    def qpoint(self) -> QtCore.QPoint:
        return _QPoint(_quick.finite_round(self.point.x()), _quick.finite_round(self.point.y()))

    @property
    def local(self) -> QtCore.QPointF:
        return self.item.mapFromScene(self.point) if self.item is not None else self.point


class QuickInput:
    """Mouse, wheel, keyboard, focus and drag on Qt Quick targets."""

    def __init__(self, registry: RefRegistry) -> None:
        self._registry = registry
        self._held: dict[str, QuickTarget] = {}

    # -------------------------------------------------------------- resolve
    def resolve(self, ref: str) -> QuickItemLike | QuickWindowLike:
        return _quick.resolve_quick(self._registry, ref)

    def wants(self, ref: str | None) -> bool:
        """True when ``ref`` names a Qt Quick object (the caller then uses this class)."""
        return ref is not None and _quick.is_quick(self._registry.resolve(ref))

    def target(
        self,
        obj: QuickItemLike | QuickWindowLike,
        position: Sequence[float] | None = None,
        row: int | None = None,
        text: str | None = None,
        tab: int | str | None = None,
        column: int = 0,
    ) -> QuickTarget:
        """Return the event target for a tab, a view row, a position or the center.

        ``tab`` picks a TabBar button, ``row``/``text`` a view delegate, and ``position`` is [x, y]
        inside the item (scene coordinates for a window).
        """
        # NOTE: a module-level import would be circular.
        from qtpy_mcp.probe import _quick_widgets as qw

        window = _quick.quick_window_of(obj)
        host = _quick.quick_widget_for(window)
        item: QuickItemLike | None = obj if _quick.is_item(obj) else None

        # An empty string is a value of its own here, not the same as None.
        if item and tab is not None:  # colint: ignore[API-006]
            item = qw.tab_button(item, tab)
        elif item and (row is not None or text is not None):  # colint: ignore[API-006]
            item = qw.delegate(item, row, text, column)

        if not item:
            point = _window_point(position, window)
        elif position is not None and (  # colint: ignore[API-006]
            tab is None and row is None and text is None  # colint: ignore[API-006]
        ):
            point = item.mapToScene(_QPointF(float(position[0]), float(position[1])))
        else:
            point = item.mapToScene(_QPointF(item.width() / 2, item.height() / 2))

        centered = item is not None and (
            position is None or tab is not None or row is not None or text is not None
        )

        return QuickTarget(obj, item, window, host, point, centered)

    @staticmethod
    def require_shown(obj: QtObjectLike, what: str) -> None:
        """Refuse to send input into a window that is closed or hidden: nothing would happen."""
        if not _quick.is_shown(obj):
            window = _quick.quick_window_of(obj)

            raise ValueError(
                f"Cannot send {what}: the window {window.title()!r} is not visible (closed or "
                "hidden). Show it first."
            )

    def check(self, target: QuickTarget, force: bool) -> ActionabilityReport | None:
        if not force:
            self.require_shown(target.window, "input")

        if target.item is None:
            return None

        report = actionability(self._registry, target.item, target.point)
        # Popups and page transitions animate opacity/position: give those a moment to settle
        # (the same idea as the auto-wait before widget actions); a disabled item fails at once.
        deadline = time.monotonic() + _SETTLE_MS / 1000.0

        while (
            not report["actionable"]
            and not force
            and "disabled" not in _problems(report)
            and time.monotonic() < deadline
        ):
            pump(30)
            target.point = (
                target.item.mapToScene(_QPointF(target.item.width() / 2, target.item.height() / 2))
                if target.position_is_center
                else target.point
            )
            report = actionability(self._registry, target.item, target.point)

        if not report["actionable"] and not force:
            raise ValueError(
                f"{_quick.qml_type(target.item)} {target.item.objectName()!r} is not actionable: "
                f"{'; '.join(_problems(report))} (pass force=true to send the event anyway)"
            )

        return report

    # --------------------------------------------------------------- events
    @staticmethod
    def _qmods(modifiers: list[str] | None) -> QtCore.Qt.KeyboardModifier:
        # NOTE: a module-level import would be circular.
        from qtpy_mcp.probe.interactor import parse_modifiers

        return parse_modifiers(modifiers)

    @staticmethod
    def _button(name: str) -> QtCore.Qt.MouseButton:
        # NOTE: a module-level import would be circular.
        from qtpy_mcp.probe.interactor import BUTTON_MAP

        return BUTTON_MAP[name]

    def _activate(self, target: QuickTarget) -> None:
        window = target.window

        if target.host is None and not window.isActive():
            activate_quick_window(window)

    def _held_buttons(self) -> QtCore.Qt.MouseButton:
        buttons = _Qt.MouseButton.NoButton

        for name, target in tuple(self._held.items()):
            if not _quick.is_alive(target.receiver) or not _quick.is_alive(target.window):
                del self._held[name]

                continue

            if not _quick.is_shown(target.window):
                del self._held[name]

                continue

            buttons |= self._button(name)

        return buttons

    def cancel_presses(self) -> None:
        held, self._held = self._held, {}

        for target in held.values():
            window = target.window

            if not _quick.is_alive(window) or not hasattr(window, "mouseGrabberItem"):
                continue

            grabber = window.mouseGrabberItem()

            if _quick.is_item(grabber) and hasattr(grabber, "ungrabMouse"):
                grabber.ungrabMouse()

    def _mouse_call(
        self, fn: str, target: QuickTarget, button: str, mods: QtCore.Qt.KeyboardModifier
    ) -> None:
        test = qtest()

        if test is None:
            _mouse_without_qtest(fn, target.receiver, self._button(button), mods, target.qpoint)

            return

        if not hasattr(test.QTest, fn):
            raise ValueError(f"QTest has no {fn}() in this binding")

        getattr(test.QTest, fn)(target.receiver, self._button(button), mods, target.qpoint)

    def _double_click(
        self, target: QuickTarget, button: str, mods: QtCore.Qt.KeyboardModifier
    ) -> None:
        """Press, release, double-click, release: what a window gets from ``QTest.mouseDClick``.

        For a ``QQuickWidget`` host ``QTest.mouseDClick`` sends only the double-click event, with
        no release: the item stays pressed (a Button stays ``down``), the first ``clicked`` never
        fires and the next click arrives on a stuck press. Send the whole sequence instead.
        """
        receiver = target.receiver

        if not isinstance(receiver, QtWidgets.QWidget):
            self._mouse_call("mouseDClick", target, button, mods)

            return

        self._mouse_call("mouseClick", target, button, mods)
        pressed = self._button(button)
        event = QtGui.QMouseEvent(
            _QEvent.Type.MouseButtonDblClick,
            _QPointF(target.qpoint),
            _QPointF(receiver.mapToGlobal(target.qpoint)),
            pressed,
            pressed,
            mods,
        )
        QtWidgets.QApplication.sendEvent(receiver, event)
        self._mouse_call("mouseRelease", target, button, mods)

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
    ) -> InputReply:
        obj = self.resolve(ref)
        target = self.target(obj, position, row, text, tab)
        report = self.check(target, force) if action != "move" else None

        if action == "move" and not force:
            self.require_shown(target.window, "a mouse move")

        if input_mode == "os":
            return self._os_mouse(ref, target, action, button, modifiers, report)

        mods = self._qmods(modifiers)
        self._activate(target)
        result: InputReply = {"ok": True, "action": action, "input_mode": "qt", "qml": True}
        recv = target.receiver

        if action == "click":
            self._mouse_call("mouseClick", target, button, mods)
        elif action == "double_click":
            self._double_click(target, button, mods)
        elif action == "triple_click":
            self._double_click(target, button, mods)
            self._mouse_call("mouseClick", target, button, mods)
        elif action == "press":
            pressed = self._button(button)
            buttons = self._held_buttons() | pressed
            self._held[button] = target
            self._send_mouse_event(target, _QEvent.Type.MouseButtonPress, pressed, buttons, mods)
        elif action == "release":
            self._held.pop(button, None)
            self._send_mouse_event(
                target,
                _QEvent.Type.MouseButtonRelease,
                self._button(button),
                self._held_buttons(),
                mods,
            )
        elif action in ("move", "hover"):
            buttons = self._held_buttons()

            if buttons != _Qt.MouseButton.NoButton:
                self._send_mouse_event(
                    target, _QEvent.Type.MouseMove, _Qt.MouseButton.NoButton, buttons, mods
                )
            else:
                _move_pointer(recv, target.qpoint)
        elif action == "context_menu":
            self._mouse_call("mouseClick", target, "right", mods)

            if choose:
                result["chose"] = self._choose_menu(target.window, choose, timeout_ms)
        else:
            raise ValueError(f"Unknown mouse action {action!r}")

        pump(0)
        described: TargetInfo

        if target.item is None:
            described = {"ref": ref, "class": "QQuickWindow"}
        else:
            live = self._describe_or_none(target.item)

            if live is None:
                # The handler destroyed the item it was clicked on: the event was delivered.
                result["target_deleted"] = True
                described = {"ref": ref, "class": "(deleted)"}
            else:
                described = live

        described["point"] = [target.point.x(), target.point.y()]
        result["target"] = described

        if report is not None and report["problems"]:
            result["forced_despite"] = report["problems"]

        return result

    def _global(self, target: QuickTarget) -> QtCore.QPoint:
        return target.receiver.mapToGlobal(target.qpoint)

    def _os_mouse(
        self,
        ref: str,
        target: QuickTarget,
        action: str,
        button: str,
        modifiers: list[str] | None,
        report: ActionabilityReport | None,
    ) -> InputReply:
        """Real cursor and buttons (needs a visible, non-offscreen window)."""
        # NOTE: a module-level import would be circular.
        from qtpy_mcp.probe import _os_pointer_guard, os_input
        from qtpy_mcp.probe.mouse import OsPointer, modifier_names

        mods = modifier_names(modifiers)
        gpt = self._global(target)

        if action != "release":
            _os_pointer_guard.require_pointer_target(
                _os_pointer_guard.owner_of(target.receiver), gpt, ref
            )

        pointer = OsPointer(os_input.get_backend())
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
        result: InputReply = {"ok": True, "action": action, "input_mode": "os", "qml": True}

        if target.item is not None:
            live = self._describe_or_none(target.item)

            if live is None:
                result["target_deleted"] = True
            else:
                result["target"] = live

        if report and report["problems"]:
            result["forced_despite"] = report["problems"]

        return result

    def _choose_menu(self, window: QuickWindowLike, choose: str, timeout_ms: int) -> list[str]:
        """Click ``"File > Export > PNG"`` through the open QML ``Menu`` popups."""
        # NOTE: a module-level import would be circular.
        from qtpy_mcp.probe import _quick_widgets as qw

        picked: list[str] = []

        for wanted in [p.strip() for p in choose.split(">") if p.strip()]:
            found: list[QuickItemLike] = []

            def look(wanted: str = wanted, found: list[QuickItemLike] = found) -> bool:
                found[:] = qw.menu_items(window, wanted)

                return bool(found)

            wait_until(look, timeout_ms, f"menu entry {wanted!r}")
            item = found[0]
            center = item.mapToScene(_QPointF(item.width() / 2, item.height() / 2))
            sub = QuickTarget(item, item, window, _quick.quick_widget_for(window), center)
            self._mouse_call("mouseClick", sub, "left", _Qt.KeyboardModifier.NoModifier)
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
    ) -> InputReply:
        # NOTE: a module-level import would be circular.
        from qtpy_mcp.probe import _quick_widgets as qw

        obj = self.resolve(ref)
        self.require_shown(obj, "a scroll")
        stepper = qw.stepper_of(obj)

        if stepper is not None:
            return self._step(ref, stepper, dx, dy, to, row, text, into_view)

        flick = qw.flickable_of(obj)
        before = qw.flick_values(flick)

        # An empty string is a value of its own here, not the same as None.
        if to is not None:  # colint: ignore[API-006]
            if flick is None:
                raise ValueError(f"{_quick.qml_type(obj)} is not inside a Flickable/ListView")

            qw.flick_to(flick, to)
        elif into_view:
            if flick is None or not _quick.is_item(obj):
                raise ValueError(f"{_quick.qml_type(obj)} is not inside a Flickable/ListView")

            qw.flick_into_view(flick, obj, row, text)
        else:
            if not dx and not dy:
                raise ValueError("Give dx/dy (notches), to=, or into_view=true")

            target = self.target(obj, position, row, text)

            if input_mode == "os":
                # NOTE: a module-level import would be circular.
                from qtpy_mcp.probe import _os_pointer_guard, os_input

                gpt = self._global(target)
                _os_pointer_guard.require_pointer_target(
                    _os_pointer_guard.owner_of(target.receiver), gpt, ref
                )
                backend = os_input.get_backend()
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

    def _step(
        self,
        ref: str,
        control: QuickItemLike,
        dx: int,
        dy: int,
        to: str | None,
        row: int | None,
        text: str | None,
        into_view: bool,
    ) -> InputReply:
        """``scroll`` for a PathView, SwipeView, Tumbler or ScrollBar: change its index/position.

        A wheel event does not move these, so the reply used to say ``ok`` with nothing changed.
        """
        # NOTE: a module-level import would be circular.
        from qtpy_mcp.probe import _quick_widgets as qw

        # An empty string is a value of its own here, not the same as None.
        if text is not None:  # colint: ignore[API-006]
            raise ValueError(
                f"{_quick.qml_type(control)} scrolls by index: give row=, dx/dy or to=, not text="
            )

        # Zero is a valid value here, not the same as None.
        if into_view and row is None:  # colint: ignore[API-006]
            raise ValueError(f"into_view on a {_quick.qml_type(control)} needs row=")

        # Zero, False and empty values differ from None here.
        if to is None and row is None and not dx and not dy:  # colint: ignore[API-006]
            raise ValueError("Give dx/dy (notches), to=, or row=")

        before, after = qw.step_scroll(control, int(dx) + int(dy), to, row)
        result: InputReply = {
            "ok": True,
            "input_mode": "qt",
            "qml": True,
            "control": _quick.qml_type(control),
            "value_before": before,
            "value_after": after,
            "scrolled": before != after,
        }

        if control.property("count") is not None:
            result["count"] = int(to_int(control.property("count")))

        if before == after:
            result["note"] = f"{_quick.qml_type(control)} {ref} is already at that position"

        return result

    def _wheel(self, target: QuickTarget, dx: int, dy: int, modifiers: list[str] | None) -> None:
        # NOTE: a module-level import would be circular.
        from qtpy_mcp.probe.mouse import WHEEL_NOTCH, make_wheel_event

        mods = self._qmods(modifiers)
        # Position the pointer first so Flickable's wheel handling sees a hovered item.
        _move_pointer(target.receiver, target.qpoint)
        angle = _wheel_angle(WHEEL_NOTCH, dx, dy)
        local = _QPointF(target.point)
        gpt = (
            _QPointF(target.host.mapToGlobal(target.qpoint))
            if target.host is not None
            else _QPointF(target.window.mapToGlobal(target.qpoint))
        )

        for _ in range(max(abs(int(dx)), abs(int(dy)))):
            event = make_wheel_event(local, gpt, angle, mods)
            QtWidgets.QApplication.sendEvent(_quick.as_qobject(target.receiver), event)
            pump(0)

        self._settle(target.item)

    @staticmethod
    def _settle(item: QuickItemLike | None) -> None:
        """Wait until a wheel-driven Flickable stops moving (Qt animates wheel scrolling)."""
        # NOTE: a module-level import would be circular.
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
    def key_window(self, obj: QtObjectLike | None) -> QuickWindowLike:
        """The Qt Quick window that should receive keys (the focus window by default)."""
        # Only None means missing; this type's truthiness is not guaranteed.
        if obj is not None:  # colint: ignore[API-006]
            return _quick.quick_window_of(obj)

        focus = QtGui.QGuiApplication.focusWindow()

        if _quick.is_quick_window(focus):
            return focus

        for window in QtGui.QGuiApplication.allWindows():
            if _quick.is_quick_window(window) and window.isVisible():
                return window

        raise ValueError("No focused Qt Quick window and no ref provided")

    def focus_item(self, obj: QtObjectLike) -> None:
        """Give an item active focus (what ``forceActiveFocus`` does in QML)."""
        window = _quick.quick_window_of(obj)
        host = _quick.host_widget(obj)

        if isinstance(host, QtWidgets.QWidget):
            self._focus_host(host)
        elif not window.isActive():
            activate_quick_window(window)

        if _quick.is_item(obj):
            obj.forceActiveFocus()

        pump(0)

    @staticmethod
    def _focus_host(host: QtWidgets.QWidget) -> None:
        """Focus a ``QQuickWidget`` so the scene inside it accepts key events.

        A widget in a host that never made its window active (Houdini keeps focus on its own
        panes) never gets a real focus-in, and its Qt Quick scene then ignores every key. Send
        the focus-in the widget would have received.
        """
        focus_reason = _Qt.FocusReason
        host.setFocus(focus_reason.OtherFocusReason)

        if not host.hasFocus():
            event = QtGui.QFocusEvent(_QEvent.Type.FocusIn, focus_reason.ActiveWindowFocusReason)
            QtWidgets.QApplication.sendEvent(host, event)

        pump(0)

    @staticmethod
    def _require_key_target(item: QuickItemLike, edits: bool) -> None:
        """Refuse keys for an item that cannot take them, instead of losing them silently.

        A disabled or hidden item never gets active focus, so the key events would land on
        whatever else holds focus (or nothing) while the reply still said ``ok``.
        """
        name = _require_visible_name(item)

        if edits and item.property("readOnly") is True:
            raise ValueError(f"{name} is read-only; typing into it would change nothing")

    def keys(
        self,
        ref: str | None,
        keys: str | list[str] | None,
        action: str,
        text: str | None,
        method: str,
        clear_first: bool,
        delay_ms: int,
    ) -> InputReply:
        obj = self.resolve(ref) if ref else None

        if obj is not None:
            self.require_shown(obj, "keys")

        key_window = self.key_window(obj)
        window: QuickWindowLike | QuickItemLike = key_window

        if obj is not None and _quick.is_item(obj):
            self._require_key_target(obj, edits=text is not None or clear_first)

        if obj is not None:
            self.focus_item(obj)

            if _quick.is_item(obj) and key_window.activeFocusItem() is None:
                # The scene never got active focus (its host window is in the background, so
                # Qt will not hand it one): deliver keys straight to the item, which is what
                # the window would do for its active-focus item.
                _log.debug("no active-focus item in %r; sending keys to %r", window, obj)
                window = obj

        result: InputReply = {"ok": True, "input_mode": "qt", "qml": True}

        if clear_first:
            self._chord(window, "Ctrl+A", "press")
            self._chord(window, "Delete", "press")

        # An empty string is a value of its own here, not the same as None.
        if text is not None:  # colint: ignore[API-006]
            self._text(window, text, method)
            result["typed"] = len(text)

        # An empty string is a value of its own here, not the same as None.
        if keys is not None:  # colint: ignore[API-006]
            sent: list[str] = []

            for chord in [keys] if isinstance(keys, str) else list(keys):
                self._chord(window, chord, action)
                sent.append(chord)

                if delay_ms:
                    pump(delay_ms)

            result["keys"] = sent

        pump(0)
        focus = window.activeFocusItem() if _quick.is_quick_window(window) else window
        result["focus"] = describe_item(self._registry, focus) if _quick.is_item(focus) else None

        return result

    @staticmethod
    def _send_key(
        window: QuickWindowLike | QuickItemLike,
        kind: QtCore.QEvent.Type,
        key: int,
        mods: QtCore.Qt.KeyboardModifier,
        text: str,
    ) -> None:
        QtWidgets.QApplication.sendEvent(
            _quick.as_qobject(window), QtGui.QKeyEvent(kind, key, mods, text)
        )

    def _chord(self, window: QuickWindowLike | QuickItemLike, chord: str, action: str) -> None:
        # NOTE: a module-level import would be circular.
        from qtpy_mcp.probe.interactor import MODIFIER_MAP
        from qtpy_mcp.probe.keyboard import MODIFIER_KEYS, modifier_flags, parse_chord, qt_key

        mods, key = parse_chord(chord)
        code, text = qt_key(key)
        flags = modifier_flags(mods)
        press, release = _QEvent.Type.KeyPress, _QEvent.Type.KeyRelease
        held = _Qt.KeyboardModifier.NoModifier

        if action in ("press", "down"):
            for name in mods:
                self._send_key(window, press, MODIFIER_KEYS[name], held | MODIFIER_MAP[name], "")
                held = held | MODIFIER_MAP[name]

            self._send_key(window, press, code, flags, text)

        if action in ("press", "up"):
            self._send_key(window, release, code, flags, text)

            for i in reversed(range(len(mods))):
                self._send_key(
                    window, release, MODIFIER_KEYS[mods[i]], modifier_flags(mods[:i]), ""
                )

        pump(0)

    def _paste_text(self, text: str, window: QuickWindowLike | QuickItemLike) -> None:
        """Type text by pasting it, then restore the clipboard."""
        clipboard = QtWidgets.QApplication.clipboard()
        previous = clipboard.text()

        try:
            clipboard.setText(text)
            self._chord(window, "Ctrl+V", "press")
        finally:
            clipboard.setText(previous)

    def _text(self, window: QuickWindowLike | QuickItemLike, text: str, method: str) -> None:
        # NOTE: a module-level import would be circular.
        from qtpy_mcp.probe.keyboard import special_char

        if method == "paste":
            self._paste_text(text, window)
        elif method == "ime":
            _commit_text(text, window)
        else:
            no_mod = _Qt.KeyboardModifier.NoModifier

            for char in text:
                code, key_text = special_char(char)
                self._send_key(window, _QEvent.Type.KeyPress, code, no_mod, key_text)
                self._send_key(window, _QEvent.Type.KeyRelease, code, no_mod, key_text)

        pump(0)

    def focus(self, action: str, ref: str | None, steps: int) -> InputReply:
        obj = self.resolve(ref) if ref else None

        if obj is not None:
            self.require_shown(obj, "a focus change")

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
        reply: InputReply = {
            "ok": True,
            "qml": True,
            "focus": describe_item(self._registry, current) if current is not None else None,
            "active_window": window.title(),
            "focus_confirmed": self._focus_landed(obj, current, action),
        }
        host = _quick.quick_widget_for(window)

        if host is not None:
            # The Quick window of a QQuickWidget is an internal render surface titled
            # "Offscreen"; name the visible top-level window the user sees instead.
            top = host.window()
            reply["render_surface"] = window.title()
            reply["active_window"] = top.windowTitle()
            reply["host_window"] = {"title": top.windowTitle(), "handle": int(top.winId())}

        if not reply["focus_confirmed"] and action == "set" and _quick.is_item(obj):
            reply["requested"] = describe_item(self._registry, obj)

        return reply

    @staticmethod
    def _focus_landed(obj: QtObjectLike | None, current: QuickItemLike | None, action: str) -> bool:
        """Whether active focus is where ``action="set"`` asked (the item or a child of it)."""
        if not current:
            return False

        if action != "set" or not _quick.is_item(obj):
            return True

        return _is_ancestor(obj, current)

    def _drop_point(self, target: JsonObject) -> QtCore.QPointF:
        """Resolve the drag destination to a window point."""
        dst_obj = self.resolve(str(target["ref"]))
        dst = self.target(
            dst_obj,
            opt_float_list(target, "position"),
            opt_int(target, "row"),
            opt_str(target, "text"),
            opt_tab(target, "tab"),
            json_int(target.get("column", 0)),
        )

        return dst.point

    # ----------------------------------------------------------------- drag
    def drag(
        self,
        source: JsonObject,
        target: JsonObject | None,
        delta: list[int] | None,
        button: str,
        modifiers: list[str] | None,
        steps: int,
        hold_ms: int,
        force: bool = False,
    ) -> InputReply:
        src_obj = self.resolve(str(source["ref"]))
        src = self.target(
            src_obj,
            opt_float_list(source, "position"),
            opt_int(source, "row"),
            opt_str(source, "text"),
            opt_tab(source, "tab"),
            json_int(source.get("column", 0)),
        )
        self.check(src, force)

        # An empty container is a value of its own here, not the same as None.
        if target is not None:  # colint: ignore[API-006]
            end = self._drop_point(target)
        elif delta is not None:  # colint: ignore[API-006]
            end = _QPointF(src.point.x() + delta[0], src.point.y() + delta[1])
        else:
            raise ValueError("Give a target (ref/row/tab/position) or delta=[dx, dy]")

        mods = self._qmods(modifiers)
        watch_visibility = _quick.is_shown(src.window)
        self._activate(src)
        self._check_drag_receiver(src, watch_visibility)
        start = src.point
        n = max(1, int(steps))
        # Qt Quick starts a drag only after the pointer left the start-drag distance.
        slop = QtGui.QGuiApplication.styleHints().startDragDistance() + 2
        dx, dy = end.x() - start.x(), end.y() - start.y()
        length = (dx * dx + dy * dy) ** 0.5
        path: list[QtCore.QPoint] = []

        if length > slop + 1:
            path.append(_QPoint(round(start.x() + dx / length * slop),
                               round(start.y() + dy / length * slop)))  # fmt: skip

        path.extend(
            _QPoint(round(start.x() + dx * i / n), round(start.y() + dy * i / n))
            for i in range(1, n + 1)
        )
        release = QuickTarget(src_obj, None, src.window, src.host, start)
        pressed = self._button(button)
        self._send_mouse_event(src, _QEvent.Type.MouseButtonPress, pressed, pressed, mods)

        try:
            self._move_drag(release, path, pressed, mods, hold_ms, watch_visibility)
        finally:
            if _quick.is_alive(release.receiver):
                self._send_mouse_event(
                    release,
                    _QEvent.Type.MouseButtonRelease,
                    pressed,
                    _Qt.MouseButton.NoButton,
                    mods,
                )
            else:
                _log.debug("The QML drag receiver was destroyed before mouse release")

        pump(0)
        result: InputReply = {
            "ok": True,
            "qml": True,
            "kind": "drag",
            "input_mode": "qt",
            "method": "mouse",
            "from": [start.x(), start.y()],
            "to": [end.x(), end.y()],
        }

        if src.item is not None:
            described = self._describe_or_none(src.item)

            if described is None:
                # QML removed the dragged item (a drop that reshapes its model): the drag worked.
                result["source_deleted"] = True
            else:
                result["source"] = described

        return result

    @staticmethod
    def _check_drag_receiver(target: QuickTarget, watch_visibility: bool) -> None:
        if not _quick.is_alive(target.receiver) or not _quick.is_alive(target.window):
            raise ValueError("Cannot continue the QML drag: the receiver was destroyed")

        if watch_visibility and not _quick.is_shown(target.window):
            raise ValueError("Cannot continue the QML drag: the receiver was hidden")

    @staticmethod
    def _send_mouse_event(
        target: QuickTarget,
        kind: QtCore.QEvent.Type,
        button: QtCore.Qt.MouseButton,
        buttons: QtCore.Qt.MouseButton,
        mods: QtCore.Qt.KeyboardModifier,
    ) -> None:
        # QtTest holds pressed buttons globally. A synthetic mouse sequence
        # belongs to its probe even if the receiver is destroyed before release.
        receiver = target.receiver
        event = QtGui.QMouseEvent(
            kind,
            target.point,
            _QPointF(receiver.mapToGlobal(target.qpoint)),
            button,
            buttons,
            mods,
        )

        if hasattr(event, "setTimestamp"):
            event.setTimestamp(int(time.monotonic() * 1000))

        QtWidgets.QApplication.sendEvent(_quick.as_qobject(receiver), event)

    def _move_drag(
        self,
        target: QuickTarget,
        path: list[QtCore.QPoint],
        pressed: QtCore.Qt.MouseButton,
        mods: QtCore.Qt.KeyboardModifier,
        hold_ms: int,
        watch_visibility: bool,
    ) -> None:
        for point in path:
            self._check_drag_receiver(target, watch_visibility)
            target.point = _QPointF(point)
            self._send_mouse_event(
                target, _QEvent.Type.MouseMove, _Qt.MouseButton.NoButton, pressed, mods
            )
            pump(0)

        if hold_ms:
            pump(hold_ms)

        self._check_drag_receiver(target, watch_visibility)

    def _describe_or_none(self, item: QuickItemLike) -> TargetInfo | None:
        """``describe_item``, or ``None`` when QML deleted ``item`` in the meantime."""
        try:
            return describe_item(self._registry, item)
        except RuntimeError:
            _log.debug("the '%s' was deleted by QML during the action", type(item).__name__)

            return None


def _module(package: str) -> ModuleType | None:
    """The binding's ``package`` module or ``None`` when it is not installed (cached)."""
    if package not in _MODULES:
        try:
            _MODULES[package] = native(package)
        except ImportError:
            _log.debug("'%s' is not available in this host", package)
            _MODULES[package] = None

    return _MODULES[package]


def qtest() -> ModuleType | None:
    """``QtTest`` or ``None``: Maya's PySide6 ships without it, so every use needs a fallback."""
    return _module("QtTest")


def _send_mouse(
    receiver: QuickWidgetLike | QuickWindowLike,
    kind: QtCore.QEvent.Type,
    point: QtCore.QPointF | QtCore.QPoint,
    button: QtCore.Qt.MouseButton,
    buttons: QtCore.Qt.MouseButton,
    mods: QtCore.Qt.KeyboardModifier,
) -> None:
    """Send one ``QMouseEvent`` to a ``QQuickWidget`` or ``QQuickWindow`` (what QTest does)."""
    event = QtGui.QMouseEvent(
        kind,
        _QPointF(point),
        _QPointF(receiver.mapToGlobal(point.toPoint() if isinstance(point, _QPointF) else point)),
        button,
        buttons,
        mods,
    )
    QtWidgets.QApplication.sendEvent(_quick.as_qobject(receiver), event)


def _move_pointer(
    receiver: QuickWidgetLike | QuickWindowLike, point: QtCore.QPoint | QtCore.QPointF
) -> None:
    """Move the pointer with no button held (hover): ``QTest.mouseMove`` or a plain move event."""
    test = qtest()

    if test is None:
        _send_mouse(
            receiver,
            _QEvent.Type.MouseMove,
            point,
            _Qt.MouseButton.NoButton,
            _Qt.MouseButton.NoButton,
            _Qt.KeyboardModifier.NoModifier,
        )

        return

    test.QTest.mouseMove(receiver, point)


def _mouse_without_qtest(
    fn: str,
    receiver: QuickWidgetLike | QuickWindowLike,
    button: QtCore.Qt.MouseButton,
    mods: QtCore.Qt.KeyboardModifier,
    point: QtCore.QPoint,
) -> None:
    """``QTest.mousePress/Release/Click/DClick`` rebuilt from plain events (no QtTest)."""
    none = _Qt.MouseButton.NoButton
    press, release = _QEvent.Type.MouseButtonPress, _QEvent.Type.MouseButtonRelease

    if fn == "mousePress":
        _send_mouse(receiver, press, point, button, button, mods)
    elif fn == "mouseRelease":
        _send_mouse(receiver, release, point, button, none, mods)
    elif fn in ("mouseClick", "mouseDClick"):
        _send_mouse(receiver, press, point, button, button, mods)
        _send_mouse(receiver, release, point, button, none, mods)

        if fn == "mouseDClick":
            # Qt's own platform layer sends the second press followed by the double-click event
            # (Qt Quick ignores a double-click event that no press precedes), then the release.
            _send_mouse(receiver, press, point, button, button, mods)
            _send_mouse(receiver, _QEvent.Type.MouseButtonDblClick, point, button, button, mods)
            _send_mouse(receiver, release, point, button, none, mods)
    else:
        raise ValueError(f"Unknown mouse call {fn!r}")


def pump(ms: int = 0) -> None:
    end = time.monotonic() + ms / 1000.0

    while True:
        QtWidgets.QApplication.processEvents()

        if time.monotonic() >= end:
            return

        QtCore.QThread.msleep(1)


def wait_until(predicate: Callable[[], object], timeout_ms: int, what: str) -> None:
    """Pump events until ``predicate()`` is true; raise ``TimeoutError`` naming ``what``."""
    deadline = time.monotonic() + timeout_ms / 1000.0

    while not predicate():
        if time.monotonic() > deadline:
            raise TimeoutError(f"Timed out after {timeout_ms}ms waiting for {what}")

        QtWidgets.QApplication.processEvents()
        QtCore.QThread.msleep(5)


def _is_ancestor(maybe_ancestor: QuickItemLike, item: QuickItemLike) -> bool:
    current: QuickItemLike | None = item

    while current is not None:
        if current is maybe_ancestor:
            return True

        current = _quick.parent_item(current)

    return False


def _sorted_children(item: QuickItemLike) -> list[QuickItemLike]:
    children = _quick.child_items(item)
    order = {id(c): i for i, c in enumerate(children)}

    return sorted(children, key=lambda c: (c.z(), order[id(c)]))


def _has_pointer_handler(item: QuickItemLike) -> bool:
    """True when an enabled ``TapHandler``/``PointerHandler`` is attached to ``item``."""
    if not _quick.is_alive(item):
        # children() on a destroyed item is a native access violation (QTMCP-010).
        _log.debug("pointer-handler scan skipped: '%s' was deleted", type(item).__name__)

        return False

    for child in item.children():
        if not _quick.is_alive(child):
            continue  # a stale wrapper PySide handed back for a QObject child

        if "PointerHandler" in _quick.type_chain(child) and child.property("enabled") is not False:
            return True

    return False


def _takes_pointer_input(item: QuickItemLike) -> bool:
    """A MouseArea-style item (accepts buttons) or an item with a pointer handler."""
    return item.acceptedMouseButtons() != _Qt.MouseButton.NoButton or _has_pointer_handler(item)


def _receivers(item: QuickItemLike, scene_pt: QtCore.QPointF, out: list[QuickItemLike]) -> None:
    """Items under ``scene_pt`` that accept mouse buttons, topmost first.

    Iterative (children topmost first, then the item itself), because a QML tree can nest
    thousands of levels. A frame is ``(item, expanded)``: an item is expanded into its children
    once, and emitted when it comes up again.
    """
    stack: list[tuple[QuickItemLike, bool]] = [(item, False)]

    while stack:
        current, expanded = stack.pop()

        if expanded:
            if _accepts_at(current, scene_pt):
                out.append(current)

            continue

        if not _quick.is_alive(current):
            _log.debug("hit scan skipped: a '%s' was deleted mid-walk", type(current).__name__)

            continue

        if not current.isVisible() or current.opacity() <= 0:
            continue

        if current.clip() and not current.contains(current.mapFromScene(scene_pt)):
            continue

        stack.append((current, True))
        # Popped last-first, so push in ascending order to visit the topmost child first.
        stack.extend((child, False) for child in _sorted_children(current))


def _accepts_at(item: QuickItemLike, scene_pt: QtCore.QPointF) -> bool:
    """True when ``item`` takes pointer input at ``scene_pt`` and no closed overlay hides it."""
    if not _takes_pointer_input(item) or not item.contains(item.mapFromScene(scene_pt)):
        return False

    return "Overlay" not in _quick.type_chain(item) or _overlay_blocks(item)


def _overlay_blocks(overlay: QuickItemLike) -> bool:
    for child in _quick.child_items(overlay):
        popup = _quick.popup_object(child)

        if popup is not None and child.isVisible() and popup.property("modal"):
            return True

    return False


def describe_item(registry: RefRegistry | None, item: QuickItemLike) -> TargetInfo:
    info: TargetInfo = {
        "class": _quick.qml_type(item),
        "object_name": item.objectName(),
    }

    # An empty registry is falsy (it has __len__) but is still a registry.
    if registry is not None:  # colint: ignore[API-006]
        info["ref"] = registry.register(item)

    text = item.property("text")

    if isinstance(text, str) and text:
        info["text"] = redact_text(item, text)[:80]

    return info


def _problems(report: ActionabilityReport) -> list[str]:
    """The ``problems`` of an ``actionability`` report."""
    return report["problems"]


def actionability(
    registry: RefRegistry | None, item: QuickItemLike, scene_pt: QtCore.QPointF
) -> ActionabilityReport:
    """Why a click on ``item`` at ``scene_pt`` would (not) reach it."""
    problems: list[str] = []
    window = _quick.window_of(item)

    if window is None:
        problems.append("not attached to a window")

        return {"actionable": False, "problems": problems}

    if not item.isVisible():
        problems.append("not visible")

    if not _quick.is_shown(window):
        problems.append("window is not visible (closed or hidden)")

    if not item.isEnabled():
        problems.append("disabled")

    if _quick.effective_opacity(item) <= 0.0:
        problems.append("fully transparent (opacity 0)")

    if item.width() <= 0 or item.height() <= 0:
        problems.append("zero size")

    if not (0 <= scene_pt.x() < window.width() and 0 <= scene_pt.y() < window.height()):
        problems.append("point is outside the window")

    touched: list[object] = [window]  # temporaries PySide must not free yet, see RefRegistry.hold
    current = _quick.parent_item(item)

    while current is not None:
        touched.append(current)

        if current.clip() and not current.contains(current.mapFromScene(scene_pt)):
            problems.append(f"clipped by {_quick.qml_type(current)} {current.objectName()!r}")

            break

        current = _quick.parent_item(current)

    covered_by: TargetInfo | None = None

    if not problems:
        hits: list[QuickItemLike] = []
        _receivers(window.contentItem(), scene_pt, hits)
        # The hit wrappers, not the throwaway list: holding the list pinned one per call.
        touched.extend(hits)
        top = hits[0] if hits else None

        if top is not None and not (_is_ancestor(top, item) or _is_ancestor(item, top)):
            problems.append(f"covered by {_quick.qml_type(top)} {top.objectName()!r}")
            covered_by = describe_item(registry, top)

    # An empty registry is falsy (it has __len__) but is still a registry.
    if registry is not None:  # colint: ignore[API-006]
        registry.hold(*touched)

    result: ActionabilityReport = {"actionable": not problems, "problems": problems}

    if covered_by:
        result["covered_by"] = covered_by

    return result


def _window_point(position: Sequence[float] | None, window: QuickWindowLike) -> QtCore.QPointF:
    """Return the requested point, or the middle of the window."""
    x, y = (position or [window.width() / 2, window.height() / 2])[:2]

    return _QPointF(float(x), float(y))


def _wheel_angle(WHEEL_NOTCH: int, dx: int, dy: int) -> QtCore.QPoint:
    """Convert scroll directions into a wheel angle delta."""
    sx = (1 if dx > 0 else -1) if dx else 0
    sy = (1 if dy > 0 else -1) if dy else 0

    return _QPoint(-sx * WHEEL_NOTCH, -sy * WHEEL_NOTCH)


def _require_enabled_name(item: QuickItemLike) -> str:
    """Describe the item, rejecting a disabled one."""
    name = f"{_quick.qml_type(item)} {item.objectName()!r}"

    if not item.isEnabled():
        raise ValueError(f"{name} is disabled and cannot receive keys")

    return name


def _require_focus_item(window: QuickWindowLike | QuickItemLike) -> QuickItemLike:
    """Return the item that receives input-method text."""
    focus = window.activeFocusItem() if _quick.is_quick_window(window) else window

    if focus is None:
        raise ValueError("No active-focus item to receive the input-method text")

    return focus


def _commit_text(text: str, window: QuickWindowLike | QuickItemLike) -> None:
    """Send the text to the focused item as an input-method commit."""
    focus = _require_focus_item(window)

    event = QtGui.QInputMethodEvent()
    event.setCommitString(text)
    QtWidgets.QApplication.sendEvent(_quick.as_qobject(focus), event)


def _require_visible_name(item: QuickItemLike) -> str:
    """Describe the item, rejecting a disabled or hidden one."""
    name = _require_enabled_name(item)

    if not item.isVisible():
        raise ValueError(f"{name} is not visible and cannot receive keys")

    return name
