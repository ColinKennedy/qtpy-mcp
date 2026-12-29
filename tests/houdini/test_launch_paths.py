"""Other ways to get the probe into Houdini, and what happens where there is no Qt app."""

from __future__ import annotations

import os
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from mcp.types import CallToolResult

from qtpy_mcp import registry
from tests.houdini.conftest import (
    FIXTURES,
    HoudiniApp,
    clean_environment,
    houdini_root,
    wait_for_main_window,
)
from tests.real.conftest import Harness, text_of

SOURCE = Path(__file__).resolve().parents[2] / "src"


@pytest.fixture
def startup_houdini(harness: Harness, _registry_dir: Path, tmp_path: Path) -> Iterator[HoudiniApp]:
    """A Houdini whose own start-up script (``456.py``) turns the probe on; no ``qt_attach``."""
    env = clean_environment(tmp_path / "prefs", _registry_dir, FIXTURES / "startup")
    env["QTPY_MCP_SRC"] = str(SOURCE)
    proc = subprocess.Popen(
        [str(houdini_root() / "bin" / "happrentice.exe")],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    app = HoudiniApp(harness, proc)

    yield app

    if app.proc.poll() is None:
        app.stop()


def test_startup_script_registers_the_probe_without_attach(startup_houdini: HoudiniApp) -> None:
    """Startup script registers the probe without attach."""
    wait_for_main_window(startup_houdini)

    deadline = time.monotonic() + 60
    names: list[str] = []

    while time.monotonic() < deadline:
        names = [i.name for i in registry.list_instances() if i.pid == startup_houdini.pid]

        if names:
            break

        time.sleep(1)

    assert ["houdini-startup"] == names
    assert "RE_Window" in startup_houdini.text("qt_list_windows")


def _attach_to_hython(harness: Harness, tmp_path: Path) -> CallToolResult:
    """Start an idle hython, try to attach to it, then kill it."""
    env = clean_environment(tmp_path / "prefs", Path(os.environ[registry._ENV_DIR]))
    proc = subprocess.Popen(
        [
            str(houdini_root() / "bin" / "hython.exe"),
            "-c",
            "import time; time.sleep(120)",
        ],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    try:
        time.sleep(15)  # let hython finish starting and license itself
        result = harness.drive("qt_attach", {"pid": proc.pid, "timeout": 20})
    finally:
        proc.kill()
        proc.wait(timeout=15)

    return result


def test_attach_to_hython_says_there_is_no_qt_application(harness: Harness, tmp_path: Path) -> None:
    """``hython`` is Houdini without a UI: no ``QApplication`` exists to attach to."""
    result = _attach_to_hython(harness, tmp_path)

    assert result.is_error
    assert "QApplication" in text_of(result) or "Qt" in text_of(result)
