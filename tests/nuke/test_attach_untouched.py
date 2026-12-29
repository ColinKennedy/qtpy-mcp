"""Attach to a Nuke that has never heard of qtpy-mcp: nothing of it in Nuke's environment.

The probe arrives through ``qt_attach`` only. Nuke ships no Qt.py and no Pillow, so the attach
step itself has to make Qt.py available in memory, and the probe has to start without Pillow.
"""

from __future__ import annotations

import os
from pathlib import Path

from mcp.types import CallToolResult

from qtpy_mcp import registry
from tests.nuke.conftest import ENV_VAR, NukeApp
from tests.real.conftest import text_of


def test_nuke_install_has_no_qtpy_mcp() -> None:
    """Nuke install has no qtpy mcp."""
    root = Path(os.environ[ENV_VAR])

    assert not list(root.rglob("qtpy_mcp"))


def test_attach_registers_nuke(nuke: NukeApp) -> None:
    """Attach registers Nuke."""
    assert any(instance.pid == nuke.pid for instance in registry.list_instances())
    assert str(nuke.pid) in text_of(nuke.harness.drive("qt_list_instances", {}))


def _assert_still_attached(nuke: NukeApp, result: CallToolResult) -> None:
    """The second attach succeeded and Nuke still answers."""
    assert not result.is_error, text_of(result)
    assert nuke.alive()
    assert nuke.text("qt_find_widget", class_name="QMainWindow")


def test_attach_twice_is_safe(nuke: NukeApp) -> None:
    """Attach twice is safe."""
    result = nuke.harness.drive("qt_attach", {"pid": nuke.pid, "timeout": 30})

    _assert_still_attached(nuke, result)


def test_attach_to_a_missing_pid_reports_why(nuke: NukeApp) -> None:
    """Attach to a missing PID reports why."""
    result = nuke.harness.drive("qt_attach", {"pid": 4_000_000, "timeout": 5})

    assert result.is_error
    assert "4000000" in text_of(result)


def test_probe_started_without_pillow(nuke: NukeApp) -> None:
    """Nuke has no Pillow, yet the probe runs and image diffs fall back to Qt's QImage."""
    assert "True" == nuke.py("__import__('importlib.util').util.find_spec('PIL') is None")

    result = nuke.call("qt_visual_diff", ref=nuke.ref(object_name="NukeMainWindow"), name="x")

    assert not result.is_error, text_of(result)


def test_host_is_nuke_and_tcl_runs(nuke: NukeApp) -> None:
    """Host is Nuke and Tcl runs."""
    assert '"nuke"' in nuke.text("qt_host", action="info")
    assert nuke.tcl("python nuke.NUKE_VERSION_STRING")
    assert nuke.py("nuke.NUKE_VERSION_MAJOR") != ""
