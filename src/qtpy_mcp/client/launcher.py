"""Minimal, synchronous launch-and-wait-for-registration helper.

``src/qtpy_mcp/server/launcher.py`` (PR3's async ``launch_and_wait``, built for the
``qt_launch`` MCP tool) is not on this branch — see
``git log --all --oneline -- src/qtpy_mcp/server/launcher.py`` (it lives on
``pr3-launch``). This is a self-contained, synchronous equivalent for the pytest plugin and
codegen here, with no dependency on an event loop or an MCP server: it starts a command
with ``QTPY_MCP_PROBE=1`` set and polls the registry (the same one ``qtpy_mcp.registry``
and ``tests/test_multiprocess.py`` use) until a probe named after this launch registers —
mirroring ``tests/test_multiprocess.py``'s ``_wait_registered``.
"""

from __future__ import annotations

import collections
import json
import os
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass

from qtpy_mcp import registry
from qtpy_mcp.client.errors import QtClientError

__all__ = [
    "CapturedOutput",
    "LaunchResult",
    "headless_default",
    "headless_env",
    "launch_and_wait",
    "launch_qml_and_wait",
    "qml_command",
    "terminate",
]

_DEFAULT_TIMEOUT_SECONDS = 30.0
_POLL_INTERVAL_SECONDS = 0.2


_OUTPUT_MAX_LINES = 500
_OUTPUT_TAIL_LINES = 40


_HEADLESS_ENV = "QTPY_MCP_HEADLESS"
_OFFSCREEN_PLATFORM = "offscreen"
_FALSE = {"0", "false", "no", "off", ""}


_QML_MODES = ("engine", "view")


class CapturedOutput:
    """The last ``OUTPUT_MAX_LINES`` lines a child wrote to stdout and stderr (merged).

    A background thread drains the pipe, so a chatty app can never block on a full pipe.
    """

    def __init__(self, process: subprocess.Popen[bytes]) -> None:
        """Start collecting output from the launched process."""
        self._lines: collections.deque[str] = collections.deque(maxlen=_OUTPUT_MAX_LINES)
        self._thread = threading.Thread(
            target=self._drain, args=(process,), name="qtpy-mcp-output", daemon=True
        )
        self._thread.start()

    def _drain(self, process: subprocess.Popen[bytes]) -> None:
        stream = process.stdout

        if stream is None:
            return

        for raw in stream:
            self._lines.append(raw.decode(errors="replace").rstrip("\r\n"))

    def tail(self, lines: int = _OUTPUT_TAIL_LINES, settle: float = 1.0) -> str:
        """The last ``lines`` lines; waits up to ``settle`` s for a finished child's pipe."""
        self._thread.join(timeout=settle)

        return "\n".join(list(self._lines)[-lines:])


@dataclass
class LaunchResult:
    """What came back from launching an app and waiting for its probe to register."""

    instance: registry.InstanceInfo
    process: subprocess.Popen[bytes]
    """The process this call started (its pid may differ from ``instance.pid`` if the
    command is a shim, e.g. a Windows venv launcher around the real interpreter)."""
    output: CapturedOutput
    """Captured stdout and stderr of the process."""


def headless_default(fallback: bool) -> bool:
    """Whether to launch headless: ``QTPY_MCP_HEADLESS`` if set, else ``fallback``.

    ``1/true/yes/on`` force headless, ``0/false/no/off`` force a real window.
    """
    raw = os.environ.get(_HEADLESS_ENV)

    if raw is None:
        return fallback

    return raw.strip().lower() not in _FALSE


def headless_env(headless: bool, env: dict[str, str] | None = None) -> dict[str, str]:
    """``env`` plus ``QT_QPA_PLATFORM=offscreen`` when headless and no platform is chosen yet.

    The offscreen platform shows no window and never touches the desktop's focus or input
    (the way a headless browser works); an explicit ``QT_QPA_PLATFORM`` in ``env`` or in this
    process's environment is respected.
    """
    merged = dict(env or {})

    if headless and "QT_QPA_PLATFORM" not in merged and "QT_QPA_PLATFORM" not in os.environ:
        merged["QT_QPA_PLATFORM"] = _OFFSCREEN_PLATFORM

    return merged


def launch_and_wait(
    command: list[str] | str,
    name: str | None = None,
    cwd: str | None = None,
    env: dict[str, str] | None = None,
    timeout: float = _DEFAULT_TIMEOUT_SECONDS,
    shell: bool = False,
) -> LaunchResult:
    """Start ``command`` with ``QTPY_MCP_PROBE=1`` set and block until its probe registers.

    ``name`` becomes ``QTPY_MCP_NAME`` (and so the instance id prefix); a random one is used
    if omitted, so this launch's instance can be told apart from any other already running.
    Only finds an app that itself imports ``qtpy_mcp.probe`` — directly, or because the
    ``qtpy_mcp_probe.pth`` hook a normal ``pip install qtpy-mcp`` places does it for any app
    when ``QTPY_MCP_PROBE=1`` is set (see ``qtpy_mcp.probe.install``/``_auto_hook``). A Qt
    app in an environment without that ``.pth`` hook, or one that never creates a
    ``QApplication``, will time out; call ``qtpy_mcp.probe.install()`` in it instead.

    Raises :class:`QtClientError` if the command cannot start, exits before registering, or
    never registers within ``timeout`` seconds (the process is terminated in that case).
    """
    watch_name = name or f"launch-{uuid.uuid4().hex[:8]}"
    full_env = dict(os.environ)
    full_env["QTPY_MCP_PROBE"] = "1"
    full_env["QTPY_MCP_NAME"] = watch_name

    if env:
        full_env.update(env)

    args = command if isinstance(command, list) else [command]

    before = {i.id for i in registry.list_instances()}

    try:
        proc = subprocess.Popen(
            args,
            cwd=cwd,
            env=full_env,
            shell=shell,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
    except OSError as exc:
        raise QtClientError(f"Could not start {args!r}: {exc}") from exc

    output = CapturedOutput(proc)

    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise QtClientError(
                f"{args!r} exited (code {proc.returncode}) before a probe registered.\n"
                f"Output:\n{output.tail()}"
            )

        for info in registry.list_instances():
            if info.id not in before and info.name == watch_name and registry.pid_alive(info.pid):
                return LaunchResult(instance=info, process=proc, output=output)

        time.sleep(_POLL_INTERVAL_SECONDS)

    terminate(proc)

    raise QtClientError(
        f"{args!r} started (pid {proc.pid}) but no probe named {watch_name!r} registered "
        f"within {timeout}s. It may not create a QApplication, may need QT_PREFERRED_BINDING "
        f"set, or qtpy-mcp's .pth hook is not installed in its Python environment.\n"
        f"Output:\n{output.tail()}"
    )


def _initial_json(initial: str | dict[str, object] | None) -> str:
    """Return the initial properties as JSON object text, rejecting anything else."""
    if isinstance(initial, dict):
        initial_text = json.dumps(initial)
    elif initial:
        try:
            parsed = json.loads(initial)
        except json.JSONDecodeError as exc:
            raise QtClientError(f"initial is not valid JSON: {exc}") from exc

        if not isinstance(parsed, dict):
            raise QtClientError("initial must be a JSON object of property names to values")

        initial_text = initial
    else:
        initial_text = "{}"

    return initial_text


def _split_context_spec(spec: str) -> str:
    """Return the file part of a ``Name=file.qml`` context entry."""
    name, sep, rel = spec.partition("=")

    if not sep or not name.isidentifier() or not rel:
        raise QtClientError(f"context entries look like Name=file.qml, got {spec!r}")

    return rel


def qml_command(
    qml: str,
    mode: str = "engine",
    initial: str | dict[str, object] | None = None,
    style: str | None = None,
    context: list[str] | None = None,
    cwd: str | None = None,
) -> tuple[list[str], dict[str, str]]:
    """The argv and extra environment that run ``qml`` through ``qtpy_mcp._qml_launcher``.

    ``mode`` is ``"engine"`` (``QQmlApplicationEngine``: the file's root is a ``Window`` or
    ``ApplicationWindow``) or ``"view"`` (``QQuickView``: the root is an ``Item``).
    ``initial`` (a JSON object, or a dict) sets the root's initial properties, ``style``
    the Quick Controls style, and ``context`` is a list of ``Name=file.qml`` entries (paths
    relative to the QML file) exposed to it as context properties. A relative ``qml`` is
    resolved against ``cwd``. Raises :class:`QtClientError` for a bad argument or a missing
    file, before anything is started.
    """
    if mode not in _QML_MODES:
        raise QtClientError(f"mode must be 'engine' or 'view', got {mode!r}")

    path = os.path.join(cwd, qml) if cwd else qml
    path = os.path.abspath(path)

    if not os.path.isfile(path):
        raise QtClientError(f"QML file not found: {path}")

    initial_text = _initial_json(initial)

    argv = [sys.executable, "-m", "qtpy_mcp._qml_launcher", mode, path, "--initial", initial_text]

    for spec in context or []:
        rel = _split_context_spec(spec)

        if not os.path.isfile(os.path.join(os.path.dirname(path), rel)):
            raise QtClientError(f"context file {rel!r} not found next to {path}")

        argv += ["--context", spec]

    # The launcher installs the probe itself once the QML has loaded. Turning the automatic
    # hook off keeps an app whose QML fails from registering for a moment first.
    # Qt logs to stderr only on request on Windows: without it console.log() and QML
    # warnings would not reach the captured output.
    extra = {"QTPY_MCP_PROBE": "0", "QT_FORCE_STDERR_LOGGING": "1"}

    if style:
        extra["QT_QUICK_CONTROLS_STYLE"] = style

    return argv, extra


def launch_qml_and_wait(
    qml: str,
    mode: str = "engine",
    initial: str | dict[str, object] | None = None,
    style: str | None = None,
    context: list[str] | None = None,
    name: str | None = None,
    cwd: str | None = None,
    env: dict[str, str] | None = None,
    timeout: float = _DEFAULT_TIMEOUT_SECONDS,
) -> LaunchResult:
    """Run a bare ``.qml`` file (see :func:`qml_command`) and wait for its probe to register.

    Like :func:`launch_and_wait`. A QML load error, or QtQuick missing, makes the launcher
    exit non-zero, and the :class:`QtClientError` carries its message in the output.
    """
    argv, extra = qml_command(qml, mode, initial, style, context, cwd)

    return launch_and_wait(argv, name=name, cwd=cwd, env={**extra, **(env or {})}, timeout=timeout)


def terminate(process: subprocess.Popen[bytes], timeout: float = 10.0) -> None:
    """Terminate ``process`` (from :class:`LaunchResult`), escalating to kill if needed."""
    # Safe to call in any state is this function's contract.
    if process.poll() is not None:  # colint: ignore[API-001]
        return

    process.terminate()

    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=timeout)
