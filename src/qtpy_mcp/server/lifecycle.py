"""Apps started by ``qt_launch``: tracked so ``qt_close`` and server exit can stop them."""

from __future__ import annotations

import atexit
import os
import shlex
import subprocess
from dataclasses import dataclass

from qtpy_mcp import registry
from qtpy_mcp.client.errors import QtClientError
from qtpy_mcp.client.launcher import (
    CapturedOutput,
    LaunchResult,
    headless_default,
    launch_and_wait,
    launch_qml_and_wait,
    terminate,
)

__all__ = [
    "BINDINGS",
    "LaunchedApp",
    "build_command",
    "build_env",
    "forget",
    "launch",
    "launch_qml",
    "launched",
    "stop_all",
]

BINDINGS = {
    "pyside2": "PySide2",
    "pyside6": "PySide6",
    "pyqt5": "PyQt5",
    "pyqt6": "PyQt6",
}


_apps: dict[str, LaunchedApp] = {}


@dataclass
class LaunchedApp:
    """One process started by ``qt_launch``."""

    instance: registry.InstanceInfo
    process: subprocess.Popen[bytes]
    output: CapturedOutput
    keep_alive: bool


def launched(instance_id: str) -> LaunchedApp | None:
    """Return the app this server launched under the instance id, if any."""
    return _apps.get(instance_id)


def forget(instance_id: str) -> None:
    """Forget a launched app."""
    _apps.pop(instance_id, None)


def _split_command(command: list[str] | str) -> list[str]:
    """Turn a command string or list into arguments."""
    if isinstance(command, list):
        argv = list(command)
    else:
        argv = shlex.split(command, posix=os.name != "nt")

    if not argv:
        raise QtClientError("command is empty")

    return argv


def build_command(command: list[str] | str, args: list[str] | None) -> list[str]:
    """``command`` as an argv list (a string is split like a shell would) plus ``args``."""
    argv = _split_command(command)

    return [*argv, *(args or [])]


def _require_binding(binding: str) -> str:
    """Return the canonical binding name."""
    canonical = BINDINGS.get(binding.lower())

    if canonical is None:
        raise QtClientError(f"binding must be one of {sorted(BINDINGS.values())}, got {binding!r}")

    return canonical


def _environment_overrides(binding: str | None, offscreen: bool) -> dict[str, str]:
    """Build the environment variables for the binding and display choices."""
    merged: dict[str, str] = {}

    if binding:
        canonical = _require_binding(binding)

        merged["QT_PREFERRED_BINDING"] = canonical

    if offscreen or headless_default(False):
        merged["QT_QPA_PLATFORM"] = "offscreen"

    return merged


def build_env(env: dict[str, str] | None, binding: str | None, offscreen: bool) -> dict[str, str]:
    """Extra environment for the child: ``binding`` and ``offscreen`` first, ``env`` wins."""
    merged = _environment_overrides(binding, offscreen)

    merged.update(env or {})

    return merged


def launch(
    command: list[str] | str,
    *,
    args: list[str] | None = None,
    name: str | None = None,
    cwd: str | None = None,
    env: dict[str, str] | None = None,
    timeout: float = 30.0,
    binding: str | None = None,
    offscreen: bool = False,
    keep_alive: bool = False,
) -> LaunchedApp:
    """Start the app (blocking), wait for its probe, and track it. Raises ``QtClientError``."""
    result: LaunchResult = launch_and_wait(
        build_command(command, args),
        name=name,
        cwd=cwd,
        env=build_env(env, binding, offscreen),
        timeout=timeout,
    )
    app = LaunchedApp(result.instance, result.process, result.output, keep_alive)
    _apps[app.instance.id] = app

    return app


def launch_qml(
    qml: str,
    *,
    mode: str = "engine",
    initial: str | dict[str, object] | None = None,
    style: str | None = None,
    context: list[str] | None = None,
    name: str | None = None,
    cwd: str | None = None,
    env: dict[str, str] | None = None,
    timeout: float = 30.0,
    binding: str | None = None,
    offscreen: bool = False,
    keep_alive: bool = False,
) -> LaunchedApp:
    """Like :func:`launch`, for a bare ``.qml`` file. Raises ``QtClientError``."""
    result = launch_qml_and_wait(
        qml,
        mode=mode,
        initial=initial,
        style=style,
        context=context,
        name=name,
        cwd=cwd,
        env=build_env(env, binding, offscreen),
        timeout=timeout,
    )
    app = LaunchedApp(result.instance, result.process, result.output, keep_alive)
    _apps[app.instance.id] = app

    return app


def stop_all() -> None:
    """Terminate every tracked app that was not launched with ``keep_alive``."""
    for app in list(_apps.values()):
        if not app.keep_alive:
            terminate(app.process, timeout=5.0)
            registry.unregister(app.instance.id)

    _apps.clear()


# Uses, or must run after, a definition above it, so it cannot move up.
atexit.register(stop_all)  # colint: ignore[STY-004]
