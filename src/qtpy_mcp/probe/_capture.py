"""Private capture helpers shared by screenshots, GIF recording, highlight and annotation.

Resolves any ref target (``QWidget``, ``QQuickWidget``, ``QQuickWindow``/``QQuickView``,
``QQuickItem``, plain ``QWindow``) to a pixmap and a global rect, so every visual tool
shares one code path instead of special-casing QML.

Ref resolution, geometry and item grabbing come from the shared ``probe/_quick.py``.

QtQuick is imported lazily so hosts without it keep working.
"""

from __future__ import annotations

import logging

from qtpy_mcp.json_types import to_int
from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._qt import QtCore, QtGui, QtWidgets, scoped
from qtpy_mcp.probe._quick_protocols import QuickItemLike, QuickWindowLike, WindowLike

__all__ = [
    "annotation_targets",
    "default_quick_window",
    "global_rect",
    "grab_target",
    "grab_target_with_method",
    "is_window_target",
    "supported_target",
]

_log = logging.getLogger(__name__)

_RGB32 = scoped(QtGui.QImage).Format.Format_RGB32


def is_window_target(obj: object) -> bool:
    """A non-widget top-level ``QWindow`` (``QQuickWindow``, ``QQuickView``, ...)."""
    return _quick.is_window(obj)


def supported_target(obj: object) -> bool:
    return isinstance(obj, QtWidgets.QWidget) or is_window_target(obj) or _quick.is_item(obj)


def default_quick_window() -> QuickWindowLike | None:
    """The focused, else largest, visible top-level ``QQuickWindow`` (``None`` if none)."""
    windows = [w for w in _quick.quick_windows() if w.isVisible()]

    if not windows:
        return None

    focus: object = QtGui.QGuiApplication.focusWindow()

    for window in windows:
        if window is focus:
            return window

    return max(windows, key=lambda w: int(w.width()) * int(w.height()))


def _window_pixmap(window: WindowLike) -> QtGui.QPixmap:
    if _quick.is_quick_window(window):
        # renders the scene graph; works offscreen
        return QtGui.QPixmap.fromImage(_quick.grab_window_image(window))

    screen = window.screen()

    if screen is None:
        raise ValueError("The window is not on a screen, so it cannot be grabbed.")

    return screen.grabWindow(window.winId())


def _is_uniform(image: QtGui.QImage) -> bool:
    """True when every pixel of ``image`` equals the first one (e.g. an all-black grab)."""
    if image.isNull():
        return False

    rgb = image.convertToFormat(_RGB32)
    first = rgb.pixel(0, 0)
    step_x = max(1, rgb.width() // 64)
    step_y = max(1, rgb.height() // 64)

    for y in range(0, rgb.height(), step_y):
        for x in range(0, rgb.width(), step_x):
            if rgb.pixel(x, y) != first:
                return False

    return True


def _is_black(image: QtGui.QImage) -> bool:
    """True when ``image`` is a uniform opaque-or-transparent black (an unread GL surface)."""
    return _is_uniform(image) and (image.convertToFormat(_RGB32).pixel(0, 0) & 0xFFFFFF) == 0


def _screen_pixmap(widget: QtWidgets.QWidget) -> QtGui.QPixmap:
    """The on-screen pixels of a visible ``widget``.

    A top-level widget owns a native window and is captured whole. A child widget has no window
    of its own, so its rectangle is cut out of its top-level window.
    """
    window = widget.window()
    handle = window.windowHandle()

    if widget.isWindow():
        return handle.screen().grabWindow(window.winId())

    top_left = widget.mapTo(window, QtCore.QPoint(0, 0))

    return handle.screen().grabWindow(
        window.winId(), top_left.x(), top_left.y(), widget.width(), widget.height()
    )


def _screen_fallback(widget: QtWidgets.QWidget, rendered: QtGui.QPixmap) -> QtGui.QPixmap | None:
    """A screen capture to use instead of an all-black ``rendered`` grab, else ``None``.

    Some hosts paint through OpenGL, so ``QWidget.grab()`` returns a valid but entirely black
    image: Houdini's native ``RE_Window`` windows, and Maya's 3D viewport (``QmayaGLWidget``, a
    child of the main window). Only a visible widget inside a visible, non-minimized top-level
    window whose Qt render is uniform (black, for a child widget) qualifies; a legitimately
    uniform widget gives a uniform screen capture too, so the fallback is then discarded.
    """
    window = widget.window()

    if not widget.isVisible() or window.isMinimized() or window.windowHandle() is None:
        return None

    # A uniform non-black child (an empty panel) is normal and may be covered by another window.
    unread = _is_uniform(rendered.toImage()) if widget.isWindow() else _is_black(rendered.toImage())

    if not unread:
        return None

    screen_pixmap = _screen_pixmap(widget)

    if screen_pixmap.isNull() or _is_uniform(screen_pixmap.toImage()):
        return None

    _log.debug("'%s' rendered a uniform image; using the screen capture", type(widget).__name__)

    return screen_pixmap


def grab_target(obj: object) -> QtGui.QPixmap:
    """Render any supported target to a ``QPixmap`` (raises ``ValueError`` if impossible)."""
    return grab_target_with_method(obj)[0]


def grab_target_with_method(obj: object) -> tuple[QtGui.QPixmap, str]:
    """Like :func:`grab_target`, also naming how it was captured (``render`` or ``screen``)."""
    if isinstance(obj, QtWidgets.QWidget):  # includes QQuickWidget
        layout = obj.layout()

        if layout is not None:
            layout.activate()

        rendered = obj.grab()
        fallback = _screen_fallback(obj, rendered)

        if fallback is not None:
            return fallback, "screen"

        return rendered, "render"

    return _grab_non_widget(obj)


def _screen_grab(
    window: WindowLike, screen: QtGui.QScreen, crop: tuple[int, int, int, int] | None
) -> QtGui.QPixmap:
    """On-screen pixels of ``window`` (all of it, or the window-local ``crop`` rect)."""
    x, y, w, h = crop if crop is not None else (0, 0, -1, -1)

    return screen.grabWindow(window.winId(), x, y, w, h)


def _window_screen_fallback(
    window: WindowLike, rendered: QtGui.QPixmap, crop: tuple[int, int, int, int] | None = None
) -> QtGui.QPixmap | None:
    """Grab a visible ``QWindow`` from the screen as a fallback for a uniform render.

    It is cropped to window-local ``crop`` if given, and used when the ``rendered`` grab is uniform,
    else ``None``. Same rules as widgets.
    """
    if not window.isVisible() or window.windowState() == QtCore.Qt.WindowState.WindowMinimized:
        return None

    if not _is_uniform(rendered.toImage()):
        return None

    screen = window.screen()
    captured = _screen_grab(window, screen, crop)

    if captured.isNull() or _is_uniform(captured.toImage()):
        return None

    _log.debug("'%s' rendered a uniform image; using the screen capture", type(window).__name__)

    return captured


def _require_item_pixmap(obj: QuickItemLike) -> QtGui.QPixmap:
    """Grab a QML item, rejecting one without a visible area."""
    pixmap = _quick.grab_item(obj)

    if pixmap.isNull():
        raise ValueError("The QML item has no visible area (zero size or off-window).")

    return pixmap


def _grab_qml_item(obj: QuickItemLike) -> tuple[QtGui.QPixmap, str]:
    """Grab one QML item and say whether it came from a render or the screen."""
    window = _quick.window_of(obj)

    if window is None:
        raise ValueError("The QML item is not attached to a window (not shown yet).")

    if _quick.quick_widget_for(window) is None and not window.isVisible():
        raise ValueError("The QML item's window is not visible, so it cannot be grabbed.")

    pixmap = _require_item_pixmap(obj)

    if _quick.quick_widget_for(window) is None:
        # A solid-colored item can be correct even when the desktop behind it differs.
        # Only use the uniform-image fallback when the whole rendered window is uniform.
        whole_window = _quick.grab_item(window) if _is_uniform(pixmap.toImage()) else pixmap
        fallback = (
            _window_screen_fallback(window, pixmap, _quick.item_visual_window_rect(obj))
            if _is_uniform(whole_window.toImage())
            else None
        )

        if fallback is not None:
            return fallback, "screen"

    return pixmap, "render"


def _grab_qml_window(obj: WindowLike) -> tuple[QtGui.QPixmap, str]:
    """Grab a whole QML window and say whether it came from a render or the screen."""
    if not obj.isVisible():
        raise ValueError("The window is not visible, so it cannot be grabbed.")

    pixmap = _window_pixmap(obj)
    fallback = _window_screen_fallback(obj, pixmap)

    if fallback is not None:
        return fallback, "screen"

    return pixmap, "render"


def _grab_non_widget(obj: object) -> tuple[QtGui.QPixmap, str]:
    if _quick.is_item(obj):
        return _grab_qml_item(obj)

    if _quick.is_window(obj):
        return _grab_qml_window(obj)

    raise ValueError(f"{type(obj).__name__} is not a widget, QML item or window")


def global_rect(obj: object) -> tuple[int, int, int, int]:
    """Screen rect ``(x, y, w, h)`` of a widget, QML item or window."""
    if isinstance(obj, QtWidgets.QWidget):
        p = obj.mapToGlobal(obj.rect().topLeft())

        return int(p.x()), int(p.y()), int(obj.width()), int(obj.height())

    if _quick.is_item(obj):
        return _quick.item_visual_screen_rect(obj)

    if _quick.is_window(obj):
        return _quick.window_screen_rect(obj)

    raise ValueError(f"{type(obj).__name__} is not a widget, QML item or window")


def _interactive(item: QuickItemLike) -> bool:
    buttons = item.acceptedMouseButtons()
    mask = to_int(
        buttons.value if hasattr(buttons, "value") else buttons
    )  # Qt6 flag enums vs Qt5 ints

    return item.property("text") is not None or mask != 0


def annotation_targets(
    root: QuickItemLike, include_containers: bool = False
) -> list[QuickItemLike]:
    """Visible descendants of a QML ``root`` item worth a numbered box, in reading order."""
    found: list[QuickItemLike] = []

    # A stack, not recursion: a QML tree can nest thousands of levels. Popping a child and then
    # pushing its own children (reversed) visits the tree in the same pre-order as recursion.
    pending = list(reversed(root.childItems()))

    while pending:
        child = pending.pop()

        if not child.isVisible() or child.width() <= 0 or child.height() <= 0:
            continue

        if float(child.opacity()) <= 0.0:
            continue

        visible_kids = [
            c for c in child.childItems() if c.isVisible() and c.width() > 0 and c.height() > 0
        ]

        if include_containers or not visible_kids or _interactive(child):
            found.append(child)

        pending.extend(reversed(child.childItems()))

    # Looking the value up is part of this helper's job.
    def key(item: QuickItemLike) -> tuple[int, float]:  # colint: ignore[API-002]
        p = item.mapToItem(root, QtCore.QPointF(0, 0))

        return (round(p.y() / 12), p.x())

    return sorted(found, key=key)
