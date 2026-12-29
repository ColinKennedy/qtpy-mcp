"""Reliability: auto-wait before actions, ``qt_expect`` assertions, and richer waits.

Three independent pieces, all used only through the probe's dispatch (see
``qtpy_mcp.probe.__init__``):

- :class:`AutoWaiter` — before an input/action RPC method runs, waits for its target
  widget to be visible, enabled and positionally stable, with a per-call timeout. On
  timeout it raises :class:`AutoWaitTimeout` with a readable message and a screenshot
  embedded as a data URI (the only channel available: probe errors are plain text).
- :class:`Expectations` — ``qt_expect``: one-shot or retrying assertions (text, enabled,
  checked, visible, focused, count, geometry, property, model data) with a readable diff
  on mismatch.
- :class:`Waiter` — ``qt_wait_until``: higher-level waits (window/dialog appears or
  closes, busy cursor ends, animation finished, event loop idle, signal emitted).

Geometry uses a small ``window_rect`` helper (duplicated from ``qtpy_mcp.probe.spatial``,
see that function's docstring below, pending PR1 merging); locators are the existing refs
and ``qt_find_widget(relation=...)`` — nothing spatial is reinvented here.

Runs inside the target app: standard library + Qt.py only.
"""

from __future__ import annotations

import contextlib
import logging
import time
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING

from qtpy_mcp.json_types import JSON, JsonObject, opt_int, to_int
from qtpy_mcp.probe import _quick, _quick_widgets
from qtpy_mcp.probe._qt import (
    QtCore,
    QtWidgets,
    focus_widget,
    running_app,
    scoped,
    top_level_widgets,
)
from qtpy_mcp.probe._quick_protocols import SceneObject
from qtpy_mcp.probe.redaction import REDACTED, is_secret, redact_text
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.screenshotter import Screenshotter
from qtpy_mcp.reply_types import (
    ExpectReply,
    WaitUntilReply,
)

if TYPE_CHECKING:
    from qtpy_mcp.probe._quick_protocols import QuickItemLike


_log = logging.getLogger(__name__)

_QApplication = QtWidgets.QApplication
_QWidget = QtWidgets.QWidget
_QMenu = QtWidgets.QMenu
_QDialog = QtWidgets.QDialog
_QThread = QtCore.QThread

# ------------------------------------------------------------------- auto-wait

#: RPC methods that simulate a user acting on a widget: these get an automatic
#: visible/enabled/stable-position wait before they run. Methods that only read state,
#: or that deliberately bypass the UI (``set_property``, ``invoke_slot``), are excluded —
#: auto-waiting ``set_property`` on "enabled" would deadlock the common case of a slot
#: that itself flips a disabled widget enabled.
_ACTION_METHODS = frozenset(
    {
        "click",
        "type_text",
        "key_press",
        "trigger_action",
        "set_value",
        "container",
        "menu_path",
        "item_view",
        "dialog",
        "graphics",
        "mouse",
        "scroll",
        "drag",
        "drop",
        "keys",
        "focus",
    }
)

_DEFAULT_AUTO_WAIT_TIMEOUT_MS = 2000
_AUTO_WAIT_POLL_MS = 15
#: Consecutive identical-geometry polls required before a widget counts as "stable".
_AUTO_WAIT_STABLE_POLLS = 2
_AUTO_WAIT_SCREENSHOT_MAX_WIDTH = 480
_AUTO_WAIT_SCREENSHOT_MAX_HEIGHT = 360


# -------------------------------------------------------------------- qt_expect

_EXPECT_KINDS = (
    "text",
    "enabled",
    "checked",
    "visible",
    "focused",
    "count",
    "geometry",
    "property",
    "model_data",
    "actionable",
)
_EXPECT_MODES = ("equals", "contains")
_EXPECT_POLL_MS = 25


# -------------------------------------------------------------------- qt_wait_until

_WAIT_CONDITIONS = (
    "window_appears",
    "window_closes",
    "dialog_appears",
    "dialog_closes",
    "busy_cursor_ends",
    "animation_finished",
    "event_loop_idle",
    "signal_emitted",
)
_DEFAULT_WAIT_UNTIL_TIMEOUT_MS = 5000
_WAIT_UNTIL_POLL_MS = 25


class _AutoWaitTimeout(RuntimeError):
    """A widget did not become visible, enabled and positionally stable in time."""


class AutoWaiter:
    """Waits for a widget to be ready before an input/action RPC method runs."""

    def __init__(self, registry: RefRegistry, screenshotter: Screenshotter) -> None:
        """Resolve refs through the given registry."""
        self._registry = registry
        self._screenshotter = screenshotter

    def ensure_ready(self, method: str, params: JsonObject) -> None:
        """No-op unless ``method`` is an action with a resolvable widget target ref."""
        # Safe to call in any state is this function's contract.
        if method not in _ACTION_METHODS:  # colint: ignore[API-001]
            return

        widget = self._widget_for(params)

        if widget is None:
            return

        if method == "trigger_action" and isinstance(widget, _QMenu):
            # The handler runs directly and a menu that is not open is never visible, so
            # waiting for it would only time out (Maya's menus, a tool button's menu).
            return

        timeout_ms = opt_int(params, "wait_timeout_ms") or (
            0 if params.get("wait_timeout_ms") == 0 else _DEFAULT_AUTO_WAIT_TIMEOUT_MS
        )

        if timeout_ms <= 0:
            return

        app = running_app()

        if app is None:
            return

        deadline = time.monotonic() + timeout_ms / 1000.0
        stable_rect: tuple[int, int, int, int] | None = None
        stable_count = 0
        reason = "not ready"

        while True:
            try:
                visible = bool(widget.isVisible())
                enabled = bool(widget.isEnabled())

                if _quick.is_item(widget):
                    # Qt Quick: visible + enabled + effectively opaque, rect in scene coordinates.
                    visible = visible and _quick.effective_opacity(widget) > 0.0
                    # isVisible() stays true after the window is closed or hidden.
                    visible = visible and (widget.window() is None or _quick.is_shown(widget))
                    rect = _rounded_rect(widget)
                else:
                    rect = _window_rect(widget)
            except RuntimeError:
                return  # the widget died underneath us; let the real call report "not found"

            if visible and enabled:
                if rect == stable_rect:
                    stable_count += 1
                else:
                    stable_rect, stable_count = rect, 1

                if stable_count >= _AUTO_WAIT_STABLE_POLLS:
                    return

                reason = "position is still moving"
            else:
                stable_rect, stable_count = None, 0
                reason = "not visible" if not visible else "disabled"

            if time.monotonic() >= deadline:
                raise _AutoWaitTimeout(self._timeout_message(method, widget, reason, timeout_ms))

            app.processEvents()
            _QThread.msleep(_AUTO_WAIT_POLL_MS)
            app.processEvents()

    def _widget_for(self, params: JsonObject) -> SceneObject | None:
        for key in ("ref", "source", "target"):
            ref = _ref_from(params.get(key))

            if ref is None:
                continue

            obj = self._registry.resolve(ref)

            if isinstance(obj, _QWidget) or _quick.is_item(obj):
                return obj

        return None

    def _timeout_message(
        self, method: str, widget: SceneObject, reason: str, timeout_ms: int
    ) -> str:
        ref = self._registry.register(widget, prefix="w")
        cls = _quick.qml_type(widget) if _quick.is_item(widget) else type(widget).__name__
        name = widget.objectName()
        message = (
            f"Timed out after {timeout_ms}ms auto-waiting for {ref} ({cls} {name!r}) to be "
            f"ready for {method!r}: {reason}."
        )

        try:
            shot = self._screenshotter.screenshot(
                ref=ref,
                max_width=_AUTO_WAIT_SCREENSHOT_MAX_WIDTH,
                max_height=_AUTO_WAIT_SCREENSHOT_MAX_HEIGHT,
                format="jpeg",
                quality=60,
            )
        except (RuntimeError, ValueError, AttributeError) as exc:
            _log.debug("auto-wait failure screenshot unavailable for '%s': '%s'", ref, exc)

            return message

        return f"{message}\n\n![auto-wait failure](data:image/jpeg;base64,{shot['image']})"


class _ExpectationError(AssertionError):
    """Raised by :meth:`Expectations.expect`; the message is a readable diff."""


class Expectations:
    """``qt_expect``: assert widget state, with an optional retry window."""

    def __init__(self, registry: RefRegistry) -> None:
        """Resolve refs through the given registry."""
        self._registry = registry

    def expect(
        self,
        ref: str,
        kind: str,
        expected: object = None,
        mode: str = "equals",
        property_name: str | None = None,
        row: int | None = None,
        column: int = 0,
        tolerance: int = 0,
        timeout_ms: int = 0,
        negate: bool = False,
    ) -> ExpectReply:
        """Check ``kind`` on ``ref`` against ``expected``; retry until ``timeout_ms`` elapses."""
        if kind not in _EXPECT_KINDS:
            raise ValueError(f"kind must be one of {_EXPECT_KINDS}, got {kind!r}")

        if mode not in _EXPECT_MODES:
            raise ValueError(f"mode must be one of {_EXPECT_MODES}, got {mode!r}")

        guarded = self._registry.resolve(ref)

        if (
            guarded is not None
            and kind in ("text", "property")
            and expected not in (None, "")
            and is_secret(guarded)
        ):
            # A pass/fail answer is a guessing oracle ("contains" reveals it character by
            # character), so the value of a secret field can only be checked for emptiness.
            raise ValueError(
                "qt_expect cannot compare the text of a secret field (password / "
                "qtpy_mcp_secret). Use expected='' to check that it is empty."
            )

        app = running_app()
        deadline = time.monotonic() + max(0, timeout_ms) / 1000.0
        obj: object = None
        actual: object = None
        ok = False

        while True:
            obj = self._registry.resolve(ref)

            if obj is None:
                actual, ok = None, False
            else:
                actual, ok = _check_kind(
                    obj, kind, expected, mode, property_name, row, column, tolerance
                )

            if negate:
                ok = not ok

            if ok or time.monotonic() >= deadline:
                break

            if app is not None:
                app.processEvents()

            _QThread.msleep(_EXPECT_POLL_MS)

            if app is not None:
                app.processEvents()

        if obj is not None and kind in ("text", "property") and is_secret(obj):
            # The comparison above used the real value; only what is reported is hidden.
            actual = redact_text(obj, str(actual)) if actual else actual
            expected = REDACTED if expected else expected

        if ok:
            return {"ok": True, "ref": ref, "kind": kind, "actual": _quick.plain(actual)}

        raise _ExpectationError(
            _diff_message(
                ref, obj, kind, expected, actual, mode, negate, property_name, row, column
            )
        )


class _WaitTimeout(TimeoutError):
    """Raised by :meth:`Waiter.wait_until` when the condition never becomes true."""


class Waiter:
    """``qt_wait_until``: window/dialog appears or closes, busy cursor, animation, signal, idle."""

    def __init__(self, registry: RefRegistry) -> None:
        """Resolve refs through the given registry."""
        self._registry = registry

    def _visible_windows(self, *, dialogs_only: bool) -> list[object]:
        app = running_app()

        if app is None:
            return []

        out: list[object] = []

        for widget in top_level_widgets(app):
            if not widget.isWindow() or not widget.isVisible():
                continue

            if dialogs_only and not isinstance(widget, _QDialog):
                continue

            out.append(widget)

        # Qt Quick: top-level QQuickWindows and open QML Popup/Dialog objects.
        return out + _quick_widgets.windows_matching("", "", popups=dialogs_only)

    def wait_until(
        self,
        condition: str,
        timeout_ms: int = _DEFAULT_WAIT_UNTIL_TIMEOUT_MS,
        window_title: str = "",
        class_name: str = "",
        ref: str | None = None,
        signal_name: str | None = None,
        idle_ms: int = 100,
    ) -> WaitUntilReply:
        """Block until the condition holds or the timeout passes."""
        if condition not in _WAIT_CONDITIONS:
            raise ValueError(f"condition must be one of {_WAIT_CONDITIONS}, got {condition!r}")

        app = running_app()

        if app is None:
            raise ValueError("No QApplication running")

        start = time.monotonic()
        deadline = start + max(0, timeout_ms) / 1000.0

        if condition in ("window_appears", "dialog_appears"):
            dialogs_only = condition == "dialog_appears"

            while True:
                app.processEvents()
                hit = next(
                    (
                        w
                        for w in self._visible_windows(dialogs_only=dialogs_only)
                        if _matches_window(w, window_title, class_name)
                    ),
                    None,
                )

                if hit is not None:
                    return self._ok(start, ref=self._registry.register(hit, prefix="w"))

                if time.monotonic() >= deadline:
                    break

                _QThread.msleep(_WAIT_UNTIL_POLL_MS)

        elif condition in ("window_closes", "dialog_closes"):
            dialogs_only = condition == "dialog_closes"

            while True:
                app.processEvents()
                hit = next(
                    (
                        w
                        for w in self._visible_windows(dialogs_only=dialogs_only)
                        if _matches_window(w, window_title, class_name)
                    ),
                    None,
                )

                if hit is None:
                    return self._ok(start)

                if time.monotonic() >= deadline:
                    break

                _QThread.msleep(_WAIT_UNTIL_POLL_MS)

        elif condition == "busy_cursor_ends":
            while True:
                app.processEvents()

                if _QApplication.overrideCursor() is None:
                    return self._ok(start)

                if time.monotonic() >= deadline:
                    break

                _QThread.msleep(_WAIT_UNTIL_POLL_MS)

        elif condition == "animation_finished":
            if not ref:
                raise ValueError("ref is required for condition='animation_finished'")

            obj = self._registry.resolve_or_raise(ref)
            qobj = _quick.as_qobject(obj)

            if "AbstractAnimation" in _quick.type_chain(qobj) and not hasattr(obj, "state"):
                while True:
                    app.processEvents()

                    if not _quick_widgets.animation_running(qobj):
                        return self._ok(start)

                    if time.monotonic() >= deadline:
                        break

                    _QThread.msleep(_WAIT_UNTIL_POLL_MS)

                raise _WaitTimeout(
                    f"Timed out after {timeout_ms}ms waiting for condition={condition!r}"
                )

            state_fn = _require(obj, "state")
            stopped = scoped(QtCore.QAbstractAnimation).State.Stopped

            while True:
                app.processEvents()

                if state_fn() == stopped:
                    return self._ok(start)

                if time.monotonic() >= deadline:
                    break

                _QThread.msleep(_WAIT_UNTIL_POLL_MS)

        elif condition == "event_loop_idle":
            quiet_target = max(0, idle_ms) / 1000.0
            quiet_since = time.monotonic()
            has_pending = app.hasPendingEvents if hasattr(app, "hasPendingEvents") else None

            while True:
                app.processEvents()
                pending = bool(has_pending()) if callable(has_pending) else False
                now = time.monotonic()

                if pending:
                    quiet_since = now
                elif now - quiet_since >= quiet_target:
                    return self._ok(start)

                if now >= deadline:
                    break

                _QThread.msleep(5)

        elif condition == "signal_emitted":
            if not ref or not signal_name:
                raise ValueError("ref and signal_name are required for condition='signal_emitted'")

            obj = self._registry.resolve_or_raise(ref)
            signal = getattr(obj, signal_name) if hasattr(obj, signal_name) else None

            if signal is None and _quick.is_quick(obj):
                got = _quick_widgets.wait_signal(_quick.as_qobject(obj), signal_name, timeout_ms)

                if got is None:
                    raise _WaitTimeout(
                        f"Timed out after {timeout_ms}ms waiting for condition={condition!r}"
                    )

                return self._ok(start, args=got)

            if (
                signal is None
                or not hasattr(signal, "connect")
                or not hasattr(signal, "disconnect")
            ):
                raise ValueError(f"{type(obj).__name__} has no signal {signal_name!r}")

            fired: list[tuple[object, ...]] = []

            def _on(*args: object) -> None:
                fired.append(args)

            signal.connect(_on)

            try:
                while True:
                    app.processEvents()

                    if fired:
                        return self._ok(start, args=[repr(a) for a in fired[0]])

                    if time.monotonic() >= deadline:
                        break

                    _QThread.msleep(_WAIT_UNTIL_POLL_MS)
            finally:
                with contextlib.suppress(RuntimeError, TypeError):
                    signal.disconnect(_on)

        raise _WaitTimeout(f"Timed out after {timeout_ms}ms waiting for condition={condition!r}")

    @staticmethod
    def _ok(
        start: float, *, ref: str | None = None, args: Sequence[JSON] | None = None
    ) -> WaitUntilReply:
        elapsed = int((time.monotonic() - start) * 1000)
        reply: WaitUntilReply = {"ok": True, "elapsed_ms": elapsed}

        # An empty string is a value of its own here, not the same as None.
        if ref is not None:  # colint: ignore[API-006]
            reply["ref"] = ref

        # An empty container is a value of its own here, not the same as None.
        if args is not None:  # colint: ignore[API-006]
            reply["args"] = args

        return reply


def _window_rect(widget: QtWidgets.QWidget) -> tuple[int, int, int, int]:
    """Rect relative to the widget's top-level window's client area.

    Duplicated from ``qtpy_mcp.probe.spatial.window_rect`` (PR1, a separate branch not
    merged at the time this module was written) rather than creating a cross-branch
    import dependency that would block this PR from standing on its own. Dedupe once
    PR1 merges.
    """
    top = widget.mapTo(widget.window(), QtCore.QPoint(0, 0))

    return (top.x(), top.y(), widget.width(), widget.height())


def _ref_from(value: object) -> str | None:
    """A plain ref string, or the ``"ref"`` key of a target spec dict (as ``qt_drag`` takes)."""
    if isinstance(value, str):
        return value

    if isinstance(value, dict):
        ref = value.get("ref")

        return ref if isinstance(ref, str) else None

    return None


def _rounded_rect(widget: QuickItemLike) -> tuple[int, int, int, int]:
    """Return the item's rounded scene rectangle."""
    qx, qy, qw, qh = _quick.item_scene_rect(widget)
    fr = _quick.finite_round

    return (fr(qx), fr(qy), fr(qw), fr(qh))


def _require_method(attr: str, obj: object) -> Callable[[], object]:
    """Return a callable attribute of the object."""
    fn: Callable[[], object] | None = getattr(obj, attr) if hasattr(obj, attr) else None

    if not callable(fn):
        raise ValueError(f"{type(obj).__name__} has no {attr}()")

    return fn


def _require(obj: object, attr: str) -> Callable[[], object]:
    return _require_method(attr, obj)


def _widget_text(obj: object) -> str:
    for attr in ("text", "toPlainText", "currentText"):
        fn = getattr(obj, attr) if hasattr(obj, attr) else None

        if callable(fn):
            try:
                value = fn()
            except (RuntimeError, TypeError) as exc:
                _log.debug("'%s'.'%s'() failed: '%s'", type(obj).__name__, attr, exc)

                continue

            if isinstance(value, str):
                return value

    raise ValueError(f"{type(obj).__name__} has no readable text")


def _count_of(obj: object) -> int:
    count = obj.count if hasattr(obj, "count") else None

    if callable(count):
        try:
            return to_int(count())
        except TypeError as exc:
            _log.debug("'%s'.count() needs arguments: '%s'", type(obj).__name__, exc)

    model_fn = obj.model if hasattr(obj, "model") else None

    if callable(model_fn):
        model = model_fn()

        if model is not None and hasattr(model, "rowCount"):
            return to_int(model.rowCount())

    raise ValueError(f"{type(obj).__name__} has no count() or model().rowCount()")


def _require_model_method(obj: object) -> Callable[[], QtCore.QAbstractItemModel | None]:
    """Return the object's ``model`` method."""
    model_fn: Callable[[], QtCore.QAbstractItemModel | None] | None = (
        obj.model if hasattr(obj, "model") else None
    )

    if not callable(model_fn):
        raise ValueError(f"{type(obj).__name__} has no model()")

    return model_fn


def _model_data(obj: object, row: int, column: int) -> object:
    model_fn = _require_model_method(obj)

    model = model_fn()

    if model is None:
        raise ValueError(f"{type(obj).__name__} has no model set")

    return model.index(row, column).data()


def _rect_dict(widget: object) -> dict[str, int]:
    if not isinstance(widget, _QWidget):
        raise ValueError(f"kind='geometry' needs a widget, got {type(widget).__name__}")

    x, y, width, height = _window_rect(widget)

    return {"x": x, "y": y, "width": width, "height": height}


def _text_matches(actual: str, expected: object, mode: str) -> bool:
    if mode == "contains":
        return expected is not None and str(expected) in actual

    return bool(actual == expected)


def _check_kind(
    obj: object,
    kind: str,
    expected: object,
    mode: str,
    property_name: str | None,
    row: int | None,
    column: int,
    tolerance: int,
) -> tuple[object, bool]:
    want_bool = True if expected is None else bool(expected)

    if _quick.is_quick(obj) and kind not in ("property", "model_data"):
        got = _quick_widgets.expect_value(_quick.as_qobject(obj), kind, property_name)

        if got is not None:
            return _check_quick(kind, got[0], expected, mode, want_bool, tolerance)
    elif kind == "actionable":
        raise ValueError("kind='actionable' is only for Qt Quick items")

    if kind == "model_data" and _quick.is_quick(obj):
        actual = _quick_widgets.model_data(
            _quick.as_qobject(obj), row if row is not None else -1, column
        )

        return actual, _text_matches(str(actual), expected, mode)

    if kind == "text":
        text_actual = _widget_text(obj)

        return text_actual, _text_matches(text_actual, expected, mode)

    if kind == "enabled":
        bool_actual = bool(_require(obj, "isEnabled")())

        return bool_actual, bool_actual == want_bool

    if kind == "checked":
        bool_actual = bool(_require(obj, "isChecked")())

        return bool_actual, bool_actual == want_bool

    if kind == "visible":
        bool_actual = bool(_require(obj, "isVisible")())

        return bool_actual, bool_actual == want_bool

    if kind == "focused":
        app = running_app()
        bool_actual = app is not None and focus_widget(app) is obj

        return bool_actual, bool_actual == want_bool

    if kind == "count":
        if expected is None:
            raise ValueError("kind='count' needs expected=<int>")

        actual_count = _count_of(obj)

        return actual_count, actual_count == to_int(expected)

    if kind == "geometry":
        if not isinstance(expected, dict):
            raise ValueError(
                "kind='geometry' needs expected={'x':.., 'y':.., 'width':.., 'height':..}"
            )

        rect = _rect_dict(obj)
        ok = all(abs(rect[k] - to_int(v)) <= tolerance for k, v in expected.items() if k in rect)

        return rect, ok

    if kind == "property":
        if not property_name:
            raise ValueError("kind='property' needs property_name")

        actual = _quick.read_value(_quick.as_qobject(obj), property_name)

        return actual, actual == expected

    if kind == "model_data":
        # Zero is a valid value here, not the same as None.
        if row is None:  # colint: ignore[API-006]
            raise ValueError("kind='model_data' needs row")

        actual = _model_data(obj, row, column)

        return actual, _text_matches(str(actual), expected, mode)

    raise ValueError(f"Unknown kind: {kind}")


def _check_quick(
    kind: str, actual: object, expected: object, mode: str, want_bool: bool, tolerance: int
) -> tuple[object, bool]:
    if kind == "text":
        return actual, _text_matches(str(actual), expected, mode)

    if kind == "count":
        if expected is None:
            raise ValueError("kind='count' needs expected=<int>")

        return actual, actual == to_int(expected)

    if kind == "geometry":
        if not isinstance(expected, dict):
            raise ValueError(
                "kind='geometry' needs expected={'x':.., 'y':.., 'width':.., 'height':..}"
            )

        if not isinstance(actual, dict):
            raise ValueError("QML geometry is not a rect")

        ok = all(
            abs(to_int(actual[k]) - to_int(v)) <= tolerance
            for k, v in expected.items()
            if k in actual
        )

        return actual, ok

    return actual, bool(actual) == want_bool


def _diff_message(
    ref: str,
    obj: object,
    kind: str,
    expected: object,
    actual: object,
    mode: str,
    negate: bool,
    property_name: str | None,
    row: int | None,
    column: int,
) -> str:
    if obj is None:
        where = f"{ref} (not found)"
    else:
        name = obj.objectName() if isinstance(obj, QtCore.QObject) else ""
        where = f"{ref} ({type(obj).__name__} {name!r})"

    extra = ""

    if kind == "property":
        extra = f" property={property_name!r}"
    elif kind == "model_data":
        extra = f" row={row} column={column}"

    label = "did not expect" if negate else "expected"
    prefix = f"{mode} " if kind in ("text", "model_data") else ""

    return (
        f"qt_expect failed: {where} kind={kind}{extra}\n"
        f"- {label}: {prefix}{expected!r}\n"
        f"+ actual:   {actual!r}"
    )


def _matches_window(window: object, window_title: str, class_name: str) -> bool:
    title = (
        _quick.as_qobject(window).property("title")
        if _quick.is_quick(window) or not hasattr(window, "windowTitle")
        else window.windowTitle()
    )

    if window_title and window_title.casefold() not in str(title or "").casefold():
        return False

    if class_name and (_quick.is_quick(window) or not hasattr(window, "windowTitle")):
        chain = _quick.type_chain(_quick.as_qobject(window))

        if class_name.casefold() not in {n.casefold() for n in chain}:
            return False
    elif class_name:
        names = {c.__name__.casefold() for c in type(window).__mro__}

        if class_name.casefold() not in names:
            return False

    return True
