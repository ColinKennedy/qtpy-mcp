"""Shared QML / Qt Quick helpers: resolve refs to items/windows, geometry, property access.

Every import of QtQuick is lazy so the probe still works in hosts without it. Nothing here
imports other probe tools; they import this module.

Coordinates: an item's *window rect* is relative to its ``QQuickWindow`` content item; its
*screen rect* is in global coordinates (for an item inside a ``QQuickWidget`` the widget's
position is added).
"""

from __future__ import annotations

import gc
import importlib
import logging
import math
import time
import weakref
from collections.abc import Callable, Iterator, Mapping
from itertools import count
from threading import Event
from types import ModuleType
from typing import TYPE_CHECKING

from qtpy_mcp.json_types import JSON, JsonObject
from qtpy_mcp.probe._qt import (
    QT_BINDING,
    QtCore,
    QtGui,
    QtWidgets,
    invalidate_wrapper,
    is_valid_wrapper,
    optional,
    owned_by_python,
    release_wrapper_parent,
    require_object_thread,
    scoped,
)
from qtpy_mcp.probe._quick_protocols import (
    NamedLike,
    QmlContextLike,
    QmlEngineContextLike,
    QtObjectLike,
    QuickGrabResult,
    QuickItemLike,
    QuickWidgetLike,
    QuickWindowLike,
    RectLike,
    SizedLike,
    WindowLike,
)
from qtpy_mcp.probe.redaction import redact_text
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.reply_types import (
    Geometry,
    MethodInfo,
    PropertyInfo,
)

if TYPE_CHECKING:
    from typing_extensions import TypeIs

    from qtpy_mcp.probe._quick_protocols import JsValueLike

_log = logging.getLogger(__name__)

_QWindow = QtGui.QWindow
_QMetaMethod = QtCore.QMetaMethod
_MethodType = scoped(_QMetaMethod).MethodType

Rect = tuple[int, int, int, int]

_modules: dict[str, ModuleType | None] = {}


# ``item_screen_rect`` asks for the host once per item, so a ``qt_neighbors`` on a 150-item scene
# looked it up 150 times. Maya has hundreds of top-level widgets: each lookup cost 0.1 s and the
# tool took 12-17 s. A found host is remembered (weakly; it is checked again on every use, so a
# recycled id or a destroyed widget just means another search).
_HOST_OF_WINDOW: dict[int, weakref.ref[QuickWidgetLike]] = {}


# ------------------------------------------------------------------- geometry
_INT_LIMIT = 2**30  # headroom: callers add small offsets and pass the result to int32 APIs


# ``QObject.property()`` must not be called on a ``QQmlListProperty`` property (``data``,
# ``resources``, ``children``, ``states`` ...): PyQt6 builds a wrapper around the list's
# internal callbacks that corrupts the heap and kills the process (Windows: 0xc0000374,
# Linux: abort). The values are read through the QML engine (``name.length``) instead.
_LIST_PROPERTY = "QQmlListProperty"


# PySide ties the wrapper of a child (a window's content item) to its parent's wrapper. A window
# created from QML has no Python reference, so its wrapper is garbage collected between probe
# calls and the content item wrapper then turns into "C++ object already deleted": the first
# find after ``qt_launch`` saw nothing. Holding the window wrappers keeps their children valid.
#
# A kept wrapper must go as soon as its window is destroyed: PySide hands a still-registered
# wrapper back for a *new* object that reuses the address, which made later windows look empty.
_KEPT: dict[int, QuickWindowLike] = {}


# PySide ties the wrapper that ``findChildren`` returns to the wrapper of the widget it was
# called on, and invalidates it when that wrapper is freed even though the C++ object lives on.
# A top-level widget that C++ created (Maya's Home window is a ``QWebEngineView`` whose
# ``QQuickWidget`` child exists from the start) has no Python reference, so the search freed its
# wrapper as soon as it moved on and every Quick widget found under it was "already deleted".
# Holding the top-level wrappers keeps what was found under them valid. A kept wrapper goes as
# soon as its widget is destroyed, for the reason given at ``_KEPT``.
_KEPT_HOSTS: dict[int, QtWidgets.QWidget] = {}


# Wrappers walked by the last ``popup_items`` call. A found popup's wrapper is tied to its
# parents' wrappers, which would be freed (and invalidate it) as soon as the walk returned.
_popup_walk: list[QuickItemLike] = []


_PENDING_ITEM_GRABS: dict[int, QuickGrabResult] = {}


def _optional(name: str) -> ModuleType | None:
    if name in _modules:
        return _modules[name]

    try:
        module = importlib.import_module(f"{QT_BINDING}.{name}")
    except ImportError:
        _log.debug("'%s'.'%s' is not installed; QML support for it is disabled", QT_BINDING, name)
        module = None

    _modules[name] = module

    return module


def quick_module() -> ModuleType | None:
    """The binding's ``QtQuick`` module, or ``None`` when it is not installed."""
    return _optional("QtQuick")


def _qml_module() -> ModuleType | None:
    """The binding's ``QtQml`` module, or ``None``."""
    return _optional("QtQml")


def _quickwidgets_module() -> ModuleType | None:
    """The binding's ``QtQuickWidgets`` module, or ``None``."""
    return _optional("QtQuickWidgets")


# ----------------------------------------------------------------- type tests
def is_item(obj: object) -> TypeIs[QuickItemLike]:
    quick = quick_module()

    return quick is not None and isinstance(obj, quick.QQuickItem)


def is_quick_window(obj: object) -> TypeIs[QuickWindowLike]:
    quick = quick_module()

    return quick is not None and isinstance(obj, quick.QQuickWindow)


def is_quick_widget(obj: object) -> TypeIs[QuickWidgetLike]:
    qw = _quickwidgets_module()

    return qw is not None and isinstance(obj, qw.QQuickWidget)


def is_window(obj: object) -> TypeIs[WindowLike]:
    """Any ``QWindow`` (QQuickWindow, QQuickView, plain QWindow)."""
    return isinstance(obj, _QWindow)


def _is_quick_target(obj: object) -> bool:
    """An item, a QWindow or a QQuickWidget: anything QML-related rather than a plain widget."""
    return is_item(obj) or is_window(obj) or is_quick_widget(obj)


# ------------------------------------------------------------------ resolving
def root_item(obj: object) -> QuickItemLike | None:
    """The item for ``obj``: the item itself, a window's content/root item, a widget's root."""
    if is_item(obj):
        return obj

    if is_quick_widget(obj):
        root = obj.rootObject()

        return root if root is not None else obj.quickWindow().contentItem()

    if is_quick_window(obj) and hasattr(obj, "rootObject") and callable(obj.rootObject):
        root = obj.rootObject()  # QQuickView

        return root if root is not None else obj.contentItem()

    if is_quick_window(obj):
        return obj.contentItem()

    return None


def reject_quick(obj: object, ref: str, wanted: str, hint: str) -> None:
    """Raise the documented error for a tool that has no Qt Quick meaning.

    Used by tools built on a widget-only concept (docks, QGraphicsView, QMenu, ...): a Quick
    ref gets a clear message naming the tool that does apply, not a bare type error.
    """
    if is_quick(obj):
        raise ValueError(f"Ref {ref} is a Qt Quick object, not {wanted}. {hint}")


def _resolve_item(registry: RefRegistry, ref: str) -> QuickItemLike:
    """Ref -> ``QQuickItem`` (windows and QQuickWidgets resolve to their root item)."""
    obj = registry.resolve_or_raise(ref)
    item = root_item(obj)

    if item is None:
        raise ValueError(f"Ref {ref} ({type(obj).__name__}) is not a QML item or Quick window")

    return item


def _resolve_window(registry: RefRegistry, ref: str) -> WindowLike:
    """Ref -> the ``QWindow`` that shows the target (item, window or widget)."""
    obj = registry.resolve_or_raise(ref)
    window = owning_window(obj)

    if window is None:
        raise ValueError(f"Ref {ref} ({type(obj).__name__}) is not shown in a window")

    return window


# Looking the value up is part of this helper's job.
def resolve_quick(  # colint: ignore[API-002]
    registry: RefRegistry, ref: str
) -> QuickItemLike | QuickWindowLike:
    """Ref -> the registered Quick object itself (item, window or QQuickWidget).

    The one place a ref becomes a Quick object. ``resolve_item`` and ``resolve_window`` build on
    it; ``QuickInput.resolve`` calls it.
    """
    obj = registry.resolve_or_raise(ref)

    if is_item(obj) or is_quick_window(obj):
        return obj

    raise ValueError(f"Ref {ref} ({type(obj).__name__}) is not a QQuickItem/QQuickWindow")


# Looking the value up is part of this helper's job.
def window_of(item: QuickItemLike) -> QuickWindowLike | None:  # colint: ignore[API-002]
    """``item.window()`` without PySide tying the window's wrapper to ``item``'s wrapper.

    Plain ``item.window()`` makes the window wrapper a child of the item wrapper; when the item
    wrapper is later freed the window wrapper turns into "C++ object already deleted" and every
    ref registered for the window goes stale although the window is fine.
    """
    window = item.window()
    release_wrapper_parent(window)

    return window


def owning_window(obj: object) -> WindowLike | None:
    """The ``QWindow`` showing ``obj`` (for a QQuickWidget item: its internal QQuickWindow)."""
    if is_window(obj):
        return obj

    if is_item(obj):
        try:
            return window_of(obj)
        except RuntimeError:
            _log.debug(
                "owning_window: '%s' was deleted by QML while being inspected", type(obj).__name__
            )

            return None

    if isinstance(obj, QtWidgets.QWidget):
        if is_quick_widget(obj):
            return obj.quickWindow()

        return obj.window().windowHandle()

    return None


def quick_widget_for(obj: object) -> QuickWidgetLike | None:
    """The ``QQuickWidget`` hosting an item or its internal window, if any."""
    qw = _quickwidgets_module()

    if qw is None:
        return None

    if is_quick_widget(obj):
        return obj

    window = owning_window(obj)

    if window is None:
        return None

    cached = _cached_host(window)

    if cached is not None:
        return cached

    if _is_standalone(window):
        return None

    # ``quick_widgets()`` walks only the top-level widgets' QQuickWidget children (it does not
    # wrap every widget like ``allWidgets()``).
    for widget in quick_widgets():
        if widget.quickWindow() is window:
            _HOST_OF_WINDOW[id(window)] = weakref.ref(widget)

            return widget

    return None


def _cached_host(window: WindowLike) -> QuickWidgetLike | None:
    ref = _HOST_OF_WINDOW.get(id(window))

    if ref is None:
        return None

    widget = ref()

    if widget is not None and is_alive(widget) and widget.quickWindow() is window:
        return widget

    del _HOST_OF_WINDOW[id(window)]

    return None


def _is_standalone(window: WindowLike) -> bool:
    """A shown window that is not a QQuickWidget's hidden "Offscreen" window has no host."""
    name = text_of(window.metaObject().className())

    return window.isVisible() and "Off" not in name


def host_widget(obj: object) -> QtWidgets.QWidget | QuickWidgetLike | None:
    """The ``QWidget`` that shows ``obj``: itself, or the QQuickWidget bridging an item."""
    if isinstance(obj, QtWidgets.QWidget):
        return obj

    return quick_widget_for(obj)


def text_of(value: object) -> str:
    """A Qt name as ``str``: PySide2/PyQt return ``bytes`` where PySide6 returns ``str``."""
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).decode()

    return str(value)


# ------------------------------------------------------------------ QML types
def type_chain(obj: QtObjectLike) -> list[str]:
    """Class names from the QML type up to ``QObject``, with QQuick prefixes/QML suffixes cut."""
    names: list[str] = []
    meta: QtCore.QMetaObject | None = _meta_object(obj)

    while meta is not None:
        raw = text_of(meta.className())
        name = raw.split("_QML")[0]

        if name.startswith("QQuick"):
            name = name[len("QQuick") :]

        names.append(name)
        meta = meta.superClass()

    return names


def is_type(obj: QtObjectLike, *names: str) -> bool:
    chain = type_chain(obj)

    return any(n in chain for n in names)


def qml_type(obj: QtObjectLike) -> str:
    return type_chain(obj)[0]


def _nearest_context(qml_mod: ModuleType, scope: QtObjectLike) -> QmlEngineContextLike | None:
    """Find the QML context of the object or its closest ancestor that has one."""
    ctx = None
    probe: QtObjectLike | None = scope

    while probe is not None and ctx is None:
        ctx = qml_mod.QQmlEngine.contextForObject(probe)

        if ctx is not None:
            # Do not ask for the parent first: on PySide 6.5 the wrapper that ``parent()``
            # returns invalidates ``scope``'s wrapper when it is freed.
            break

        parent = probe.parentItem() if is_item(probe) else probe.parent()
        probe = parent if parent is not probe else None

    return ctx


def _require_context(qml_mod: ModuleType, scope: QtObjectLike) -> QmlEngineContextLike:
    """Return the nearest QML context, rejecting an object without an engine."""
    ctx = _nearest_context(qml_mod, scope)

    if ctx is None:
        raise ValueError(f"{type(scope).__name__} does not belong to a QML engine")

    return ctx


def _qml_context(scope: QtObjectLike) -> QmlEngineContextLike:
    """The QML context ``scope`` (or its nearest ancestor with one) lives in."""
    qml_mod = _qml_module()

    if qml_mod is None:
        raise ValueError("QtQml is not available")

    return _require_context(qml_mod, scope)


def qml_eval(scope: QtObjectLike, expression: str) -> object:
    """Evaluate a JS ``expression`` with ``scope`` as the scope object (``itemAt(2)``).

    Every ``QQmlExpression.evaluate()`` leaks about 1.5 KB inside Qt (measured on Qt 6.5 and
    6.12), so hot read-only paths use :func:`qml_int_property` instead.
    """
    qml_mod = _qml_module()

    if qml_mod is None:
        raise ValueError("QtQml is not available")

    ctx = _qml_context(scope)
    expr = qml_mod.QQmlExpression(ctx, scope, expression)
    value = expr.evaluate()

    if expr.hasError():
        raise ValueError(f"QML expression {expression!r} failed: {expr.error().toString()}")

    return value[0]


def _value_at_path(
    context: QmlEngineContextLike, path: tuple[str, ...], scope: QtObjectLike
) -> JsValueLike:
    """Read a property path from the scope as a JS value."""
    engine = context.engine()
    value = engine.newQObject(scope)

    for name in path:
        value = value.property(name)

    return value


def _read_property_path(path: tuple[str, ...], scope: QtObjectLike) -> JsValueLike:
    """Follow a property path through the object's QML engine."""
    context = _qml_context(scope)

    return _value_at_path(context, path, scope)


def _require_number_value(path: tuple[str, ...], scope: QtObjectLike) -> JsValueLike:
    """Read a property path, rejecting a value that is not a number."""
    value = _read_property_path(path, scope)

    if not value.isNumber():
        raise ValueError(f"{'.'.join(path)} of {type(scope).__name__} is not a number")

    return value


def qml_int_property(scope: QtObjectLike, *path: str) -> int:
    """The integer at ``scope.<path>`` (an enum, ``children.length``) without ``QQmlExpression``.

    Reads through a ``QJSValue`` wrapper of ``scope``, which does not leak and, unlike
    ``QObject.property``, converts enum types PySide cannot. A wrapper for an object that has no
    parent could make the JS engine its owner, so such objects raise ``ValueError`` and callers
    fall back to :func:`qml_eval`.
    """
    if QT_BINDING == "PySide2":
        # PySide2 lets the JS engine take ownership of (and later delete) a wrapped item
        # that QML still uses, so it keeps the QQmlExpression path.
        raise ValueError(f"not wrapping {type(scope).__name__} for JS on {QT_BINDING}")

    if scope.parent() is None:
        raise ValueError(f"{type(scope).__name__} has no parent; not wrapping it for JS")

    # Keep the context wrapper alive while its engine is used: PySide invalidates the engine
    # wrapper when a temporary context is collected.
    value = _require_number_value(path, scope)

    return int(value.toInt())


def qml_item(scope: QtObjectLike, expression: str) -> QuickItemLike | None:
    """``qml_eval`` for an expression that yields an item (``itemAtIndex(2)``); else ``None``."""
    value = qml_eval(scope, expression)

    return value if is_item(value) else None


# Looking the value up is part of this helper's job.
def item_property(obj: QtObjectLike, name: str) -> QuickItemLike | None:  # colint: ignore[API-002]
    """The item stored in ``obj``'s property ``name`` (``contentItem``), or ``None``."""
    value = obj.property(name)

    return value if is_item(value) else None


def enum_value(obj: QtObjectLike, enum_name: str, key: str) -> int:
    meta = _meta_object(obj)

    for i in range(meta.enumeratorCount()):
        enum = meta.enumerator(i)

        if text_of(enum.name()) == enum_name:
            value: object = enum.keyToValue(key)  # type: ignore[arg-type]

            if isinstance(value, tuple):  # PySide returns (value, ok)
                value = value[0] if value[1] else -1

            if isinstance(value, int) and value >= 0:
                return value

    raise ValueError(f"{type(obj).__name__} has no enum {enum_name}.{key}")


def item_scene_rect(item: QuickItemLike) -> tuple[float, float, float, float]:
    """Float rect of ``item`` in window (scene) coordinates."""
    top = item.mapToScene(QtCore.QPointF(0, 0))

    return (top.x(), top.y(), item.width(), item.height())


def parent_item(item: QuickItemLike) -> QuickItemLike | None:
    """``item.parentItem()``, or ``None`` when PySide hands back a stale wrapper for it.

    PySide6 can return a wrapper of the wrong type (a leftover ``QMetaObject`` wrapper at a
    reused address) where a QML item should be; such a parent is skipped, with a debug note.
    """
    parent = item.parentItem()

    if parent is not None and not is_alive(parent):
        _log.debug("parentItem() of '%s' was a stale wrapper; treating it as the top", type(item))

        return None

    return parent


def effective_opacity(item: QuickItemLike) -> float:
    """Product of the item's and all its ancestors' ``opacity``."""
    value = 1.0
    current: QuickItemLike | None = item

    while current is not None:
        value *= float(current.opacity())
        current = parent_item(current)

    return value


def _require_window(obj: object) -> QuickWindowLike:
    """Return the window that shows the object, rejecting a detached one."""
    window = window_of(obj) if is_item(obj) else None

    if window is None:
        raise ValueError(f"{type(obj).__name__} is not attached to a window")

    return window


def quick_window_of(obj: object) -> QuickWindowLike:
    """The ``QQuickWindow`` that owns ``obj`` (an item or the window itself)."""
    if is_quick_window(obj):
        return obj

    return _require_window(obj)


def is_shown(obj: object) -> bool:
    """True while the window that shows ``obj`` is on screen.

    ``QQuickItem.isVisible()`` stays true after the window is closed or hidden, so an event sent
    to such an item is delivered into a scene nobody can see. A ``QQuickWidget``'s internal window
    is never visible itself: the host widget is what counts.
    """
    window = quick_window_of(obj)
    host = quick_widget_for(window)

    if host is not None:
        return bool(host.isVisible())

    return bool(window.isVisible())


def as_qobject(obj: object) -> QtCore.QObject:
    """``obj`` as a ``QObject`` (every Qt Quick window, item and widget is one)."""
    if not isinstance(obj, QtCore.QObject):
        raise TypeError(f"{type(obj).__name__} is not a QObject")

    return obj


def as_qwindow(obj: object) -> QtGui.QWindow:
    """``obj`` as a ``QWindow`` (every Quick window is one)."""
    if not isinstance(obj, QtGui.QWindow):
        raise TypeError(f"{type(obj).__name__} is not a QWindow")

    return obj


def is_quick(obj: object) -> bool:
    """True for a ``QQuickItem`` or ``QQuickWindow`` (what the QML input paths operate on)."""
    return is_item(obj) or is_quick_window(obj)


def finite_round(value: float) -> int:
    """``round(value)`` for a QML geometry value, which may be NaN or infinite.

    A binding such as ``height: Infinity`` or ``width: 0 / 0`` is legal QML, but ``round``
    raises on it, which used to fail a whole snapshot or layout check for one odd item. NaN
    becomes 0 and infinities (and anything past int32) clamp to the int32 range.
    """
    if math.isnan(value):
        return 0

    return max(-_INT_LIMIT, min(_INT_LIMIT, round(max(-1e18, min(1e18, value)))))


# Uses, or must run after, a definition above it, so it cannot move up.
_round = finite_round  # colint: ignore[STY-004]


def size_text(obj: SizedLike) -> str:
    """``"WxH"`` of an item or window (``width()`` and ``height()``), safe for NaN/infinity."""
    return f"{finite_round(obj.width())}x{finite_round(obj.height())}"


def item_window_rect(item: QuickItemLike) -> Rect:
    """Rect of ``item`` relative to its window's content item."""
    pos = item.mapToScene(QtCore.QPointF(0.0, 0.0))

    return (_round(pos.x()), _round(pos.y()), _round(item.width()), _round(item.height()))


def item_visual_window_rect(item: QuickItemLike) -> Rect:
    """Bounding rect of ``item`` as drawn, in window coordinates.

    ``item_window_rect`` ignores ``scale`` and ``rotation``: a 50x50 item with ``scale: 2``
    covers 100x100 pixels and a rotated item sits elsewhere, so captures and highlights
    use this bounding box of the item's transformed rectangle instead.
    """
    box = item.mapRectToScene(QtCore.QRectF(0.0, 0.0, item.width(), item.height()))

    if abs(box.width() - item.width()) < 1e-6 and abs(box.height() - item.height()) < 1e-6:
        # Only translated: keep the plain rounding, so a fractional position does not grow the
        # crop by a pixel.
        return item_window_rect(item)

    left = math.floor(box.left() + 1e-6)
    top = math.floor(box.top() + 1e-6)
    right = math.ceil(box.right() - 1e-6)
    bottom = math.ceil(box.bottom() - 1e-6)

    return (_round(left), _round(top), _round(right - left), _round(bottom - top))


def _screen_origin(item: QuickItemLike) -> tuple[int, int]:
    hosting = quick_widget_for(item)

    if hosting is not None:
        origin = hosting.mapToGlobal(QtCore.QPoint(0, 0))

        return (origin.x(), origin.y())

    window = window_of(item)

    if window is None:
        return (0, 0)

    origin = window.mapToGlobal(QtCore.QPoint(0, 0))

    return (origin.x(), origin.y())


def item_visual_screen_rect(item: QuickItemLike) -> Rect:
    """:func:`item_visual_window_rect` in global (screen) coordinates."""
    x, y, w, h = item_visual_window_rect(item)
    ox, oy = _screen_origin(item)

    return (ox + x, oy + y, w, h)


def item_screen_rect(item: QuickItemLike) -> Rect:
    """Rect of ``item`` in global (screen) coordinates, QQuickWidget aware."""
    x, y, w, h = item_window_rect(item)
    hosting = quick_widget_for(item)

    if hosting is not None:
        origin = hosting.mapToGlobal(QtCore.QPoint(0, 0))

        return (origin.x() + x, origin.y() + y, w, h)

    window = window_of(item)

    if window is None:
        return (x, y, w, h)

    origin = window.mapToGlobal(QtCore.QPoint(0, 0))

    return (origin.x() + x, origin.y() + y, w, h)


def item_center_in_window(item: QuickItemLike) -> QtCore.QPointF:
    """Centre of ``item`` as a ``QPointF`` in window (scene) coordinates."""
    return item.mapToScene(QtCore.QPointF(item.width() / 2.0, item.height() / 2.0))


def window_screen_rect(window: WindowLike) -> Rect:
    """Rect of a ``QWindow`` (or of the QQuickWidget holding a QQuickWindow) on screen."""
    hosting = quick_widget_for(window)

    if hosting is not None:
        origin = hosting.mapToGlobal(QtCore.QPoint(0, 0))

        return (origin.x(), origin.y(), hosting.width(), hosting.height())

    geo = window.geometry()

    return (geo.x(), geo.y(), geo.width(), geo.height())


def item_geometry(item: QuickItemLike) -> Geometry:
    """Parent-relative geometry as ``{"x", "y", "width", "height"}``."""
    return {
        "x": _round(item.x()),
        "y": _round(item.y()),
        "width": _round(item.width()),
        "height": _round(item.height()),
    }


def effective_visible(item: QuickItemLike) -> bool:
    """Visible *and* on a visible window (``QQuickItem.isVisible`` ignores the window)."""
    if not is_alive(item) or not item.isVisible():
        return False

    hosting = quick_widget_for(item)

    if hosting is not None:  # the internal window of a QQuickWidget is never "visible"
        return bool(hosting.isVisible())

    window = window_of(item)

    return window is not None and bool(window.isVisible())


# ---------------------------------------------------------------- description
def item_class_name(item: QuickItemLike) -> str:
    """The QML type name (``Rectangle``), without ``_QMLTYPE_n`` / ``_QML_n`` suffixes."""
    meta = _meta_object(item)
    name = text_of(meta.className())

    return name.split("_QMLTYPE_")[0].split("_QML_")[0]


def class_chain(item: QuickItemLike) -> list[str]:
    """Class names from the item's type up to QObject (as reported by the meta-object)."""
    names: list[str] = []
    meta: QtCore.QMetaObject | None = _meta_object(item)

    while meta is not None:
        names.append(str(meta.className()).split("_QMLTYPE_")[0].split("_QML_")[0])
        meta = meta.superClass()

    return names


def class_matches(item: QuickItemLike, wanted: str) -> bool:
    """Case-insensitive match against any class in the chain, ``Column`` == ``QQuickColumn``."""
    name = wanted.casefold()

    for cls in class_chain(item):
        low = cls.casefold()

        if low == name or low == f"qquick{name}":
            return True

    return False


def item_id(item: QuickItemLike) -> str:
    """The QML ``id`` the item was declared with in its context, or ``""``."""
    qml = _qml_module()

    if qml is None:
        return ""  # colint: ignore[API-004]

    context = qml.QQmlEngine.contextForObject(item)

    if not isinstance(context, QmlContextLike):
        # Qt.py exposes this dynamically and PySide can occasionally hand back a different
        # wrapper (notably QMetaObject) after QML teardown.  Never assume its Qt API surface.
        _log.debug(
            "QQmlEngine.contextForObject('%s') returned '%s' without nameForObject",
            type(item).__name__,
            type(context).__name__,
        )

        return item.objectName()

    name = context.nameForObject(item)

    return str(name or item.objectName())


def item_text(item: QtObjectLike) -> str:
    """Best human-visible text of an item (``text``, ``title``, ``placeholderText``)."""
    for prop in ("text", "title", "label"):
        value = _safe_property(item, prop)

        if isinstance(value, str) and value.strip():
            return redact_text(item, value.strip())

    return ""  # colint: ignore[API-004]


def plain(value: object) -> JSON:
    """JSON-friendly rendering of a property value."""
    if isinstance(value, bool | int | float | str) or value is None:
        return value

    if isinstance(value, QtCore.QUrl):
        return value.toString()

    if isinstance(value, QtCore.QDateTime | QtCore.QDate | QtCore.QTime):
        return value.toString(QtCore.Qt.DateFormat.ISODate)

    if isinstance(value, RectLike):
        return [value.x(), value.y(), value.width(), value.height()]

    if isinstance(value, NamedLike):
        try:
            return str(value.name())
        except TypeError:
            _log.debug("name() of '%s' needs arguments", type(value).__name__)

    return str(value)


def plain_deep(value: object) -> JSON:
    """``plain`` that keeps the structure of dicts, lists and tuples (model rows)."""
    if isinstance(value, Mapping):
        return {str(key): plain_deep(item) for key, item in value.items()}

    if isinstance(value, (list, tuple)):
        return [plain_deep(item) for item in value]

    return plain(value)


def _is_list_property(obj: QtObjectLike, name: str) -> bool:
    """True when the declared type of property ``name`` is a ``QQmlListProperty``."""
    meta = _meta_object(obj)
    index = meta.indexOfProperty(name)

    return bool(index >= 0 and str(meta.property(index).typeName()).startswith(_LIST_PROPERTY))


def _list_count(obj: QtObjectLike, name: str) -> object:
    try:
        return qml_int_property(obj, name, "length")
    except ValueError as exc:
        _log.debug("no leak-free count for list property %r of '%s': '%s'", name, type(obj), exc)

        return qml_eval(obj, f"{name}.length")


def read_value(obj: QtObjectLike, name: str) -> object:
    """``obj.property(name)``, safe for every declared property type.

    List properties are summarised as ``"<list property: N items>"`` (``N`` read through the
    QML engine) because reading them directly can crash PyQt (see ``_LIST_PROPERTY``).
    """
    if _is_list_property(obj, name):
        try:
            count = _list_count(obj, name)
        except ValueError as exc:
            _log.debug("cannot count list property %r of '%s': '%s'", name, type(obj).__name__, exc)

            return "<list property>"

        return f"<list property: {count} items>"

    try:
        return obj.property(name)
    except TypeError as exc:  # PyQt cannot convert some value types (QQuickAnchorLine)
        meta = _meta_object(obj)
        type_name = str(meta.property(meta.indexOfProperty(name)).typeName())
        _log.debug("property %r of '%s' is not convertible: '%s'", name, type(obj).__name__, exc)

        return f"<unreadable {type_name}>"


def _safe_property(obj: QtObjectLike, name: str) -> object:
    try:
        return read_value(obj, name)
    except RuntimeError:
        _log.debug("property %r of a deleted object", name)

        return None


def _meta_object(obj: QtObjectLike) -> QtCore.QMetaObject:
    """``obj.metaObject()``, rebuilt once if PySide handed back a wrapper of a deleted object."""
    meta = obj.metaObject()

    if is_valid_wrapper(meta):
        return meta

    invalidate_wrapper(meta)
    gc.collect()

    return obj.metaObject()


# ------------------------------------------------------------------ traversal
def _validity_fn() -> Callable[[object], bool] | None:
    """A binding-native aliveness check, or ``None`` when one is unavailable.

    PySide2's ``isVisible()`` and PySide6's ``objectName()`` are lenient with wrappers
    whose C++ object has been deleted (QML destroys items freely), so attribute calls can
    silently pass on a dead object and only fail later at ``mapToScene``/``grab``. The
    binding's own validity API is the only reliable test.
    """
    # The shiboken/sip packages ship no stubs (see the mypy override in pyproject.toml);
    # each is always present together with its binding at runtime.
    try:
        if QT_BINDING == "PySide2":
            # NOTE: optional dependency; the surrounding code handles it being absent.
            import shiboken2

            return lambda obj: bool(shiboken2.isValid(obj))

        if QT_BINDING == "PySide6":
            # NOTE: optional dependency; the surrounding code handles it being absent.
            import shiboken6

            return lambda obj: bool(shiboken6.isValid(obj))  # type: ignore[no-untyped-call]

        if QT_BINDING == "PyQt5":
            # NOTE: optional dependency; the surrounding code handles it being absent.
            import sip

            return lambda obj: not sip.isdeleted(obj)

        if QT_BINDING == "PyQt6":
            # NOTE: optional dependency; the surrounding code handles it being absent.
            from PyQt6 import sip

            return lambda obj: not sip.isdeleted(obj)
    except Exception:
        _log.debug("no native validity check for '%s'", QT_BINDING)

    return None


# Uses, or must run after, a definition above it, so it cannot move up.
_VALIDITY = _validity_fn()  # colint: ignore[STY-004]
_PENDING_GRAB_IDS = count()  # colint: ignore[STY-004]


def is_alive(obj: QtObjectLike) -> bool:
    """False once the C++ object behind a wrapper is deleted (QML destroys items freely)."""
    if _VALIDITY is not None:
        try:
            if not _VALIDITY(obj):
                _log.debug("skipping a deleted '%s'", type(obj).__name__)

                return False
        except TypeError:
            # NOTE: not a binding-wrapped object; fall through to the attribute checks.
            pass
        except Exception:
            _log.debug("validity check failed for a '%s'", type(obj).__name__)

            return False

    try:
        # objectName() alone does not always raise for a half-destroyed QQuickItem wrapper;
        # isVisible()/window() on the same object then do.
        if is_item(obj):
            obj.isVisible()
        else:
            obj.objectName()
    except (RuntimeError, AttributeError):
        # PySide6 can hand back a half-destroyed wrapper that is not even a QObject any more.
        _log.debug("skipping a deleted '%s'", type(obj).__name__)

        return False

    return True


def child_items_and_dead(item: QuickItemLike) -> tuple[list[QuickItemLike], int]:
    """Visual children in stacking order, and how many were destroyed by QML mid-walk.

    The parent is checked first: ``childItems()`` on a wrapper of a destroyed item is a native
    access violation that no ``except`` can catch (QTMCP-010), so an unusable parent yields
    no children instead of being enumerated.
    """
    if not is_alive(item):
        _log.debug("childItems(): skipping enumeration of a deleted '%s'", type(item).__name__)

        return [], 0

    try:
        children = list(item.childItems())
    except RuntimeError:
        _log.debug("childItems(): '%s' was deleted by QML", type(item).__name__)

        return [], 0

    alive = [c for c in children if is_alive(c)]

    return alive, len(children) - len(alive)


def child_items(item: QuickItemLike) -> list[QuickItemLike]:
    """Visual children (what the user sees nested), in stacking order; dead ones skipped."""
    return child_items_and_dead(item)[0]


def iter_items(root: QuickItemLike, *, include_root: bool = True) -> Iterator[QuickItemLike]:
    """Depth-first over ``root``'s visual item tree."""
    stack = [root] if include_root else list(reversed(child_items(root)))

    while stack:
        item = stack.pop()

        if not is_alive(item):
            continue

        yield item
        stack.extend(reversed(child_items(item)))


def _forget(window_id: int) -> None:
    _KEPT.pop(window_id, None)


def _keep(window: QuickWindowLike) -> None:
    window_id = id(window)

    if window_id in _KEPT:
        return

    _KEPT[window_id] = window

    if isinstance(window, QtCore.QObject):
        window.destroyed.connect(lambda *_args, wid=window_id: _forget(wid))


def _forget_closed_windows(windows: list[QuickWindowLike]) -> None:
    """Forget kept wrappers of windows that no longer exist."""
    live = {id(w) for w in windows}

    for stale in [wid for wid in _KEPT if wid not in live]:
        _forget(stale)


def quick_windows() -> list[QuickWindowLike]:
    """Every live ``QQuickWindow`` in the app.

    ``QApplication.allWidgets()`` is unsafe after a QQuickWidget is torn down on some Qt
    bindings: it can hand Python a wrapper whose C++ object has already gone away.  Do not
    inspect widgets here merely to exclude their backing windows; callers tolerate a duplicate
    root, whereas dereferencing a stale widget can crash the host process.
    """
    quick = quick_module()
    app = QtGui.QGuiApplication.instance()

    if quick is None or app is None:
        return []

    windows = [
        window
        for window in app.allWindows()
        if isinstance(window, quick.QQuickWindow) and is_alive(window)
    ]
    # Only windows created by QML/C++: holding a Python-owned wrapper would keep its window alive.
    _forget_closed_windows(windows)

    for window in windows:
        if not owned_by_python(window):
            _keep(window)

    return windows


def _forget_host(host_id: int) -> None:
    _KEPT_HOSTS.pop(host_id, None)


def _keep_host(host: QtWidgets.QWidget) -> None:
    host_id = id(host)

    if host_id in _KEPT_HOSTS:
        return

    _KEPT_HOSTS[host_id] = host
    host.destroyed.connect(lambda *_args, hid=host_id: _forget_host(hid))


def _forget_closed_hosts(tops: list[QtWidgets.QWidget]) -> None:
    """Forget host widgets that are no longer top level."""
    live_hosts = {id(top) for top in tops}

    for stale in [hid for hid in _KEPT_HOSTS if hid not in live_hosts]:
        _forget_host(stale)


def _top_levels_after_cleanup() -> list[QtWidgets.QWidget]:
    """Forget gone host widgets and return the current top-level widgets."""
    tops = QtWidgets.QApplication.topLevelWidgets()
    _forget_closed_hosts(tops)

    return tops


def _collect_quick_widgets(qw: ModuleType) -> list[QuickWidgetLike]:
    """Find every ``QQuickWidget`` under the top-level widgets."""
    found: list[QuickWidgetLike] = []
    seen: set[int] = set()
    tops = _top_levels_after_cleanup()

    for top in tops:
        candidates = [top] if is_quick_widget(top) else []
        children = top.findChildren(qw.QQuickWidget)

        if children and not owned_by_python(top):
            _keep_host(top)

        for widget in [*candidates, *children]:
            if id(widget) not in seen and is_alive(widget):
                seen.add(id(widget))
                found.append(widget)

    return found


def quick_widgets() -> list[QuickWidgetLike]:
    qw = _quickwidgets_module()

    if qw is None:
        return []

    # Walk the live widget tree: ``allWidgets()`` also lists widgets that are being destroyed,
    # and wrapping one of those crashes PySide (segfault in the Linux CI suite).
    # Hosts such as Houdini nest top-level windows inside each other, so one QQuickWidget can be
    # a descendant of several top-level widgets; list each exactly once.
    return _collect_quick_widgets(qw)


def _collect_roots(visible_only: bool) -> list[QuickItemLike]:
    """Collect the root items of every Quick window and widget."""
    roots: list[QuickItemLike] = []

    for window in quick_windows():
        if visible_only and not window.isVisible():
            continue

        root = root_item(window)

        if root is not None:
            roots.append(root)

    for widget in quick_widgets():
        if visible_only and not widget.isVisible():
            continue

        root = root_item(widget)

        if root is not None:
            roots.append(root)

    return roots


def quick_roots(*, visible_only: bool = False) -> list[QuickItemLike]:
    """Root items of every Quick window and QQuickWidget in the app."""
    roots = _collect_roots(visible_only)

    return _unique(roots)


def content_item(obj: object) -> QuickItemLike | None:
    """The window's ``contentItem`` (root item *and* the popup overlay) for a window/widget/item."""
    window = owning_window(obj)

    if window is not None and is_quick_window(window):
        # PySide ties the content item's wrapper to this window wrapper; a QQuickWidget's inner
        # window has no other Python reference, so the item would read as deleted on return.
        if not owned_by_python(window):
            _keep(window)

        return window.contentItem()

    return None


def _unique(items: list[QuickItemLike]) -> list[QuickItemLike]:
    """``items`` without repeats (by wrapper identity), keeping the first occurrence."""
    seen: set[int] = set()
    unique: list[QuickItemLike] = []

    for item in items:
        if id(item) not in seen:
            seen.add(id(item))
            unique.append(item)

    return unique


def _collect_content_roots(visible_only: bool) -> list[QuickItemLike]:
    """Collect the content items of every Quick window and widget."""
    out: list[QuickItemLike] = []

    for window in quick_windows():
        if not visible_only or window.isVisible():
            out.append(window.contentItem())

    for widget in quick_widgets():
        if not visible_only or widget.isVisible():
            out.append(widget.quickWindow().contentItem())

    return out


def content_roots(*, visible_only: bool = False) -> list[QuickItemLike]:
    """``contentItem`` of every Quick window and QQuickWidget (so popups are included)."""
    out = _collect_content_roots(visible_only)

    # A window being torn down can still hand out a wrapper for its deleted content item. A
    # QQuickWidget's backing window is also a Quick window, so one root may be listed twice.
    return _unique([root for root in out if is_alive(root)])


def _walk_popups(visible_only: bool) -> tuple[list[QuickItemLike], list[QuickItemLike]]:
    """Find popup items and list every item visited on the way."""
    found: list[QuickItemLike] = []
    walked: list[QuickItemLike] = []

    for root in content_roots():
        walked.append(root)

        # Popups are children of the window's overlay, itself a child of the content item: look
        # two levels down only. (Walking every item and asking each for its meta-object chain
        # made PySide6 hand back stale wrappers of the wrong type.)
        for overlay in child_items(root):
            walked.append(overlay)

            for item in child_items(overlay):
                walked.append(item)

                if "QQuickPopupItem" in class_chain(item) and (
                    not visible_only or item.isVisible()
                ):
                    found.append(item)

    return found, walked


def popup_items(*, visible_only: bool = True) -> list[QuickItemLike]:
    """Open ``Popup`` content items (every popup with ``visible_only=False``).

    They live under the window overlay, not under their parent item.
    """
    found, walked = _walk_popups(visible_only)

    _popup_walk[:] = walked

    return found


# ----------------------------------------------------------------- properties
def _meta_properties(obj: QtObjectLike) -> list[str]:
    meta = _meta_object(obj)

    return [str(meta.property(i).name()) for i in range(meta.propertyCount())]


def list_properties(obj: QtObjectLike, *, values: bool = True) -> list[PropertyInfo]:
    """Declared properties (C++ and QML ``property`` declarations) with values."""
    meta = _meta_object(obj)
    out: list[PropertyInfo] = []

    for i in range(meta.propertyCount()):
        prop = meta.property(i)
        entry: PropertyInfo = {
            "name": str(prop.name()),
            "type": str(prop.typeName()),
            "writable": bool(prop.isWritable()),
        }

        if values:
            entry["value"] = plain(_safe_property(obj, str(prop.name())))

        out.append(entry)

    return out


def _method_info(meta: QtCore.QMetaObject, index: int) -> MethodInfo:
    method = meta.method(index)

    return {
        "name": bytes(method.name()).decode("utf-8", "replace"),
        "signature": bytes(method.methodSignature()).decode("utf-8", "replace"),
        "parameters": [bytes(n).decode("utf-8", "replace") for n in method.parameterNames()],
        "return_type": str(method.typeName()),
    }


def list_signals(obj: QtObjectLike, *, include_base: bool = False) -> list[MethodInfo]:
    """Signals; those inherited from ``QQuickItem``/``QObject`` only with ``include_base``."""
    meta = _meta_object(obj)
    start = 0 if include_base else _base_method_count(obj)

    return [
        _method_info(meta, i)
        for i in range(start, meta.methodCount())
        if meta.method(i).methodType() == _MethodType.Signal
    ]


def _first_base_meta_object(obj: QtObjectLike) -> QtCore.QMetaObject | None:
    """Walk the meta-objects down to the Qt base class of the object."""
    quick = quick_module()
    stop = "QQuickItem" if quick is not None and isinstance(obj, quick.QQuickItem) else "QObject"
    meta: QtCore.QMetaObject | None = _meta_object(obj)

    while meta is not None and text_of(meta.className()) != stop:
        meta = meta.superClass()

    return meta


def _base_method_count(obj: QtObjectLike) -> int:
    """Number of methods inherited from QQuickItem (or QObject) that are not interesting.

    Read from the object's own class chain: ``QQuickItem.staticMetaObject`` is cached by the
    binding and can be a wrapper of a deleted object after QML types came and went.
    """
    meta = _first_base_meta_object(obj)

    return int(meta.methodCount()) if meta is not None else 0


def list_methods(obj: QtObjectLike, *, include_base: bool = False) -> list[MethodInfo]:
    """Invokable methods: QML functions, ``Q_INVOKABLE`` methods and slots.

    Methods inherited from ``QQuickItem``/``QObject`` are left out unless ``include_base``.
    """
    meta = _meta_object(obj)
    kinds = (_MethodType.Method, _MethodType.Slot)
    start = 0 if include_base else _base_method_count(obj)

    return [
        _method_info(meta, i)
        for i in range(start, meta.methodCount())
        if meta.method(i).methodType() in kinds and not _is_internal_method(meta, i)
    ]


def _is_internal_method(meta: QtCore.QMetaObject, index: int) -> bool:
    name = bytes(meta.method(index).name()).decode("utf-8", "replace")

    return name.startswith("_q_") or name in ("deleteLater", "destroyed")


def has_property(obj: QtObjectLike, name: str) -> bool:
    return name in _meta_properties(obj)


def read_property(obj: QtObjectLike, name: str) -> object:
    """Read a declared property; raise ``ValueError`` if the object has no such property."""
    if not has_property(obj, name):
        raise ValueError(
            f"{type(obj).__name__} has no property {name!r}; "
            f"declared: {sorted(_meta_properties(obj))[:40]}"
        )

    return read_value(obj, name)


def write_property(obj: QtObjectLike, name: str, value: object) -> object:
    """Set a declared, writable property and return the value read back."""
    require_object_thread(as_qobject(obj), f"set property {name!r}")
    meta = _meta_object(obj)
    index = meta.indexOfProperty(name)

    if index < 0:
        raise ValueError(f"{type(obj).__name__} has no property {name!r}")

    if not meta.property(index).isWritable():
        raise ValueError(f"Property {name!r} of {type(obj).__name__} is read-only")

    if not obj.setProperty(name, value):
        raise ValueError(f"Could not set {name!r} to {value!r} (type mismatch?)")

    return read_value(obj, name)


def ref_prefix(obj: object) -> str:
    """Registry prefix: ``q`` for QML items/windows, ``w`` for widgets."""
    return "q" if is_item(obj) or is_window(obj) else "w"


def grab_window_image(window: QuickWindowLike, timeout_ms: int = 500) -> QtGui.QImage:
    """``QQuickWindow.grabWindow()`` with a fallback for Qt 5's software backend.

    Qt 5's software scene-graph backend (what offscreen CI uses) returns a null image from
    ``grabWindow()`` even for an exposed window. After a short wait for the first frame this
    falls back to ``QScreen.grabWindow(winId)``, which does return the rendered pixels there.
    Returns the null image when both fail; callers raise their own error.
    """
    if _is_embedded_window(window):
        image = _grab_embedded_content(window, timeout_ms)

        if not is_alive(window) or not window.isVisible():
            return image

        if image.isNull():
            return _screen_grab(window)

        return _fit_embedded_image(as_qwindow(window), image)

    app = QtGui.QGuiApplication.instance()
    deadline = time.monotonic() + timeout_ms / 1000.0
    image = window.grabWindow()

    while image.isNull() and time.monotonic() < deadline and app is not None:
        app.processEvents()

        if not is_alive(window) or not window.isVisible():
            return image

        QtCore.QThread.msleep(10)
        image = window.grabWindow()

    if image.isNull():
        _log.debug("grabWindow() returned a null image; falling back to QScreen.grabWindow")
        image = _screen_grab(window)

    return image


def _retain_pending_grab(grab: QuickGrabResult, window: QuickWindowLike) -> None:
    """Keep an incomplete render result alive until completion or window destruction."""
    key = next(_PENDING_GRAB_IDS)
    _PENDING_ITEM_GRABS[key] = grab
    owner = as_qobject(window)

    def cleanup() -> None:
        if is_alive(owner):
            try:
                owner.destroyed.disconnect(schedule_cleanup)
            except RuntimeError as exc:
                _log.debug("Pending grab '%s' window disconnect failed: '%s'", key, exc)

        _PENDING_ITEM_GRABS.pop(key, None)

    def schedule_cleanup(*_args: object) -> None:
        # Deleting a result while its ready event is being dispatched is unsafe.
        QtCore.QTimer.singleShot(0, cleanup)

    grab.ready.connect(schedule_cleanup)
    owner.destroyed.connect(schedule_cleanup)


def _grab_embedded_content(window: QuickWindowLike, timeout_ms: int) -> QtGui.QImage:
    """Render the item tree without grabbing the native child window's surface."""
    grab = window.contentItem().grabToImage()

    if grab is None:
        return QtGui.QImage()

    deadline = time.monotonic() + timeout_ms / 1000.0
    # Qt fills the image on the render thread before posting the GUI completion event.
    # Keep the result alive until that event has delivered ready().
    completed = Event()
    grab.ready.connect(completed.set)

    while not completed.is_set() and time.monotonic() < deadline:
        QtCore.QCoreApplication.processEvents()

        if not is_alive(window) or not window.isVisible():
            if not completed.is_set() and is_alive(window):
                _retain_pending_grab(grab, window)

            return QtGui.QImage()

        QtCore.QThread.msleep(5)

    if completed.is_set():
        return grab.image()

    _retain_pending_grab(grab, window)

    return QtGui.QImage()


def _fit_embedded_image(window: QtGui.QWindow, image: QtGui.QImage) -> QtGui.QImage:
    """Map a content-item grab to the embedded window's visible pixel area."""
    logical_size = QtCore.QSizeF(window.size())

    if logical_size.isEmpty():
        return QtGui.QImage()

    # After a screen change the scene root can still be larger than the window.
    # The grab can also use a different DPR from the window (Qt 6.5 software).
    source_size = (logical_size * image.devicePixelRatio()).toSize()

    if image.size() != source_size:
        image = image.copy(QtCore.QRect(QtCore.QPoint(), source_size))

    dpr = window.devicePixelRatio()
    window_size = (logical_size * dpr).toSize()

    if image.size() != window_size:
        image = image.scaled(
            window_size,
            QtCore.Qt.AspectRatioMode.IgnoreAspectRatio,
            QtCore.Qt.TransformationMode.SmoothTransformation,
        )

    image.setDevicePixelRatio(dpr)

    return image


def _is_embedded_window(window: QuickWindowLike) -> bool:
    """Whether ``window`` is a child window, as ``QWidget.createWindowContainer`` makes it.

    ``QQuickWindow.grabWindow()`` on such a window crashes Nuke 17 (access violation) once a
    ``Popup``, ``Menu`` or ``ComboBox`` popup has been opened in it, so it is never called.
    """
    return window.parent() is not None


def _screen_grab(window: QuickWindowLike) -> QtGui.QImage:
    """The window's pixels from the screen (a null image when it has no screen)."""
    screen = optional(window.screen())

    if screen is None:
        return QtGui.QImage()

    return screen.grabWindow(window.winId()).toImage()


def _require_owning_window(target: object) -> QuickWindowLike:
    """Return the Quick window that shows the target."""
    window = owning_window(target)

    if window is None or not is_quick_window(window):
        raise ValueError(f"{type(target).__name__} is not shown in a Quick window")

    return window


def _grab_full_window(window: QuickWindowLike) -> QtGui.QPixmap:
    """Grab the whole content of a Quick window."""
    hosting = quick_widget_for(window)

    if hosting is not None:
        pixmap = hosting.grab()
    else:
        pixmap = QtGui.QPixmap.fromImage(grab_window_image(window))

    return pixmap


def _crop_scale(pixmap: QtGui.QPixmap, window: QuickWindowLike) -> tuple[float, float]:
    """Return the horizontal and vertical pixel scale of a grabbed window."""
    dpr = pixmap.devicePixelRatio()
    logical_size = QtCore.QSizeF(window.width(), window.height())

    if pixmap.size() == (logical_size * dpr).toSize():
        # Rounding the full buffer to pixels must not change the crop scale.
        sx = sy = dpr
    else:
        sx = pixmap.width() / max(1.0, window.width())
        sy = pixmap.height() / max(1.0, window.height())

    return sx, sy


def _crop_rect(
    pixmap: QtGui.QPixmap, target: QuickItemLike, window: QuickWindowLike
) -> QtCore.QRect:
    """Return the target's visible area in the grabbed pixmap's pixels."""
    x, y, w, h = item_visual_window_rect(target)
    sx, sy = _crop_scale(pixmap, window)

    # Only what lies inside the grabbed window: ``QPixmap.copy`` of a rect that misses the pixmap
    # returned the whole window (an item at x=-5000) and a 0x0 item came back as one pixel of its
    # neighbour. No visible area is a null pixmap, which callers report as such.
    left, top = math.floor(x * sx + 1e-6), math.floor(y * sy + 1e-6)
    right, bottom = math.ceil((x + w) * sx - 1e-6), math.ceil((y + h) * sy - 1e-6)

    return QtCore.QRect(left, top, right - left, bottom - top)


def _require_window_pixmap(window: QuickWindowLike) -> QtGui.QPixmap:
    """Grab a Quick window, rejecting a null image."""
    pixmap = _grab_full_window(window)

    if pixmap.isNull():
        raise ValueError("grab returned a null image")

    return pixmap


def grab_item(target: object) -> QtGui.QPixmap:
    """Pixmap of a QML item, Quick window or QQuickWidget (items are cropped from the window)."""
    window = _require_owning_window(target)

    pixmap = _require_window_pixmap(window)

    if not is_item(target):
        return pixmap

    wanted = _crop_rect(pixmap, target, window)
    visible = wanted.intersected(pixmap.rect())

    if wanted.width() <= 0 or wanted.height() <= 0 or visible.isEmpty():
        return QtGui.QPixmap()

    return pixmap.copy(visible)


def declared_properties(obj: QtObjectLike) -> JsonObject:
    """Properties declared in QML (``property string title``) above the nearest C++ class."""
    out: JsonObject = {}
    meta: QtCore.QMetaObject | None = _meta_object(obj)

    while meta is not None and not text_of(meta.className()).startswith("Q"):
        for i in range(meta.propertyOffset(), meta.propertyCount()):
            name = str(meta.property(i).name())
            out.setdefault(name, plain(_safe_property(obj, name)))

        meta = meta.superClass()

    return out


def popup_object(item: QuickItemLike) -> QtObjectLike | None:
    """The ``Popup`` QObject owning a popup content item (it carries objectName/modal/opened)."""
    if "QQuickPopupItem" in class_chain(item):
        return item.parent()

    return None
