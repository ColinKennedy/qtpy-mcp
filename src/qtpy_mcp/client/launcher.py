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
import os
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass

from qtpy_mcp import registry
from qtpy_mcp.client.errors import QtClientError

__all__ = ["CapturedOutput", "LaunchResult", "launch_and_wait", "terminate"]

DEFAULT_TIMEOUT_SECONDS = 30.0
POLL_INTERVAL_SECONDS = 0.2


OUTPUT_MAX_LINES = 500
OUTPUT_TAIL_LINES = 40


class CapturedOutput:
    """The last ``OUTPUT_MAX_LINES`` lines a child wrote to stdout and stderr (merged).

    A background thread drains the pipe, so a chatty app can never block on a full pipe.
    """

    def __init__(self, process: subprocess.Popen[bytes]) -> None:
        self._lines: collections.deque[str] = collections.deque(maxlen=OUTPUT_MAX_LINES)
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

    def tail(self, lines: int = OUTPUT_TAIL_LINES, settle: float = 1.0) -> str:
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


def launch_and_wait(
    command: list[str] | str,
    name: str | None = None,
    cwd: str | None = None,
    env: dict[str, str] | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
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
        time.sleep(POLL_INTERVAL_SECONDS)

    terminate(proc)
    raise QtClientError(
        f"{args!r} started (pid {proc.pid}) but no probe named {watch_name!r} registered "
        f"within {timeout}s. It may not create a QApplication, may need QT_PREFERRED_BINDING "
        f"set, or qtpy-mcp's .pth hook is not installed in its Python environment.\n"
        f"Output:\n{output.tail()}"
    )


def terminate(process: subprocess.Popen[bytes], timeout: float = 10.0) -> None:
    """Terminate ``process`` (from :class:`LaunchResult`), escalating to kill if needed."""
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=timeout)
