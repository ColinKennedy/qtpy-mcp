"""Mouse input: click variants, press/release, move, hover, wheel, context menu.

Two pointers share one interface: :class:`QtPointer` sends synthesized Qt events straight to
a widget (deterministic, works offscreen); :class:`OsPointer` drives the real cursor through
:mod:`qtpy_mcp.probe.os_input`. ``input_mode`` picks one; the default is ``"qt"``.
"""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from qtpy_mcp.probe import _os_pointer_guard, os_input
from qtpy_mcp.probe._qt import (
    QtCore,
    QtGui,
    QtWidgets,
    active_popup_widget,
    running_app,
    scoped,
)
from qtpy_mcp.probe._quick_input import QuickInput
from qtpy_mcp.probe._targets import (
    Target,
    check_mode,
    describe,
    pump,
    resolve_target,
    resolve_widget,
    run_steps,
)
from qtpy_mcp.probe.interactor import BUTTON_MAP, MODIFIER_MAP, parse_modifiers
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.reply_types import (
    FlickValues,
    InputReply,
    MenuOutcome,
)

logger = logging.getLogger(__name__)

_QEvent = scoped(QtCore.QEvent)
_Qt = scoped(QtCore.Qt)
_QPoint = QtCore.QPoint
_QPointF = QtCore.QPointF
_QTimer = QtCore.QTimer
_QApplication = QtWidgets.QApplication
_QMenu = QtWidgets.QMenu
_QAbstractScrollArea = QtWidgets.QAbstractScrollArea
_QScrollArea = QtWidgets.QScrollArea
_QMouseEvent = QtGui.QMouseEvent
_QKeyEvent = QtGui.QKeyEvent

_MOUSE_ACTIONS = (
    "click",
    "double_click",
    "triple_click",
    "press",
    "release",
    "move",
    "hover",
    "context_menu",
)
WHEEL_NOTCH = 120
# One wheel event is sent per notch, so ``dy=10**9`` would keep the GUI thread busy for days.
_MAX_WHEEL_NOTCHES = 5000


_OS_STEP_DELAY_S = 0.015

logger = logging.getLogger(__name__)


class Pointer(Protocol):
    """What :class:`QtPointer` and :class:`OsPointer` both do."""

    def move(self, global_pt: QtCore.QPoint) -> None:
        """Move the pointer with a button possibly held."""

    def hover(self, global_pt: QtCore.QPoint) -> None:
        """Move the pointer with no button held."""

    def press(self, global_pt: QtCore.QPoint, button: str) -> None:
        """Press a mouse button."""

    def release(self, global_pt: QtCore.QPoint, button: str) -> None:
        """Release a mouse button."""

    def double(self, global_pt: QtCore.QPoint, button: str) -> None:
        """Double-click a mouse button."""

    def modifiers_down(self, names: list[str]) -> None:
        """Hold the named modifier keys down."""

    def modifiers_up(self, names: list[str]) -> None:
        """Release the named modifier keys."""

    def wait(self) -> None:
        """Wait for the application to take in the last event."""


@dataclass
class _MenuState:
    """Progress of a popup-menu interaction that runs from timers."""

    done: bool = False
    error: Exception | None = None
    last: QtWidgets.QMenu | None = None


class _QtPointer:
    """Synthesized pointer: events go to the grabbing widget with global coordinates."""

    def __init__(self, widget: QtWidgets.QWidget, modifiers: QtCore.Qt.KeyboardModifier) -> None:
        self.widget = widget
        self.mods = modifiers
        self.held: list[str] = []

    def _buttons(self) -> QtCore.Qt.MouseButton:
        result = _Qt.MouseButton.NoButton

        for name in self.held:
            result = result | BUTTON_MAP[name]

        return result

    def _send(
        self, kind: QtCore.QEvent.Type, global_pt: QtCore.QPoint, button: QtCore.Qt.MouseButton
    ) -> None:
        local = self.widget.mapFromGlobal(global_pt)
        event = _QMouseEvent(
            kind, _QPointF(local), _QPointF(global_pt), button, self._buttons(), self.mods
        )
        _QApplication.sendEvent(self.widget, event)

    def move(self, global_pt: QtCore.QPoint) -> None:
        self._send(_QEvent.Type.MouseMove, global_pt, _Qt.MouseButton.NoButton)

    def press(self, global_pt: QtCore.QPoint, button: str) -> None:
        if button not in self.held:
            self.held.append(button)

        self._send(_QEvent.Type.MouseButtonPress, global_pt, BUTTON_MAP[button])

    def release(self, global_pt: QtCore.QPoint, button: str) -> None:
        if button in self.held:
            self.held.remove(button)

        self._send(_QEvent.Type.MouseButtonRelease, global_pt, BUTTON_MAP[button])

    def double(self, global_pt: QtCore.QPoint, button: str) -> None:
        """The press that Qt reports as ``MouseButtonDblClick`` (after a click)."""
        if button not in self.held:
            self.held.append(button)

        self._send(_QEvent.Type.MouseButtonDblClick, global_pt, BUTTON_MAP[button])

    def hover(self, global_pt: QtCore.QPoint) -> None:
        local = self.widget.mapFromGlobal(global_pt)

        try:
            enter = QtGui.QEnterEvent(_QPointF(local), _QPointF(local), _QPointF(global_pt))
            _QApplication.sendEvent(self.widget, enter)
        except (TypeError, AttributeError):
            # NOTE: this binding lacks that event signature; carry on without it.
            pass

        self.move(global_pt)

    def modifiers_down(self, names: list[str]) -> None:
        return

    def modifiers_up(self, names: list[str]) -> None:
        return

    def wait(self) -> None:
        return


class OsPointer:
    """Real pointer: moves the actual cursor and presses real buttons."""

    def __init__(self, backend: os_input.OsBackend) -> None:
        """Drive the operating system pointer through the backend."""
        self.backend = backend
        self.held: list[str] = []

    def _settle(self) -> None:
        os_input.pause(_OS_STEP_DELAY_S)

    def move(self, global_pt: QtCore.QPoint) -> None:
        """Move the system cursor and let the event arrive."""
        self.backend.move(global_pt.x(), global_pt.y())
        self._settle()
        self._verify_cursor(global_pt)

    def _verify_cursor(self, global_pt: QtCore.QPoint) -> None:
        """Read the real cursor back; if the move did not take, retry once and log either way.

        ``SetCursorPos`` can return success without the cursor landing (another process
        repositioning it, DPI virtualisation). A press at the wrong point would otherwise
        report success without applying the click (QTMCP-001).
        """
        want = (global_pt.x(), global_pt.y())
        actual = self.backend.cursor_pos()

        if actual is None or actual == want:
            return

        logger.warning("OS cursor at '%s' after move to '%s'; retrying once", actual, want)
        self.backend.move(*want)
        self._settle()
        actual = self.backend.cursor_pos()

        if actual != want:
            logger.warning("OS cursor still at '%s' after retry (wanted '%s')", actual, want)

    def hover(self, global_pt: QtCore.QPoint) -> None:
        """Hover, which for the system cursor is a plain move."""
        self.move(global_pt)

    def press(self, global_pt: QtCore.QPoint, button: str) -> None:
        """Press a system button and remember that it is held."""
        self.backend.button(button, True)
        self.held.append(button)
        self._settle()

    def release(self, global_pt: QtCore.QPoint, button: str) -> None:
        """Release a system button."""
        self.backend.button(button, False)

        if button in self.held:
            self.held.remove(button)

        self._settle()

    def double(self, global_pt: QtCore.QPoint, button: str) -> None:
        """Press and release the button twice."""
        self.press(global_pt, button)

    def modifiers_down(self, names: list[str]) -> None:
        """Press the named modifier keys."""
        for name in names:
            self.backend.key(name, True)

    def modifiers_up(self, names: list[str]) -> None:
        """Release the named modifier keys in reverse order."""
        for name in reversed(names):
            self.backend.key(name, False)

    def wait(self) -> None:
        """Give the application time to process system events."""
        self._settle()


class MouseInput:
    """``mouse`` and ``scroll`` RPC methods."""

    def __init__(self, registry: RefRegistry) -> None:
        """Target refs from the given registry."""
        self._registry = registry
        self._quick = QuickInput(registry)
        self._pointer: Pointer | None = None  # held-button state across calls
        self._hovered: QtWidgets.QWidget | None = None

    # ----------------------------------------------------------------- mouse
    def cancel_quick_presses(self) -> None:
        """Release Quick presses that are still held."""
        self._quick.cancel_presses()

    def mouse(
        self,
        ref: str,
        action: str = "click",
        button: str = "left",
        modifiers: list[str] | None = None,
        position: list[int] | None = None,
        row: int | None = None,
        text: str | None = None,
        tab: int | str | None = None,
        input_mode: str = "qt",
        choose: str | None = None,
        timeout_ms: int = 3000,
        force: bool = False,
    ) -> InputReply:
        """One mouse action on a widget, QQuickItem, row/delegate, tab or point.

        For Qt Quick targets the event goes to the owning QQuickWindow at the item's scene
        position after an actionability check (visible, enabled, opaque, on-screen, not covered
        by another item); ``force=True`` skips the check. ``position`` is item-local.
        """
        if action not in _MOUSE_ACTIONS:
            raise ValueError(f"action must be one of {_MOUSE_ACTIONS}, got {action!r}")

        if button not in BUTTON_MAP:
            raise ValueError(f"button must be one of {sorted(BUTTON_MAP)}, got {button!r}")

        mods = modifier_names(modifiers)

        if self._quick.wants(ref):
            check_mode(input_mode)

            return self._quick.mouse(
                ref, action, button, modifiers, position, row, text, tab, force, choose,
                timeout_ms, input_mode,
            )  # fmt: skip

        widget = resolve_widget(self._registry, ref)
        target = resolve_target(widget, position=position, row=row, text=text, tab=tab)
        gpt = target.global_point

        if input_mode == "os" and action != "release":
            # Real clicks land on whatever is on top at the screen point: check it is the target.
            _os_pointer_guard.require_pointer_target(_os_pointer_guard.owner_of(widget), gpt, ref)

        held = self._pointer

        if action in ("release", "move") and held is not None and input_mode == "qt":
            pointer = held  # the widget that got the press keeps the grab
        else:
            pointer = make_pointer(input_mode, target.widget, modifiers)

        result: InputReply = {"ok": True, "action": action, "input_mode": input_mode}

        if action == "context_menu":
            outcome = self._context_menu(pointer, target, mods, choose, timeout_ms)

            if "pending" in outcome:
                result["pending"] = outcome["pending"]

            if "note" in outcome:
                result["note"] = outcome["note"]

            if "chose" in outcome:
                result["chose"] = outcome["chose"]
        else:
            pointer.modifiers_down(mods)

            try:
                self._perform(pointer, action, target, gpt, button)
            finally:
                pointer.modifiers_up(mods)

            pump(0)

        if action == "press" and input_mode == "qt":
            self._pointer = pointer
        elif action == "release":
            self._pointer = None

        described = describe(self._registry, target.widget)
        described["point"] = [target.point.x(), target.point.y()]
        described["global"] = [gpt.x(), gpt.y()]
        result["target"] = described

        return result

    def _perform(
        self, pointer: Pointer, action: str, target: Target, gpt: QtCore.QPoint, button: str
    ) -> None:
        if action == "click":
            if isinstance(pointer, OsPointer):
                pointer.move(gpt)

            pointer.press(gpt, button)
            pointer.release(gpt, button)
        elif action in ("double_click", "triple_click"):
            clicks = 2 if action == "double_click" else 3

            if isinstance(pointer, OsPointer):
                pointer.move(gpt)

                for _ in range(clicks):
                    pointer.press(gpt, button)
                    pointer.release(gpt, button)

                return

            pointer.press(gpt, button)
            pointer.release(gpt, button)
            pointer.double(gpt, button)
            pointer.release(gpt, button)

            if clicks == 3:
                # Qt has no triple-click event: text widgets treat a press right after a
                # double-click as the third click.
                pointer.press(gpt, button)
                pointer.release(gpt, button)
        elif action == "press":
            if isinstance(pointer, OsPointer):
                pointer.move(gpt)

            pointer.press(gpt, button)
        elif action == "release":
            pointer.release(gpt, button)
        elif action == "move":
            pointer.move(gpt)
        elif action == "hover":
            previous = self._hovered

            if previous is not None and previous is not target.widget:
                self._leave(previous)

            pointer.hover(gpt)
            self._hovered = target.widget

    @staticmethod
    def _leave(widget: QtWidgets.QWidget) -> None:
        try:
            _QApplication.sendEvent(widget, QtCore.QEvent(_QEvent.Type.Leave))
        except RuntimeError:
            return  # the widget was deleted since the last hover

    # --------------------------------------------------------- context menu
    def _context_menu(
        self, pointer: Pointer, target: Target, mods: list[str], choose: str | None, timeout_ms: int
    ) -> MenuOutcome:
        gpt = target.global_point

        if isinstance(pointer, OsPointer):
            pointer.move(gpt)
            pointer.press(gpt, "right")
            pointer.release(gpt, "right")

            return self._choose_after(None, choose, timeout_ms)

        widget = target.widget
        reason = scoped(QtGui.QContextMenuEvent).Reason.Mouse
        state = _MenuState()

        def send() -> None:
            try:
                pointer.press(gpt, "right")
                pointer.release(gpt, "right")
                event = QtGui.QContextMenuEvent(reason, target.point, gpt, parse_modifiers(mods))
                _QApplication.sendEvent(widget, event)
            except Exception as exc:
                logger.debug("context-menu send failed", exc_info=True)
                state.error = exc
            finally:
                state.done = True

        # menu.exec() blocks inside the event: run it from a timer so this call can still
        # pick the entry (below) or return while the menu is open.
        _QTimer.singleShot(0, send)

        if not choose:
            return {
                "pending": True,
                "note": "Menu opens on the next event-loop turn; use "
                "qt_active_popup / qt_menu_items, or pass choose='A > B'.",
            }

        info = self._choose_after(state, choose, timeout_ms)

        if state.error is not None:
            raise state.error

        return info

    def _choose_after(
        self, state: _MenuState | None, choose: str | None, timeout_ms: int
    ) -> MenuOutcome:
        """Wait for a popup menu and pick ``choose`` ("File > Export > PNG") in it."""
        if not choose:
            return {}

        path = [part.strip() for part in choose.split(">") if part.strip()]
        deadline = time.monotonic() + timeout_ms / 1000.0
        picked: list[str] = []
        poll = _MenuState()

        def popup() -> QtWidgets.QMenu | None:
            widget = active_popup_widget(running_app())

            return widget if isinstance(widget, _QMenu) else None

        def key(menu: QtWidgets.QMenu, key_code: QtCore.Qt.Key) -> None:
            no_mod = _Qt.KeyboardModifier.NoModifier

            for kind in (_QEvent.Type.KeyPress, _QEvent.Type.KeyRelease):
                _QApplication.sendEvent(menu, _QKeyEvent(kind, key_code, no_mod, ""))

        def close_all() -> None:
            # A menu.exec() further up the stack only returns once its popups are closed.
            for _ in range(8):
                menu = popup()

                if menu is None:
                    return

                menu.close()
                _QApplication.processEvents()

        def poll_step() -> None:
            # Callback run by Qt, which cannot check first.
            if poll.error is not None or len(picked) >= len(path):  # colint: ignore[API-001]
                return

            if time.monotonic() > deadline:
                poll.error = TimeoutError(
                    f"Menu entry {path[len(picked)]!r} did not appear within {timeout_ms}ms"
                )
                close_all()

                return

            menu = popup()

            if menu is None or menu is poll.last:
                _QTimer.singleShot(20, poll_step)

                return

            wanted = path[len(picked)]
            match = [a for a in menu.actions() if _clean(a.text()) == _clean(wanted)]

            if not match:
                names = [a.text() for a in menu.actions() if not a.isSeparator()]
                poll.error = ValueError(f"No menu entry {wanted!r}. Available: {names}")
                close_all()

                return

            poll.last = menu
            menu.setActiveAction(match[0])
            picked.append(match[0].text())

            if len(picked) == len(path):
                key(menu, _Qt.Key.Key_Return)
            else:
                key(menu, _Qt.Key.Key_Right)
                _QTimer.singleShot(20, poll_step)

        _QTimer.singleShot(0, poll_step)

        while len(picked) < len(path) and poll.error is None:
            if time.monotonic() > deadline + 0.5:
                poll.error = TimeoutError("Timed out choosing a menu entry")

                break

            _QApplication.processEvents()
            QtCore.QThread.msleep(2)

        if state:
            while not state.done and time.monotonic() < deadline + 1.0:
                _QApplication.processEvents()
                QtCore.QThread.msleep(2)

        if poll.error is not None:
            close_all()

            raise poll.error

        pump(0)

        return {"chose": picked}

    # ---------------------------------------------------------------- scroll
    def scroll(
        self,
        ref: str,
        dx: int = 0,
        dy: int = 0,
        to: str | None = None,
        into_view: bool = False,
        position: list[int] | None = None,
        row: int | None = None,
        text: str | None = None,
        modifiers: list[str] | None = None,
        input_mode: str = "qt",
    ) -> InputReply:
        """Wheel scroll by notches (dy>0 down, dx>0 right), scroll to an end, or into view."""
        check_mode(input_mode)
        _check_notches(dx, dy)

        if self._quick.wants(ref):
            return self._quick.scroll(
                ref, dx, dy, to, into_view, position, row, text, modifiers, input_mode
            )

        widget = resolve_widget(self._registry, ref)
        area = _scroll_area_of(widget)
        before = self._scroll_values(area)

        # An empty string is a value of its own here, not the same as None.
        if to is not None:  # colint: ignore[API-006]
            if to not in ("top", "bottom", "left", "right", "start", "end"):
                raise ValueError("to must be one of top, bottom, left, right, start, end")

            if area is None:
                raise ValueError(f"{type(widget).__name__} is not inside a scroll area")

            bar = (
                area.horizontalScrollBar() if to in ("left", "right") else area.verticalScrollBar()
            )
            bar.setValue(bar.minimum() if to in ("top", "left", "start") else bar.maximum())
            pump(0)
        elif into_view:
            self._scroll_into_view(widget, row, text)
        else:
            target = resolve_target(widget, position=position, row=row, text=text)
            self._wheel(target, dx, dy, modifiers, input_mode, ref)

        after = self._scroll_values(area)

        return {
            "ok": True,
            "input_mode": input_mode,
            "before": before,
            "after": after,
            "scrolled": before != after,
        }

    @staticmethod
    def _scroll_values(area: QtWidgets.QAbstractScrollArea | None) -> FlickValues | None:
        if not area:
            return None

        h, v = area.horizontalScrollBar(), area.verticalScrollBar()

        return {
            "x": h.value(),
            "y": v.value(),
            "max_x": h.maximum(),
            "max_y": v.maximum(),
        }

    def _scroll_into_view(
        self, widget: QtWidgets.QWidget, row: int | None, text: str | None
    ) -> None:
        # Zero, False and empty values differ from None here.
        if row is not None or text is not None:  # colint: ignore[API-006]
            resolve_target(widget, row=row, text=text)  # scrolls the item into view

            return

        current = widget.parentWidget()

        while current is not None:
            if isinstance(current, _QScrollArea):
                current.ensureWidgetVisible(widget)
                pump(0)

                return

            current = current.parentWidget()

        raise ValueError("Widget is not inside a QScrollArea (pass row= or text= for item views)")

    def _wheel(
        self,
        target: Target,
        dx: int,
        dy: int,
        modifiers: list[str] | None,
        input_mode: str,
        ref: str,
    ) -> None:
        if not dx and not dy:
            raise ValueError("Give dx/dy (notches), to=, or into_view=true")

        if input_mode == "os":
            gpt = target.global_point
            _os_pointer_guard.require_pointer_target(
                _os_pointer_guard.owner_of(target.widget), gpt, ref
            )
            backend = os_input.get_backend()
            backend.move(target.global_point.x(), target.global_point.y())
            os_input.pause(_OS_STEP_DELAY_S)
            backend.wheel(int(dx), int(dy))
            os_input.pause(_OS_STEP_DELAY_S * 4)

            return

        mods = parse_modifiers(modifiers)
        gpt = target.global_point
        notches = max(abs(int(dx)), abs(int(dy)))
        step_x = (1 if dx > 0 else -1) if dx else 0
        step_y = (1 if dy > 0 else -1) if dy else 0
        steps = [
            _wheel_step(target.widget, target.point, gpt, step_x, step_y, mods)
            for _ in range(notches)
        ]
        run_steps(steps, interval_ms=0)


def _check_notches(dx: float, dy: float) -> None:
    """Raise ``ValueError`` for a non-finite or absurd scroll amount."""
    for name, value in (("dx", dx), ("dy", dy)):
        if not math.isfinite(value) or abs(value) > _MAX_WHEEL_NOTCHES:
            raise ValueError(f"{name} must be a number of notches within +/-{_MAX_WHEEL_NOTCHES}")


def make_pointer(
    input_mode: str, widget: QtWidgets.QWidget, modifiers: list[str] | None
) -> Pointer:
    """Return the pointer for the requested input mode."""
    check_mode(input_mode)

    if input_mode == "os":
        return OsPointer(os_input.get_backend())

    return _QtPointer(widget, parse_modifiers(modifiers))


def modifier_names(modifiers: list[str] | None) -> list[str]:
    """Lower-case the modifier names, rejecting unknown ones."""
    names = [m.lower() for m in modifiers or []]
    unknown = [m for m in names if m not in MODIFIER_MAP]

    if unknown:
        raise ValueError(f"Unknown modifiers {unknown}; use shift, ctrl, alt, meta")

    return names


def _clean(text: str) -> str:
    return text.replace("&", "").replace("...", "").replace("…", "").strip().lower()


def _scroll_area_of(widget: QtWidgets.QWidget) -> QtWidgets.QAbstractScrollArea | None:
    """The nearest QAbstractScrollArea at or above ``widget`` (a viewport counts)."""
    current: QtWidgets.QWidget | None = widget

    while current is not None:
        if isinstance(current, _QAbstractScrollArea):
            return current

        current = current.parentWidget()

    return None


def _wheel_step(
    widget: QtWidgets.QWidget,
    local: QtCore.QPoint,
    gpt: QtCore.QPoint,
    sx: int,
    sy: int,
    mods: QtCore.Qt.KeyboardModifier,
) -> Callable[[], None]:
    def send() -> None:
        # Wheel angle: positive = away from the user (scroll up/left); we expose "down/right".
        angle = _QPoint(-sx * WHEEL_NOTCH, -sy * WHEEL_NOTCH)
        event = make_wheel_event(_QPointF(local), _QPointF(gpt), angle, mods)
        _QApplication.sendEvent(widget, event)

    return send


def make_wheel_event(
    local: QtCore.QPointF,
    gpt: QtCore.QPointF,
    angle: QtCore.QPoint,
    mods: QtCore.Qt.KeyboardModifier,
) -> QtGui.QWheelEvent:
    """Build a wheel event at a position."""
    no_button = _Qt.MouseButton.NoButton

    try:  # Qt 6 / PySide6 / PyQt6
        phase = _Qt.ScrollPhase.NoScrollPhase

        return QtGui.QWheelEvent(local, gpt, _QPoint(), angle, no_button, mods, phase, False)
    except (TypeError, AttributeError):
        # NOTE: this binding lacks that event signature; carry on without it.
        pass

    orientation = _Qt.Orientation.Horizontal if angle.x() else _Qt.Orientation.Vertical
    delta = angle.x() or angle.y()
    legacy: QtGui.QWheelEvent = QtGui.QWheelEvent(  # type: ignore[call-overload]
        local, gpt, _QPoint(), angle, delta, orientation, no_button, mods
    )

    return legacy
