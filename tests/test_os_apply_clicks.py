"""QTMCP-001 regression: repeated OS-level clicks on a dialog's Apply button all register.

The failure did not reproduce, so this guards it: the real-display check only runs where OS
input is allowed (a virtual display in CI); the cursor-readback retry has a fake-backend unit
test that runs everywhere.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest

from qtpy_mcp.probe import mouse, os_input
from qtpy_mcp.probe._qt import QtCore
from tests.real.conftest import os_input_allowed, platform

SCRIPT = Path(__file__).resolve().parent / "fixtures" / "os_apply_clicks.py"
CLICKS = 20


@pytest.mark.real
@pytest.mark.requires_socket
@pytest.mark.skipif(
    not os_input_allowed(),
    reason="real OS input only runs in CI on a virtual display "
    "(QTPY_MCP_REAL_OS_INPUT=1 and QTPY_MCP_REAL_PLATFORM=xcb)",
)
def test_repeated_os_clicks_on_apply_all_register() -> None:
    """Every real OS click on the Apply button is counted."""
    env = {**os.environ, "QT_QPA_PLATFORM": platform()}
    proc = subprocess.run(
        [sys.executable, "-X", "faulthandler", str(SCRIPT), str(CLICKS)],
        capture_output=True,
        text=True,
        timeout=90,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    counts = json.loads(proc.stdout.strip().splitlines()[-1])
    assert counts == {"clicks": CLICKS, "applied": CLICKS}


class _DriftingBackend(os_input.OsBackend):
    """Reports the cursor at a drifted spot for the first ``drift_moves`` moves."""

    name = "drifting"

    def __init__(self, drift_moves: int, readable: bool = True) -> None:
        self.drift_moves = drift_moves
        self.readable = readable
        self.moves: list[tuple[int, int]] = []
        self._pos = (0, 0)

    def move(self, x: int, y: int) -> None:
        self.moves.append((x, y))
        self._pos = (x + 3, y + 3) if len(self.moves) <= self.drift_moves else (x, y)

    def cursor_pos(self) -> tuple[int, int] | None:
        return self._pos if self.readable else None


@pytest.fixture(autouse=True)
def _no_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os_input, "pause", lambda seconds: None)


def test_cursor_readback_match_does_not_retry() -> None:
    """A cursor that lands correctly is moved once."""
    backend = _DriftingBackend(drift_moves=0)
    mouse.OsPointer(backend).move(QtCore.QPoint(10, 20))
    assert backend.moves == [(10, 20)]


def test_cursor_readback_drift_retries_once_and_recovers(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """One drift causes one retry, logged but not reported as a failure."""
    backend = _DriftingBackend(drift_moves=1)

    with caplog.at_level(logging.WARNING, logger=mouse.logger.name):
        mouse.OsPointer(backend).move(QtCore.QPoint(10, 20))

    assert backend.moves == [(10, 20), (10, 20)]
    assert any("retrying once" in r.getMessage() for r in caplog.records)
    assert not any("still at" in r.getMessage() for r in caplog.records)


def test_cursor_readback_gives_up_after_one_retry(caplog: pytest.LogCaptureFixture) -> None:
    """Persistent drift stops after one retry with a warning."""
    backend = _DriftingBackend(drift_moves=5)

    with caplog.at_level(logging.WARNING, logger=mouse.logger.name):
        mouse.OsPointer(backend).move(QtCore.QPoint(10, 20))

    assert len(backend.moves) == 2
    assert any("still at" in r.getMessage() for r in caplog.records)


def test_backend_without_readback_never_retries() -> None:
    """A backend that cannot read the cursor moves it once."""
    backend = _DriftingBackend(drift_moves=5, readable=False)
    mouse.OsPointer(backend).move(QtCore.QPoint(10, 20))
    assert backend.moves == [(10, 20)]
