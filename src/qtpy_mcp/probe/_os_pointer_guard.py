"""Make sure a real OS mouse action lands on the intended window.

``input_mode="os"`` moves the real cursor to a *screen* coordinate. Whatever window is on top
there gets the click, which is not necessarily the target: another window may cover it, or it
may be minimised. :func:`require_pointer_target` hit-tests the point before anything is sent:
if another window is on top it raises and restores the target window, and if it still cannot be
reached it refuses with a clear error (nothing is injected).

A click may legitimately *activate* the target window, so the target does not have to be the
foreground window, only the topmost window at the point.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import logging
import platform
import time

from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._qt import QtCore, QtGui, QtWidgets, optional
from qtpy_mcp.probe._quick_protocols import WindowLike
from qtpy_mcp.probe._targets import pump

logger = logging.getLogger(__name__)

_IS_WINDOWS = "windows" in platform.platform().lower()

_REACH_WAIT_S = 1.0
# Qt platforms whose ``QGuiApplication.topLevelAt`` reflects the real desktop stacking order.
_HIT_TEST_PLATFORMS = ("windows", "xcb", "cocoa")

PointerOwner = QtWidgets.QWidget | WindowLike


def _hit_test_supported() -> bool:
    """True when Qt can tell which top-level window is under a screen point."""
    return str(QtGui.QGuiApplication.platformName()).lower() in _HIT_TEST_PLATFORMS


def _win32_root_at(global_pt: QtCore.QPoint) -> int | None:
    """Native root window handle (``HWND``) at ``global_pt`` on Windows, ``None`` if none."""
    user32 = ctypes.windll.user32  # type: ignore[attr-defined,unused-ignore]
    user32.WindowFromPoint.argtypes = [wt.POINT]
    user32.WindowFromPoint.restype = wt.HWND
    user32.GetAncestor.argtypes = [wt.HWND, ctypes.c_uint]
    user32.GetAncestor.restype = wt.HWND
    hwnd = user32.WindowFromPoint(wt.POINT(global_pt.x(), global_pt.y()))

    if not hwnd:
        return None

    root = user32.GetAncestor(hwnd, 2)  # GA_ROOT

    return int(root or hwnd)


def _window_id_at(global_pt: QtCore.QPoint) -> int | None:
    """Native id of the top-level window on top at ``global_pt``; ``None`` if there is none.

    On Windows this asks the OS (``WindowFromPoint``), which also sees other applications'
    windows and, unlike ``QGuiApplication.topLevelAt``, every kind of Qt window (the Qt Quick
    software renderer's windows are not found by ``topLevelAt``).
    """
    if _IS_WINDOWS:
        return _win32_root_at(global_pt)

    found = optional(QtGui.QGuiApplication.topLevelAt(global_pt))

    return int(found.winId()) if found is not None else None


def _window_title_at(global_pt: QtCore.QPoint) -> str:
    """Title of the window on top at ``global_pt`` for error messages (empty if unknown)."""
    found = optional(QtGui.QGuiApplication.topLevelAt(global_pt))

    if found is not None:
        return found.title()

    if _IS_WINDOWS:
        return _win32_title(_window_id_at(global_pt))

    return ""  # colint: ignore[API-004]


def _win32_title(hwnd: int | None) -> str:
    # Zero is a valid value here, not the same as None.
    if hwnd is None:  # colint: ignore[API-006]
        return ""  # colint: ignore[API-004]

    user32 = ctypes.windll.user32  # type: ignore[attr-defined,unused-ignore]
    buffer = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(hwnd, buffer, 256)

    return buffer.value


def owner_of(obj: object) -> PointerOwner | None:
    """The native window that shows ``obj`` (widget, item, ``QQuickWindow``, ``QQuickWidget``)."""
    host = _quick.host_widget(obj)

    if isinstance(host, QtWidgets.QWidget):
        return optional(host.window())

    if _quick.is_quick_window(obj) or _quick.is_item(obj):
        return _quick.quick_window_of(obj)

    return None


def _handle_of(owner: PointerOwner) -> QtGui.QWindow | None:
    if isinstance(owner, QtWidgets.QWidget):
        return optional(owner.windowHandle())

    return owner if isinstance(owner, QtGui.QWindow) else None


def _title_of(owner: PointerOwner) -> str:
    return owner.windowTitle() if isinstance(owner, QtWidgets.QWidget) else owner.title()


def _is_minimized(owner: PointerOwner) -> bool:
    if isinstance(owner, QtWidgets.QWidget):
        return owner.isMinimized()

    minimized = _enum_minimized()

    return minimized is not None and owner.windowState() == minimized


def _enum_minimized() -> QtCore.Qt.WindowState | None:
    state = QtCore.Qt.WindowState

    if hasattr(state, "WindowMinimized"):
        return state.WindowMinimized

    return None


def _bring_forward(owner: PointerOwner) -> None:
    if isinstance(owner, QtWidgets.QWidget):
        if owner.isMinimized():
            owner.showNormal()

        owner.raise_()
        owner.activateWindow()

        return

    if _is_minimized(owner):
        owner.showNormal()

    owner.raise_()
    owner.requestActivate()


def _is_on_top(owner: PointerOwner, global_pt: QtCore.QPoint) -> bool:
    handle = _handle_of(owner)

    if handle is None:
        return False

    return _window_id_at(global_pt) == int(handle.winId())


def _describe_blocker(global_pt: QtCore.QPoint) -> str:
    title = _window_title_at(global_pt)

    if not title:
        return "another window (or the desktop)"

    return f"the window {title!r}"


def require_pointer_target(owner: PointerOwner | None, global_pt: QtCore.QPoint, ref: str) -> None:
    """Refuse (before any input) unless ``owner`` is the topmost window at ``global_pt``.

    If something covers the point, the target window is restored/raised first and the point is
    checked again for up to a second. Skipped on platforms where Qt cannot hit-test.
    """
    # Only None means missing; this type's truthiness is not guaranteed.
    # Safe to call in any state is this function's contract.
    if owner is None:  # colint: ignore[API-006]  # colint: ignore[API-001]
        return

    if not _hit_test_supported():
        logger.debug("OS pointer hit-test unavailable on this Qt platform; not verifying '%s'", ref)

        return

    if _is_on_top(owner, global_pt):
        return

    _bring_forward(owner)
    deadline = time.monotonic() + _REACH_WAIT_S

    while time.monotonic() < deadline:
        pump(10)

        if _is_on_top(owner, global_pt):
            return

    raise ValueError(
        f"Target window {_title_of(owner)!r} (ref={ref}) is not on top at screen point "
        f"({global_pt.x()}, {global_pt.y()}): {_describe_blocker(global_pt)} covers it, or the "
        "target is minimised/off-screen, and it could not be brought forward. A real OS click "
        "would land there instead of on the target, so nothing was sent. Move the covering "
        "window away, or use input_mode='qt'."
    )
