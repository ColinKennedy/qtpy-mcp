"""qt_launch / launch_and_wait: start a Qt app with the probe already enabled, no code
change in the target, and route to it by the id or pid it registers with.
"""

from __future__ import annotations

import sys
from pathlib import Path

import anyio
import pytest

from qtpy_mcp import registry
from qtpy_mcp.server.launcher import LaunchError, launch_and_wait

pytestmark = [pytest.mark.requires_socket, pytest.mark.qt]

ROOT = Path(__file__).resolve().parent.parent
PLAIN_APP = ROOT / "tests" / "fixtures" / "plain_qt_app.py"
STARTUP_TIMEOUT = 30.0


def _cleanup(instance_id: str) -> None:
    import contextlib

    with contextlib.suppress(Exception):
        registry.unregister(instance_id)


def _kill(pid: int) -> None:
    import contextlib
    import os
    import signal

    with contextlib.suppress(OSError):
        os.kill(pid, signal.SIGTERM)


def test_launch_a_plain_qt_app_with_no_code_change() -> None:
    """The target script never imports qtpy_mcp and never calls install(); qt_launch alone
    makes it register a probe, via QTPY_MCP_PROBE=1 and the installed .pth hook."""

    async def run() -> None:
        result = await launch_and_wait(
            [sys.executable, str(PLAIN_APP)],
            name="launch-test-plain",
            timeout=STARTUP_TIMEOUT,
        )
        try:
            assert result.instance.name == "launch-test-plain"
            assert result.instance.pid > 0
            assert registry.pid_alive(result.instance.pid)
            # Routable by the id qt_launch reports, with no further setup.
            live = registry.list_instances()
            assert any(i.id == result.instance.id for i in live)
        finally:
            _cleanup(result.instance.id)
            _kill(result.instance.pid)

    anyio.run(run)


def test_launch_unknown_command_raises_launch_error() -> None:
    async def run() -> None:
        with pytest.raises(LaunchError):
            await launch_and_wait(
                ["definitely-not-a-real-executable-xyz"],
                name="launch-test-missing",
                timeout=2.0,
            )

    anyio.run(run)


def test_launch_times_out_if_nothing_registers() -> None:
    """A command that runs but never creates a Qt app (so never registers) times out."""

    async def run() -> None:
        with pytest.raises(LaunchError):
            await launch_and_wait(
                [sys.executable, "-c", "import time; time.sleep(10)"],
                name="launch-test-silent",
                timeout=1.5,
            )

    anyio.run(run)
