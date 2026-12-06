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
from qtpy_mcp.probe._qt import QtCore, QtGui, QtWidgets
from qtpy_mcp.probe._quick_protocols import QuickItemLike, QuickWindowLike, WindowLike

__all__ = [
    "annotation_targets",
    "default_quick_window",
    "global_rect",
    "grab_target",
    "is_window_target",
    "supported_target",
]

log = logging.getLogger(__name__)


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


def grab_target(obj: object) -> QtGui.QPixmap:
    """Render any supported target to a ``QPixmap`` (raises ``ValueError`` if impossible)."""
    if isinstance(obj, QtWidgets.QWidget):  # includes QQuickWidget
        layout = obj.layout()
        if layout is not None:
            layout.activate()
        return obj.grab()
    if _quick.is_item(obj):
        window = obj.window()
        if window is None:
            raise ValueError("The QML item is not attached to a window (not shown yet).")
        if _quick.quick_widget_for(window) is None and not window.isVisible():
            raise ValueError("The QML item's window is not visible, so it cannot be grabbed.")
        pixmap = _quick.grab_item(obj)
        if pixmap.isNull():
            raise ValueError("The QML item has no visible area (zero size or off-window).")
        return pixmap
    if _quick.is_window(obj):
        if not obj.isVisible():
            raise ValueError("The window is not visible, so it cannot be grabbed.")
        return _window_pixmap(obj)
    raise ValueError(f"{type(obj).__name__} is not a widget, QML item or window")


def global_rect(obj: object) -> tuple[int, int, int, int]:
    """Screen rect ``(x, y, w, h)`` of a widget, QML item or window."""
    if isinstance(obj, QtWidgets.QWidget):
        p = obj.mapToGlobal(obj.rect().topLeft())
        return int(p.x()), int(p.y()), int(obj.width()), int(obj.height())
    if _quick.is_item(obj):
        return _quick.item_screen_rect(obj)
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

    def visit(item: QuickItemLike) -> None:
        for child in item.childItems():
            if not child.isVisible() or child.width() <= 0 or child.height() <= 0:
                continue
            if float(child.opacity()) <= 0.0:
                continue
            visible_kids = [
                c for c in child.childItems() if c.isVisible() and c.width() > 0 and c.height() > 0
            ]
            if include_containers or not visible_kids or _interactive(child):
                found.append(child)
            visit(child)

    visit(root)

    def key(item: QuickItemLike) -> tuple[int, float]:
        p = item.mapToItem(root, QtCore.QPointF(0, 0))
        return (round(p.y() / 12), p.x())

    return sorted(found, key=key)
