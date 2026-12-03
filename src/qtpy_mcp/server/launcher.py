"""Launch a Qt app with the probe pre-enabled, and wait for it to register.

This gives "control a Qt app by process id" for anything started *through* this tool,
without touching an already-running, un-instrumented process. To attach to a process that
is already running, use ``qt_attach`` (Frida) instead.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import time
import uuid
from dataclasses import dataclass

from mcp.server.mcpserver.exceptions import ToolError

from qtpy_mcp import registry

__all__ = ["LaunchError", "LaunchResult", "launch_and_wait"]

DEFAULT_TIMEOUT_SECONDS = 30.0
POLL_INTERVAL_SECONDS = 0.2


class LaunchError(ToolError):
    """The command could not be started, or never registered a probe in time."""


@dataclass
class LaunchResult:
    instance: registry.InstanceInfo
    launch_pid: int
    """pid of the process this call started (may differ from ``instance.pid`` if the
    command is a shim, e.g. a Windows ``.bat`` or a shell wrapper around the real app)."""


def _env_for(name: str | None, extra_env: dict[str, str] | None) -> dict[str, str]:
    env = dict(os.environ)
    env["QTPY_MCP_PROBE"] = "1"
    if name:
        env["QTPY_MCP_NAME"] = name
    if extra_env:
        env.update(extra_env)
    return env


async def launch_and_wait(
    command: list[str] | str,
    name: str | None = None,
    cwd: str | None = None,
    env: dict[str, str] | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    shell: bool = False,
) -> LaunchResult:
    """Start ``command`` with ``QTPY_MCP_PROBE=1`` set, and wait for it to register.

    ``name`` becomes ``QTPY_MCP_NAME`` (and so the instance's id prefix); a random one is
    used if omitted, so the new instance can be told apart from any already running.
    Only finds an app that itself imports ``qtpy_mcp.probe`` (directly, or because some
    import in its startup path pulls it in — this is exactly what ``QTPY_MCP_PROBE=1``
    enables for any app, with no code change). A plain Qt app with no such import never
    installs the probe and this will time out; use ``qtpy_mcp.probe.install()`` in it, or
    launch it through this tool from a Python environment that has ``qtpy-mcp`` installed.
    """
    watch_name = name or f"launch-{uuid.uuid4().hex[:8]}"
    full_env = _env_for(watch_name, env)
    args = command if isinstance(command, list) else [command]

    before = {i.id for i in registry.list_instances()}
    try:
        proc = subprocess.Popen(
            args,
            cwd=cwd,
            env=full_env,
            shell=shell,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        raise LaunchError(f"Could not start {args!r}: {exc}") from exc

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise LaunchError(
                f"{args!r} exited (code {proc.returncode}) before a probe registered. "
                "It may not import qtpy_mcp.probe at all, or may need "
                "QT_PREFERRED_BINDING set."
            )
        for info in registry.list_instances():
            if info.id not in before and info.name == watch_name and registry.pid_alive(info.pid):
                return LaunchResult(instance=info, launch_pid=proc.pid)
        await asyncio.sleep(POLL_INTERVAL_SECONDS)

    raise LaunchError(
        f"{args!r} started (pid {proc.pid}) but no probe named {watch_name!r} registered "
        f"within {timeout}s. It may not create a QApplication, or needs "
        f"QT_PREFERRED_BINDING set, or qtpy-mcp is not installed in its Python."
    )
