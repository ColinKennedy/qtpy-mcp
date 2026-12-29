"""Give a window Qt-level activation without asking the operating system for focus.

Shortcuts, mnemonics and Qt Quick key handling only work in a window Qt considers active.
``QWidget.activateWindow()`` and ``QWindow.requestActivate()`` get that by asking the OS to
move the foreground, which steals focus from whatever the person is doing and is exactly what
a headless driver (think Playwright) must not do. The helpers here flip Qt's own notion of
the active window and leave the OS foreground alone. Real OS input (``input_mode="os"``) is
the one case that needs the real foreground, and it keeps using the OS calls.
"""

from __future__ import annotations

import logging
import warnings
from collections.abc import Iterator
from contextlib import contextmanager

from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._qt import QtCore, QtGui, QtWidgets, optional, scoped
from qtpy_mcp.probe._quick_protocols import QuickWindowLike
from qtpy_mcp.probe._targets import pump

_Qt = scoped(QtCore.Qt)

logger = logging.getLogger(__name__)

__all__ = ["activate_quick_window", "keep_active_window", "qt_active_window"]


def _set_active_window(window: QtWidgets.QWidget | None) -> bool:
    """Set Qt's active window; False when this binding cannot (nothing was changed).

    On Windows ``QApplication.setActiveWindow`` also moves the OS foreground to the window
    (and restores/flashes it). Marking the native window ``WindowDoesNotAcceptFocus`` for the
    call makes Qt skip that request, so only Qt's own notion of "active" changes.
    """
    setter = getattr(QtWidgets.QApplication, "setActiveWindow", None)

    if setter is None:
        logger.debug("QApplication.setActiveWindow is unavailable in this binding")

        return False

    with _no_os_focus(window), warnings.catch_warnings():
        # Deprecated in Qt 6, still the only in-process switch.
        warnings.simplefilter("ignore", DeprecationWarning)
        setter(window)

    return True


@contextmanager
def _no_os_focus(window: QtWidgets.QWidget | None) -> Iterator[None]:
    """Make the OS ignore activation requests for ``window``'s native window for the block."""
    handle = None if window is None else optional(window.windowHandle())
    flag = getattr(_Qt.WindowType, "WindowDoesNotAcceptFocus", None)

    if handle is None or flag is None or handle.flags() & flag:
        yield

        return

    handle.setFlag(flag, True)

    try:
        yield
    finally:
        handle.setFlag(flag, False)


@contextmanager
def qt_active_window(window: QtWidgets.QWidget | None) -> Iterator[None]:
    """Treat ``window`` as Qt's active window inside the block, then put the old one back.

    No OS call is made, so the real foreground window never changes. When ``window`` is
    already active (or there is none) the block just runs.
    """
    if not window or not isinstance(QtWidgets.QApplication.instance(), QtWidgets.QApplication):
        yield

        return

    previous = QtWidgets.QApplication.activeWindow()

    if previous is window or window.isActiveWindow() or not _set_active_window(window):
        yield

        return

    pump(0)

    try:
        yield
    finally:
        _set_active_window(previous)
        pump(0)


@contextmanager
def keep_active_window() -> Iterator[None]:
    """Put Qt's active window back if showing something inside the block changed it.

    The Qt 5 ``offscreen`` platform activates every window it shows, whatever the window's
    flags say; a helper window (the highlight overlay) must not take activation from the app.
    """
    previous = None

    if isinstance(QtWidgets.QApplication.instance(), QtWidgets.QApplication):
        previous = QtWidgets.QApplication.activeWindow()

    yield

    if previous is None:
        return

    pump(0)

    if QtWidgets.QApplication.activeWindow() is not previous:
        _set_active_window(previous)
        pump(0)


def activate_quick_window(window: QuickWindowLike | None) -> None:
    """Make a ``QQuickWindow``'s scene accept keys, without ``requestActivate()``.

    The focus-in is what the scene would receive once the OS activated the window; it gives
    the content item its focus so ``forceActiveFocus()`` and key events reach the right item.
    """
    # Safe to call in any state is this function's contract.
    if not window:  # colint: ignore[API-001]
        return

    event = QtGui.QFocusEvent(QtCore.QEvent.Type.FocusIn, _Qt.FocusReason.ActiveWindowFocusReason)
    QtWidgets.QApplication.sendEvent(_quick.as_qobject(window), event)
    pump(0)
