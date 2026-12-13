"""Run a crash regression in a fresh interpreter and preserve failure evidence."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest

logger = logging.getLogger(__name__)


def run_native_case(
    script: Path, *args: str, timeout: float = 100
) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    env.setdefault("QT_QUICK_BACKEND", "software")
    # Request Python stacks before subprocess.run enforces its hard deadline.
    env["QTPY_MCP_TEST_STACK_AFTER"] = str(timeout * 0.85)
    command = [sys.executable, "-X", "faulthandler", str(script), *args]
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=timeout, env=env, check=False
        )
    except subprocess.TimeoutExpired as exc:
        logger.error("Native regression %r timed out after %ss", command, timeout)
        pytest.fail(
            f"{command!r} timed out after {timeout}s\n"
            f"stdout:\n{exc.stdout!r}\nstderr:\n{exc.stderr!r}",
            pytrace=False,
        )
    diagnostics = (
        f"{command!r} exited with {result.returncode:#x}\n"
        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    )
    assert result.returncode == 0, diagnostics
    stderr = result.stderr.lower()
    assert "fatal python error" not in stderr, diagnostics
    assert "windows fatal exception" not in stderr, diagnostics
    return result
