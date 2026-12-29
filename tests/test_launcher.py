"""Error paths of ``qtpy_mcp.client.launcher.launch_and_wait``.

These are not covered by the successful launch in tests/test_client.py (unknown command,
nothing ever registers).
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from qtpy_mcp import registry
from qtpy_mcp.client.errors import QtClientError
from qtpy_mcp.client.launcher import launch_and_wait

pytestmark = [pytest.mark.requires_socket, pytest.mark.qt]


@pytest.fixture(autouse=True)
def _isolated_registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(registry._ENV_DIR, str(tmp_path / "reg"))
    monkeypatch.delenv("QTPY_MCP_PORT", raising=False)


def test_unknown_command_raises(tmp_path: Path) -> None:
    """A missing executable raises ``QtClientError``."""
    with pytest.raises(QtClientError):
        launch_and_wait(
            [str(tmp_path / "definitely-not-a-real-executable-xyz")],
            name="launch-test-missing",
            timeout=2.0,
        )


def test_times_out_if_nothing_registers() -> None:
    """A command that runs but never creates a Qt app (so never registers) times out."""
    with pytest.raises(QtClientError):
        launch_and_wait(
            [sys.executable, "-c", "import time; time.sleep(10)"],
            name="launch-test-silent",
            timeout=1.5,
        )


def test_exiting_before_registering_raises_with_the_exit_code() -> None:
    """An early exit raises with the process's exit code."""
    with pytest.raises(QtClientError, match=r"exited \(code 7\)"):
        launch_and_wait(
            [sys.executable, "-c", "import sys; sys.exit(7)"],
            name="launch-test-exit",
            timeout=5.0,
        )
