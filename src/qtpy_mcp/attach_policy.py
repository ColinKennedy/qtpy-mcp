"""Who may ``qt_attach`` inject the probe into?

Attaching runs Python inside another process, so it is the most powerful thing this
package does. The policy is set by the server-side environment variable
``QTPY_MCP_ALLOW_ATTACH`` (never by a tool argument, so a model cannot widen it):

``user`` (default; also ``1``, ``true``, ``yes``, ``on``)
    Attach only to processes owned by the same user and not running elevated
    (administrator on Windows, root on POSIX).
``any``
    Also attach to processes owned by another user or running elevated. Frida itself
    still needs the operating system to permit it.
``off`` (also ``0``, ``false``, ``no``, ``deny``)
    ``qt_attach`` is disabled.

Standard library only.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from enum import Enum

__all__ = [
    "ENV_ALLOW_ATTACH",
    "AttachMode",
    "ProcessTrust",
    "check_attach_allowed",
    "inspect_process",
    "parse_mode",
]

ENV_ALLOW_ATTACH = "QTPY_MCP_ALLOW_ATTACH"

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_TOKEN_QUERY = 0x0008
_TOKEN_USER = 1
_TOKEN_ELEVATION = 20


class AttachMode(Enum):
    """Value of ``QTPY_MCP_ALLOW_ATTACH``."""

    OFF = "off"
    USER = "user"
    ANY = "any"


_MODE_WORDS: dict[str, AttachMode] = {
    "": AttachMode.USER,
    "user": AttachMode.USER,
    "1": AttachMode.USER,
    "true": AttachMode.USER,
    "yes": AttachMode.USER,
    "on": AttachMode.USER,
    "any": AttachMode.ANY,
    "off": AttachMode.OFF,
    "0": AttachMode.OFF,
    "false": AttachMode.OFF,
    "no": AttachMode.OFF,
    "deny": AttachMode.OFF,
}


@dataclass(frozen=True)
class ProcessTrust:
    """What the operating system says about a target process, relative to this one."""

    pid: int
    same_user: bool
    elevated: bool


def parse_mode(value: str | None) -> AttachMode:
    """Parse ``QTPY_MCP_ALLOW_ATTACH``; an unknown word is an error, not a silent default."""
    word = (value or "").strip().casefold()
    try:
        return _MODE_WORDS[word]
    except KeyError:
        raise ValueError(
            f"{ENV_ALLOW_ATTACH}={value!r} is not recognised; use 'user' (default), 'any' or 'off'"
        ) from None


def _inspect_windows(pid: int) -> ProcessTrust | None:
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined,unused-ignore]
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)  # type: ignore[attr-defined,unused-ignore]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    advapi32.OpenProcessToken.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    advapi32.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    advapi32.EqualSid.argtypes = [ctypes.c_void_p, ctypes.c_void_p]

    def open_token(process: int | None) -> int | None:
        token = wintypes.HANDLE()
        if not advapi32.OpenProcessToken(process, _TOKEN_QUERY, ctypes.byref(token)):
            return None
        return token.value

    def token_user(token: int) -> ctypes.Array[ctypes.c_char] | None:
        size = wintypes.DWORD()
        advapi32.GetTokenInformation(token, _TOKEN_USER, None, 0, ctypes.byref(size))
        if size.value == 0:
            return None
        buf = ctypes.create_string_buffer(size.value)
        if not advapi32.GetTokenInformation(token, _TOKEN_USER, buf, size, ctypes.byref(size)):
            return None
        return buf

    target = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not target:
        return None
    mine = kernel32.GetCurrentProcess()
    target_token: int | None = None
    my_token: int | None = None
    try:
        target_token = open_token(target)
        my_token = open_token(mine)
        if target_token is None or my_token is None:
            return None  # cannot even read its token: another user or higher integrity
        elevation = wintypes.DWORD()
        returned = wintypes.DWORD()
        if not advapi32.GetTokenInformation(
            target_token,
            _TOKEN_ELEVATION,
            ctypes.byref(elevation),
            ctypes.sizeof(elevation),
            ctypes.byref(returned),
        ):
            return None
        theirs, ours = token_user(target_token), token_user(my_token)
        if theirs is None or ours is None:
            return None
        # TOKEN_USER begins with a SID_AND_ATTRIBUTES whose first field is the SID pointer.
        their_sid = ctypes.cast(theirs, ctypes.POINTER(ctypes.c_void_p)).contents.value
        our_sid = ctypes.cast(ours, ctypes.POINTER(ctypes.c_void_p)).contents.value
        same = bool(advapi32.EqualSid(their_sid, our_sid))
        return ProcessTrust(pid=pid, same_user=same, elevated=bool(elevation.value))
    finally:
        for handle in (target_token, my_token, target):
            if handle:
                kernel32.CloseHandle(handle)


def _inspect_posix(pid: int) -> ProcessTrust | None:
    uid: int | None = None
    try:
        uid = os.stat(f"/proc/{pid}").st_uid  # Linux
    except OSError:
        uid = None
    if uid is None:
        try:
            out = subprocess.run(
                ["ps", "-o", "uid=", "-p", str(pid)],
                capture_output=True,
                text=True,
                check=True,
                timeout=5,
            ).stdout.strip()
            uid = int(out)
        except (OSError, subprocess.SubprocessError, ValueError):
            return None
    me = os.getuid()  # type: ignore[attr-defined,unused-ignore]
    return ProcessTrust(pid=pid, same_user=uid == me, elevated=uid == 0 and me != 0)


def inspect_process(pid: int) -> ProcessTrust | None:
    """Owner and elevation of ``pid``, or ``None`` when the OS will not say.

    ``None`` is treated as untrusted by the policy: if this process cannot read the target's
    token it is, in practice, another user's or an elevated process.
    """
    if os.name == "nt":
        return _inspect_windows(pid)
    return _inspect_posix(pid)


def check_attach_allowed(pid: int, environ: dict[str, str] | None = None) -> None:
    """Raise ``PermissionError`` with a user-facing message when the policy refuses ``pid``."""
    env = os.environ if environ is None else environ
    try:
        mode = parse_mode(env.get(ENV_ALLOW_ATTACH))
    except ValueError as exc:
        raise PermissionError(str(exc)) from exc
    if mode is AttachMode.OFF:
        raise PermissionError(
            f"Attach is disabled ({ENV_ALLOW_ATTACH}=off). Set it to 'user' to allow attaching "
            "to your own processes."
        )
    if mode is AttachMode.ANY:
        return
    trust = inspect_process(pid)
    if trust is None:
        raise PermissionError(
            f"Attach to pid {pid} blocked: could not read its owner or elevation, which usually "
            f"means another user's or an elevated process. Set {ENV_ALLOW_ATTACH}=any in the MCP "
            "server's environment to allow this."
        )
    if not trust.same_user:
        raise PermissionError(
            f"Attach to pid {pid} blocked: it belongs to another user. Set "
            f"{ENV_ALLOW_ATTACH}=any in the MCP server's environment to allow this."
        )
    if trust.elevated:
        raise PermissionError(
            f"Attach to pid {pid} blocked: it is running elevated (administrator/root). Set "
            f"{ENV_ALLOW_ATTACH}=any in the MCP server's environment to allow this."
        )
