"""Capture a top-level window of a process with ``PrintWindow`` (Windows only).

Only that window is captured, never the screen. The tests elsewhere read item trees; this is for
the one question they cannot answer: did the QML reach the screen?
"""

from __future__ import annotations

import ctypes
import importlib
import logging
from ctypes import wintypes

from PIL import Image

logger = logging.getLogger(__name__)

_PW_RENDERFULLCONTENT = 2
# ``windll`` and ``WINFUNCTYPE`` exist only on Windows; CI type-checks on every platform.
_ctypes = importlib.import_module("ctypes")


def _windows_of(pid: int) -> list[tuple[int, int, int]]:
    """``(hwnd, width, height)`` of the visible titled top-level windows owned by ``pid``."""
    user32 = _ctypes.windll.user32
    found: list[tuple[int, int, int]] = []

    def visit(hwnd: int, _lparam: int) -> bool:
        """Collect one top-level window of the process."""
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))

        if owner.value != pid or not user32.IsWindowVisible(hwnd):
            return True

        if not user32.GetWindowTextLengthW(hwnd):
            return True

        rect = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        found.append((hwnd, rect.right - rect.left, rect.bottom - rect.top))

        return True

    each = _ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(visit)
    user32.EnumWindows(each, 0)

    return found


def capture_window(pid: int, width: tuple[int, int], height: tuple[int, int]) -> Image.Image | None:
    """The window of ``pid`` whose size is inside the ranges, or ``None`` when there is none."""
    candidates = [
        (hwnd, w, h)
        for hwnd, w, h in _windows_of(pid)
        if width[0] <= w <= width[1] and height[0] <= h <= height[1]
    ]

    if not candidates:
        logger.debug("no window of pid '%s' with size in '%s' x '%s'", pid, width, height)

        return None

    hwnd, w, h = candidates[0]
    user32, gdi32 = _ctypes.windll.user32, _ctypes.windll.gdi32
    screen = user32.GetDC(0)
    memory = gdi32.CreateCompatibleDC(screen)
    bitmap = gdi32.CreateCompatibleBitmap(screen, w, h)
    gdi32.SelectObject(memory, bitmap)
    user32.PrintWindow(hwnd, memory, _PW_RENDERFULLCONTENT)
    buffer = ctypes.create_string_buffer(w * h * 4)
    header = (ctypes.c_uint32 * 10)(40, w, -h, 1 | (32 << 16), 0, 0, 0, 0, 0, 0)
    gdi32.GetDIBits(memory, bitmap, 0, h, buffer, header, 0)
    gdi32.DeleteObject(bitmap)
    gdi32.DeleteDC(memory)
    user32.ReleaseDC(0, screen)

    return Image.frombuffer("RGBA", (w, h), bytes(buffer), "raw", "BGRA", 0, 1).convert("RGB")
