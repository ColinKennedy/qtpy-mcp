"""Real operating-system input (``input_mode="os"``), best effort per platform.

Qt-synthesized events never touch the real cursor or keyboard. This module does: it moves the
actual cursor, presses real buttons and keys, so native drag and drop, hover effects and
global shortcuts behave as for a person. It needs a real (non-offscreen) display and the
window must be on screen.

* Windows: ``SendInput`` / ``SetCursorPos`` through ``ctypes``.
* Linux (X11): the XTest extension (``libX11`` + ``libXtst``) through ``ctypes``.
* macOS: Quartz ``CGEvent`` through ``ctypes`` (needs Accessibility permission).

All platform libraries are imported lazily, so importing this module is always safe.
Keys use the same names as the Qt-synthesized path (``"return"``, ``"ctrl"``, ``"a"`` ...).
"""

from __future__ import annotations

import ctypes
import sys
import time


class _OsInputError(RuntimeError):
    """Real OS input is unavailable here (no display, unsupported platform, no permission)."""


# Names shared by all backends; each backend maps them to its own codes.
_NAMED = [
    "return",
    "enter",
    "escape",
    "esc",
    "tab",
    "backspace",
    "delete",
    "space",
    "up",
    "down",
    "left",
    "right",
    "home",
    "end",
    "pageup",
    "pagedown",
    "insert",
    "ctrl",
    "shift",
    "alt",
    "meta",
] + [f"f{i}" for i in range(1, 13)]


class OsBackend:
    """Interface of a platform backend. Coordinates are global screen pixels."""

    name = "base"

    def move(self, x: int, y: int) -> None:
        """Move the system cursor to screen coordinates."""
        raise NotImplementedError

    def button(self, button: str, down: bool) -> None:
        """Press or release a mouse button."""
        raise NotImplementedError

    def cursor_pos(self) -> tuple[int, int] | None:
        """The real cursor position, or ``None`` when this backend cannot read it back."""
        return None

    def wheel(self, dx: int, dy: int) -> None:
        """Scroll by whole notches; positive ``dy`` scrolls down, positive ``dx`` right."""
        raise NotImplementedError

    def key(self, key: str, down: bool) -> None:
        """Press or release a keyboard key."""
        raise NotImplementedError

    def text(self, text: str) -> None:
        """Type text that may not exist on the keyboard layout (Unicode)."""
        raise NotImplementedError


def _assign_fields(fields: dict[str, int], target: object) -> None:
    """Set each field on the structure."""
    for name, value in fields.items():
        setattr(target, name, value)


def _set_input_fields(fields: dict[str, int], inp: ctypes.Structure, kind: int) -> None:
    """Write the fields into the mouse or keyboard part of an input record."""
    target = inp.u.mi if kind == 0 else inp.u.ki

    _assign_fields(fields, target)


# ---------------------------------------------------------------------------------- Windows
class _WindowsBackend(OsBackend):
    name = "windows"

    _VK = {
        "return": 0x0D, "enter": 0x0D, "escape": 0x1B, "esc": 0x1B, "tab": 9, "backspace": 8,
        "delete": 0x2E, "space": 0x20, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
        "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22, "insert": 0x2D,
        "ctrl": 0x11, "shift": 0x10, "alt": 0x12, "meta": 0x5B,
        **{f"f{i}": 0x6F + i for i in range(1, 13)},
    }  # fmt: skip

    def __init__(self) -> None:
        import ctypes
        import ctypes.wintypes

        self._ct = ctypes

        if not hasattr(ctypes, "windll"):
            raise _OsInputError("ctypes.windll is unavailable")

        windll = ctypes.windll
        self._user32 = windll.user32
        ulong_ptr = ctypes.c_size_t

        class MOUSEINPUT(ctypes.Structure):
            _fields_ = [
                ("dx", ctypes.c_long),
                ("dy", ctypes.c_long),
                ("mouseData", ctypes.c_ulong),
                ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong),
                ("dwExtraInfo", ulong_ptr),
            ]

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [
                ("wVk", ctypes.c_ushort),
                ("wScan", ctypes.c_ushort),
                ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong),
                ("dwExtraInfo", ulong_ptr),
            ]

        class _Union(ctypes.Union):
            _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]

        class INPUT(ctypes.Structure):
            _fields_ = [("type", ctypes.c_ulong), ("u", _Union)]

        self._INPUT = INPUT

    def _send(self, kind: int, **fields: int) -> None:
        inp = self._INPUT()
        inp.type = kind
        _set_input_fields(fields, inp, kind)

        sent = self._user32.SendInput(1, self._ct.byref(inp), self._ct.sizeof(inp))

        if sent != 1:
            raise _OsInputError("SendInput was blocked (is the target window elevated?)")

    def move(self, x: int, y: int) -> None:
        if not self._user32.SetCursorPos(int(x), int(y)):
            raise _OsInputError("SetCursorPos failed")

    def cursor_pos(self) -> tuple[int, int] | None:
        point = self._ct.wintypes.POINT()

        if not self._user32.GetCursorPos(self._ct.byref(point)):
            return None

        return (int(point.x), int(point.y))

    def button(self, button: str, down: bool) -> None:
        flags = {"left": (0x2, 0x4), "right": (0x8, 0x10), "middle": (0x20, 0x40)}[button]
        self._send(0, dwFlags=flags[0] if down else flags[1])

    def wheel(self, dx: int, dy: int) -> None:
        if dy:
            self._send(0, dwFlags=0x800, mouseData=(-dy * 120) & 0xFFFFFFFF)

        if dx:
            self._send(0, dwFlags=0x1000, mouseData=(dx * 120) & 0xFFFFFFFF)

    def _vk(self, key: str) -> int:
        lower = key.lower()

        if lower in self._VK:
            return self._VK[lower]

        if len(key) == 1:
            if key.isalnum() and key.isascii():
                return ord(key.upper())

            scan = int(self._user32.VkKeyScanW(ord(key)))

            if scan != -1:
                return scan & 0xFF

        raise _OsInputError(f"Unsupported key for OS input: {key!r}")

    def key(self, key: str, down: bool) -> None:
        self._send(1, wVk=self._vk(key), dwFlags=0 if down else 2)

    def text(self, text: str) -> None:
        for char in text:
            for unit in _utf16_units(char):
                self._send(1, wScan=unit, dwFlags=4)
                self._send(1, wScan=unit, dwFlags=4 | 2)


def _utf16_units(char: str) -> list[int]:
    data = char.encode("utf-16-le")

    return [int.from_bytes(data[i : i + 2], "little") for i in range(0, len(data), 2)]


# ------------------------------------------------------------------------------------ X11
class _X11Backend(OsBackend):
    name = "x11"

    _KEYSYM = {
        "return": "Return", "enter": "Return", "escape": "Escape", "esc": "Escape",
        "tab": "Tab", "backspace": "BackSpace", "delete": "Delete", "space": "space",
        "up": "Up", "down": "Down", "left": "Left", "right": "Right", "home": "Home",
        "end": "End", "pageup": "Prior", "pagedown": "Next", "insert": "Insert",
        "ctrl": "Control_L", "shift": "Shift_L", "alt": "Alt_L", "meta": "Super_L",
        **{f"f{i}": f"F{i}" for i in range(1, 13)},
    }  # fmt: skip

    def __init__(self) -> None:
        import ctypes
        import ctypes.util

        x11_name = ctypes.util.find_library("X11")
        xtst_name = ctypes.util.find_library("Xtst")

        if not x11_name or not xtst_name:
            raise _OsInputError("libX11/libXtst not found; real input needs an X11 session")

        self._x11 = ctypes.CDLL(x11_name)
        self._xtst = ctypes.CDLL(xtst_name)
        self._x11.XOpenDisplay.restype = ctypes.c_void_p
        self._x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        self._x11.XStringToKeysym.restype = ctypes.c_ulong
        self._x11.XStringToKeysym.argtypes = [ctypes.c_char_p]
        self._x11.XKeysymToKeycode.restype = ctypes.c_ubyte
        self._x11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        self._x11.XFlush.argtypes = [ctypes.c_void_p]
        self._display = self._x11.XOpenDisplay(None)

        if not self._display:
            raise _OsInputError(
                "Cannot open the X display (is DISPLAY set? Wayland is unsupported)"
            )

        self._ct = ctypes

    def _flush(self) -> None:
        self._x11.XFlush(self._display)

    def move(self, x: int, y: int) -> None:
        self._xtst.XTestFakeMotionEvent(self._ct.c_void_p(self._display), -1, int(x), int(y), 0)
        self._flush()

    def _fake_button(self, number: int, down: bool) -> None:
        self._xtst.XTestFakeButtonEvent(self._ct.c_void_p(self._display), number, int(down), 0)
        self._flush()

    def button(self, button: str, down: bool) -> None:
        self._fake_button({"left": 1, "middle": 2, "right": 3}[button], down)

    def wheel(self, dx: int, dy: int) -> None:
        for count, pos, neg in ((dy, 5, 4), (dx, 7, 6)):
            for _ in range(abs(count)):
                number = pos if count > 0 else neg
                self._fake_button(number, True)
                self._fake_button(number, False)

    def _keysym_keycode(self, key: str) -> int:
        """Return the X11 keycode for a key name."""
        name = self._KEYSYM.get(key.lower())

        if name is not None:
            sym = int(self._x11.XStringToKeysym(name.encode()))
        elif len(key) == 1:
            sym = ord(key) if ord(key) < 0x100 else 0x01000000 + ord(key)
        else:
            raise _OsInputError(f"Unsupported key for OS input: {key!r}")

        return int(self._x11.XKeysymToKeycode(self._ct.c_void_p(self._display), sym))

    def _keycode(self, key: str) -> int:
        code = self._keysym_keycode(key)

        if code == 0:
            raise _OsInputError(f"Key {key!r} is not on the current keyboard layout")

        return code

    def key(self, key: str, down: bool) -> None:
        self._xtst.XTestFakeKeyEvent(
            self._ct.c_void_p(self._display), self._keycode(key), int(down), 0
        )
        self._flush()

    def text(self, text: str) -> None:
        for char in text:
            self.key(char, True)
            self.key(char, False)


# ---------------------------------------------------------------------------------- macOS
class _MacBackend(OsBackend):
    name = "macos"

    _CODES = {
        "return": 36, "enter": 36, "escape": 53, "esc": 53, "tab": 48, "backspace": 51,
        "delete": 117, "space": 49, "left": 123, "right": 124, "down": 125, "up": 126,
        "home": 115, "end": 119, "pageup": 116, "pagedown": 121, "ctrl": 59, "shift": 56,
        "alt": 58, "meta": 55,
        "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98, "f8": 100,
        "f9": 101, "f10": 109, "f11": 103, "f12": 111,
    }  # fmt: skip
    _LETTERS = {
        "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9,
        "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19,
        "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25, "7": 26, "-": 27, "8": 28,
        "0": 29, "]": 30, "o": 31, "u": 32, "[": 33, "i": 34, "p": 35, "l": 37, "j": 38,
        "k": 40, ";": 41, ",": 43, "/": 44, "n": 45, "m": 46, ".": 47,
    }  # fmt: skip

    def __init__(self) -> None:
        import ctypes
        import ctypes.util

        path = ctypes.util.find_library("ApplicationServices")

        if not path:
            raise _OsInputError("Quartz (ApplicationServices) not found")

        self._ct = ctypes
        self._cg = ctypes.CDLL(path)

        class CGPoint(ctypes.Structure):
            _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]

        self._CGPoint = CGPoint
        cg = self._cg
        cg.CGEventCreateMouseEvent.restype = ctypes.c_void_p
        cg.CGEventCreateMouseEvent.argtypes = [
            ctypes.c_void_p, ctypes.c_uint32, CGPoint, ctypes.c_uint32,
        ]  # fmt: skip
        cg.CGEventCreateKeyboardEvent.restype = ctypes.c_void_p
        cg.CGEventCreateKeyboardEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_bool]
        cg.CGEventPost.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
        cg.CGEventKeyboardSetUnicodeString.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p,
        ]  # fmt: skip
        cg.CGEventCreateScrollWheelEvent.restype = ctypes.c_void_p
        self._pos = (0, 0)
        self._held: str | None = None

    def _post(self, event: ctypes.c_void_p | None) -> None:
        if not event:
            raise _OsInputError("CGEvent creation failed (grant Accessibility permission)")

        self._cg.CGEventPost(0, event)

    def _mouse(self, kind: int, button: int) -> None:
        point = self._CGPoint(float(self._pos[0]), float(self._pos[1]))
        self._post(self._cg.CGEventCreateMouseEvent(None, kind, point, button))

    _BTN = {"left": (0, 1, 2, 6), "right": (1, 3, 4, 7), "middle": (2, 25, 26, 27)}

    def move(self, x: int, y: int) -> None:
        self._pos = (x, y)

        if self._held:
            self._mouse(self._BTN[self._held][3], self._BTN[self._held][0])
        else:
            self._mouse(5, 0)

    def button(self, button: str, down: bool) -> None:
        number, press, release, _ = self._BTN[button]
        self._held = button if down else None
        self._mouse(press if down else release, number)

    def wheel(self, dx: int, dy: int) -> None:
        self._cg.CGEventCreateScrollWheelEvent.argtypes = [
            self._ct.c_void_p, self._ct.c_uint32, self._ct.c_uint32,
            self._ct.c_int32, self._ct.c_int32,
        ]  # fmt: skip
        self._post(self._cg.CGEventCreateScrollWheelEvent(None, 1, 2, -dy, -dx))

    def key(self, key: str, down: bool) -> None:
        lower = key.lower()
        code = self._CODES.get(lower)

        if code is None and len(lower) == 1:
            code = self._LETTERS.get(lower)

        if code is None:
            raise _OsInputError(f"Unsupported key for OS input: {key!r}")

        self._post(self._cg.CGEventCreateKeyboardEvent(None, code, down))

    def text(self, text: str) -> None:
        data = text.encode("utf-16-le")
        buf = self._ct.create_string_buffer(data)

        for down in (True, False):
            event = self._cg.CGEventCreateKeyboardEvent(None, 0, down)
            self._cg.CGEventKeyboardSetUnicodeString(event, len(data) // 2, buf)
            self._post(event)


_backend: OsBackend | None = None


def get_backend() -> OsBackend:
    """The backend for this platform (created on first use). Raises :class:`OsInputError`."""
    global _backend

    if _backend is not None:
        return _backend

    try:
        from qtpy_mcp.probe._qt import QtGui

        platform = str(QtGui.QGuiApplication.platformName()).lower()
    except Exception:
        platform = ""

    if platform in ("offscreen", "minimal", "minimalegl", "vnc", "eglfs", "linuxfb"):
        raise _OsInputError(
            f"input_mode='os' needs a real desktop session; this app runs on the "
            f"{platform!r} Qt platform. Use input_mode='qt'."
        )

    if sys.platform == "win32":
        _backend = _WindowsBackend()
    elif sys.platform == "darwin":
        _backend = _MacBackend()
    elif sys.platform.startswith("linux"):
        _backend = _X11Backend()
    else:
        raise _OsInputError(f"input_mode='os' is not supported on {sys.platform}")

    return _backend


def _set_backend(backend: OsBackend | None) -> None:
    """Install a backend (tests use this with a fake)."""
    global _backend
    _backend = backend


def pause(seconds: float) -> None:
    """Let real input reach the application (Qt must keep running its event loop)."""
    from qtpy_mcp.probe._qt import running_app

    app = running_app()
    end = time.monotonic() + seconds

    while time.monotonic() < end:
        if app is not None:
            app.processEvents()

        time.sleep(0.002)
