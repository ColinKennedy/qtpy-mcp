"""Per-user registry of running probes, so one MCP server can route to many apps.

Every instrumented app (Houdini, Blender, Maya, a standalone tool ...) binds a free
localhost port and drops a small JSON file here. The MCP server reads the directory,
verifies each entry is alive and routes tool calls to the instance the client picked.

Standard library only: this module is imported inside the host application.
Files are written atomically and, on POSIX, readable only by the current user because
they contain the instance's auth token.
"""

from __future__ import annotations

import contextlib
import ctypes
import ipaddress
import json
import logging
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path

from qtpy_mcp.json_types import JsonObject
from qtpy_mcp.reply_types import (
    InstanceDescription,
)

__all__ = [
    "ENV_TOKEN",
    "MIN_TOKEN_LENGTH",
    "InstanceInfo",
    "generate_token",
    "is_loopback",
    "list_instances",
    "match_instance",
    "pid_alive",
    "port_open",
    "register",
    "registry_dir",
    "resolve_token",
    "unregister",
]

_ENV_DIR = "QTPY_MCP_REGISTRY_DIR"
ENV_TOKEN = "QTPY_MCP_TOKEN"

logger = logging.getLogger(__name__)

#: Shortest token accepted from ``QTPY_MCP_TOKEN``; generated tokens carry 256 bits.
MIN_TOKEN_LENGTH = 16


_STALE_AFTER_SECONDS = 300.0


@dataclass
class InstanceInfo:
    """Everything needed to find and talk to one running probe."""

    id: str
    name: str
    pid: int
    port: int
    token: str = ""
    host: str = "127.0.0.1"
    binding: str = ""
    qt_version: str = ""
    python: str = ""
    exe: str = ""
    started_at: float = field(default_factory=time.time)
    extra: JsonObject = field(default_factory=dict)

    def to_json(self) -> str:
        """Serialize the instance for its registry file."""
        return json.dumps(asdict(self), indent=1)

    @classmethod
    # Looking the value up is part of this helper's job.
    def from_dict(cls, data: JsonObject) -> InstanceInfo:  # colint: ignore[API-002]
        """Build an instance from registry data, ignoring unknown keys."""
        known = set(cls.__dataclass_fields__)
        fields = {k: v for k, v in data.items() if k in known}

        return cls(**fields)  # type: ignore[arg-type]  # fields come from a trusted registry file

    def public(self) -> InstanceDescription:
        """Dict safe to show to a model/user (no auth token)."""
        return {
            "id": self.id,
            "name": self.name,
            "pid": self.pid,
            "port": self.port,
            "host": self.host,
            "binding": self.binding,
            "qt_version": self.qt_version,
            "python": self.python,
            "exe": self.exe,
            "started_at": self.started_at,
            "extra": self.extra,
        }


def generate_token() -> str:
    """A fresh URL-safe token with 256 bits of randomness."""
    return secrets.token_urlsafe(32)


def resolve_token(environ: dict[str, str] | None = None) -> str:
    """The probe's auth token: ``QTPY_MCP_TOKEN`` if long enough, else a fresh random one."""
    env = os.environ if environ is None else environ
    supplied = env.get(ENV_TOKEN, "")

    if not supplied:
        return generate_token()

    if len(supplied) < MIN_TOKEN_LENGTH:
        logger.warning(
            "'%s' is shorter than %d characters; ignoring it and generating a random token",
            ENV_TOKEN,
            MIN_TOKEN_LENGTH,
        )

        return generate_token()

    return supplied


def is_loopback(host: str) -> bool:
    """Whether ``host`` is a loopback address (``localhost`` or 127.0.0.0/8 or ::1)."""
    if host.casefold() == "localhost":
        return True

    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _icacls_command(path: Path, user: str) -> list[str]:
    """Build the command that leaves only the user with access."""
    domain = os.environ.get("USERDOMAIN")
    account = rf"{domain}\{user}" if domain else user

    # Drop inherited entries, then grant only the owner (inherited by files created inside).
    return ["icacls", str(path), "/inheritance:r", "/grant:r", f"{account}:(OI)(CI)F"]


def _restrict_to_owner(path: Path) -> None:
    """Limit ``path`` (a directory) to the current user: mode 0700, or an owner-only ACL.

    Best effort: a failure is logged, never raised, because the registry still works (the
    files are also created owner-only) and the host application must not crash over it.
    """
    if os.name != "nt":
        try:
            path.chmod(0o700)
        except OSError as exc:
            logger.warning("could not restrict '%s' to its owner: '%s'", path, exc)

        return

    user = os.environ.get("USERNAME")

    if not user:
        logger.warning("could not restrict '%s': USERNAME is not set", path)

        return

    cmd = _icacls_command(path, user)

    try:
        subprocess.run(cmd, check=True, capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("could not restrict '%s' to its owner with icacls: '%s'", path, exc)


def _owned_by_current_user(path: Path) -> bool:
    """POSIX: whether ``path`` belongs to us and is not group/world accessible."""
    if os.name == "nt":
        return True  # access is enforced by the directory ACL set in registry_dir()

    try:
        st = path.stat()
    except OSError:
        return False

    uid = os.getuid()  # type: ignore[attr-defined,unused-ignore]

    return st.st_uid == uid and not st.st_mode & 0o077


def _registry_base() -> Path:
    """Choose the registry folder before it is created."""
    override = os.environ.get(_ENV_DIR)

    if override:
        base = Path(override)
    elif sys.platform == "win32":
        root = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        base = Path(root) / "qtpy-mcp" / "instances"
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Caches" / "qtpy-mcp" / "instances"
    else:
        root = os.environ.get("XDG_RUNTIME_DIR") or os.environ.get("XDG_STATE_HOME")
        base = (
            Path(root) / "qtpy-mcp" / "instances"
            if root
            else (Path.home() / ".local" / "state" / "qtpy-mcp" / "instances")
        )

    return base


def registry_dir() -> Path:
    """Directory holding one ``<id>.json`` per live probe (created on demand)."""
    base = _registry_base()

    if not base.is_dir():
        base.mkdir(parents=True, exist_ok=True)
        _restrict_to_owner(base)

    return base


def _path_for(instance_id: str) -> Path:
    safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in instance_id)

    return registry_dir() / f"{safe}.json"


def register(info: InstanceInfo) -> Path:
    """Atomically write ``info`` to the registry (owner-only permissions)."""
    path = _path_for(info.id)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=".json")

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(info.to_json())

        with contextlib.suppress(OSError):
            Path(tmp).chmod(0o600)

        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            Path(tmp).unlink()

        raise

    return path


def unregister(instance_id: str) -> None:
    """Remove an instance's registry file (idempotent)."""
    with contextlib.suppress(OSError):
        _path_for(instance_id).unlink()


def _windows_pid_alive(pid: int) -> bool:
    """Ask Windows whether a process is still running."""
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined,unused-ignore]
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION

    if not handle:
        return False

    try:
        code = ctypes.c_ulong()
        ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))

        return bool(ok) and code.value == 259  # STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


def pid_alive(pid: int) -> bool:
    """Whether a process exists. Never signals the process (unsafe on Windows)."""
    if pid <= 0:
        return False

    if os.name == "nt":
        return _windows_pid_alive(pid)

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True

    return True


def port_open(host: str, port: int, timeout: float = 1.0) -> bool:
    """Whether something accepts TCP connections on ``host:port``."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def list_instances(
    *, prune: bool = True, connected: Mapping[str, tuple[str, int]] | None = None
) -> list[InstanceInfo]:
    """Live instances, oldest first. Skip dialing endpoints with an open RPC connection."""
    endpoints = connected if connected is not None else {}
    found: list[InstanceInfo] = []

    for path in sorted(registry_dir().glob("*.json")):
        if not _owned_by_current_user(path):
            logger.warning("ignoring registry entry '%s': not private to the current user", path)

            continue

        try:
            info = InstanceInfo.from_dict(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            continue  # half-written or foreign file: leave it alone

        if not is_loopback(info.host):
            logger.warning("ignoring registry entry '%s': host %r is not loopback", path, info.host)

            continue

        if not pid_alive(info.pid):
            if prune:
                with contextlib.suppress(OSError):
                    path.unlink()
        elif endpoints.get(info.id) == (info.host, info.port) or port_open(info.host, info.port):
            found.append(info)
        elif prune and time.time() - info.started_at > _STALE_AFTER_SECONDS:
            # Alive process but nothing listening for a long time: a recycled pid, or a probe
            # that shut down. A recent entry is only skipped, never deleted: a busy app (a
            # DCC in the middle of a long cook, say) may just be slow to accept this once.
            with contextlib.suppress(OSError):
                path.unlink()

    found.sort(key=lambda i: i.started_at)

    return found


def match_instance(instances: list[InstanceInfo], query: str) -> list[InstanceInfo]:
    """Instances matching ``query`` by exact id/name/pid, else unique-ish prefix/substring.

    Returns every candidate so callers can report ambiguity instead of guessing.
    """
    q = query.strip().casefold()

    if not q:
        return []

    exact = [i for i in instances if q in (i.id.casefold(), i.name.casefold(), str(i.pid))]

    if exact:
        return exact

    prefix = [i for i in instances if i.id.casefold().startswith(q)]

    if prefix:
        return prefix

    return [i for i in instances if q in i.id.casefold() or q in i.name.casefold()]
