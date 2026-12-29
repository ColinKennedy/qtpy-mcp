"""qt_launch / qt_close through the MCP server, against real, separate Qt processes.

Uses the plain sample app in ``tests/fixtures/client_app.py`` (no qtpy_mcp import), so these
also prove a launched app needs no code change. They run on whatever binding the job
selects through ``QT_PREFERRED_BINDING``, like the rest of the Qt suite.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from qtpy_mcp import registry
from qtpy_mcp.client.errors import QtClientError
from qtpy_mcp.server import lifecycle, mcp_server
from qtpy_mcp.server.instances import InstanceManager
from tests.fakes import call, run

if TYPE_CHECKING:
    from qtpy_mcp.server.lifecycle import LaunchedApp


pytestmark = [pytest.mark.requires_socket, pytest.mark.qt]

FIXTURES = Path(__file__).resolve().parent / "fixtures"
CLIENT_APP = str(FIXTURES / "client_app.py")
STUBBORN_APP = str(FIXTURES / "stubborn_app.py")
STARTUP = 30.0


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv(registry._ENV_DIR, str(tmp_path / "reg"))
    monkeypatch.delenv("QTPY_MCP_PORT", raising=False)
    monkeypatch.delenv("QTPY_MCP_TOKEN", raising=False)
    monkeypatch.setattr(mcp_server, "instance_manager", InstanceManager())

    yield
    lifecycle.stop_all()


def _instance_id(text: str) -> str:
    """The id out of ``Started <id> (pid ...``."""
    return text.split()[1]


def test_launch_drive_close_and_it_is_gone() -> None:
    """An app can be launched, queried and closed, after which it is gone."""

    async def main() -> tuple[str, str, str, str]:
        started, err = await call(
            "qt_launch", {"command": [sys.executable, CLIENT_APP], "startup_timeout": STARTUP}
        )
        assert not err, started
        listed, _ = await call("qt_list_instances")
        found, err = await call("qt_find_widget", {"object_name": "IncrementButton"})
        assert not err, found
        closed, err = await call("qt_close", {"instance": _instance_id(started)})
        assert not err, closed
        after, _ = await call("qt_list_instances")

        return started, listed, closed, after

    started, listed, closed, after = run(main)
    instance_id = _instance_id(started)
    assert instance_id in listed
    assert f"Closed {instance_id} (quit)" in closed
    assert instance_id not in after
    assert "No running Qt app" in after
    assert lifecycle.launched(instance_id) is None


def test_args_name_binding_and_offscreen_options() -> None:
    """Name, arguments, binding and offscreen options reach the launched app."""
    # NOTE: Qt is optional; importing here lets this module load without a binding.
    import Qt

    async def main() -> str:
        text, err = await call(
            "qt_launch",
            {
                "command": [sys.executable],
                "args": [CLIENT_APP],
                "name": "opts-app",
                "binding": Qt.__binding__,
                "offscreen": True,
                "startup_timeout": STARTUP,
            },
        )
        assert not err, text

        return text

    text = run(main)
    assert _instance_id(text).startswith("opts-app")


def test_env_binding_and_offscreen_are_merged_with_env_winning() -> None:
    """An explicit environment variable beats the binding and offscreen options."""
    env = lifecycle.build_env({"QT_QPA_PLATFORM": "minimal", "X": "1"}, "pyside6", True)
    assert {"QT_PREFERRED_BINDING": "PySide6", "QT_QPA_PLATFORM": "minimal", "X": "1"} == env
    assert {} == lifecycle.build_env(None, None, False)

    with pytest.raises(QtClientError, match="binding must be one of"):
        lifecycle.build_env(None, "tk", False)


def test_command_string_is_split_and_args_appended() -> None:
    """A command string is split, extra args appended, and empty refused."""
    assert ["python", "-u", "app.py", "--x"] == lifecycle.build_command("python -u app.py", ["--x"])

    with pytest.raises(QtClientError, match="empty"):
        lifecycle.build_command("", None)


def test_crashed_app_reports_exit_code_and_its_output() -> None:
    """A crash at startup reports the exit code and the app's output."""
    script = "import sys; print('boom: no display'); sys.exit(3)"

    async def main() -> tuple[str, bool]:
        return await call(
            "qt_launch", {"command": [sys.executable, "-c", script], "startup_timeout": 10}
        )

    text, is_error = run(main)
    assert is_error
    assert "exited (code 3)" in text
    assert "boom: no display" in text


def test_never_registering_app_times_out_with_output_and_is_stopped() -> None:
    """An app that never registers is stopped and its output reported."""
    script = "import time; print('hello from app', flush=True); time.sleep(60)"

    async def main() -> tuple[str, bool]:
        return await call(
            "qt_launch", {"command": [sys.executable, "-c", script], "startup_timeout": 1.5}
        )

    text, is_error = run(main)
    assert is_error
    assert "no probe named" in text
    assert "hello from app" in text


def test_missing_executable_is_a_clear_error(tmp_path: Path) -> None:
    """A command that does not exist gives a readable error."""

    async def main() -> tuple[str, bool]:
        return await call("qt_launch", {"command": [str(tmp_path / "no-such-app")]})

    text, is_error = run(main)
    assert is_error
    assert "Could not start" in text


@pytest.mark.slow
def test_close_of_a_stuck_app_needs_force() -> None:
    """An app that ignores close is only terminated with ``force``."""

    async def main() -> tuple[str, bool, str, bool]:
        started, err = await call(
            "qt_launch", {"command": [sys.executable, STUBBORN_APP], "startup_timeout": STARTUP}
        )
        assert not err, started
        target = _instance_id(started)
        soft, soft_err = await call("qt_close", {"instance": target, "timeout": 1.5})
        hard, hard_err = await call("qt_close", {"instance": target, "timeout": 1.5, "force": True})
        assert not hard_err, hard

        return soft, soft_err, hard, hard_err

    soft, soft_err, hard, _ = run(main)
    assert soft_err
    assert "did not exit" in soft
    assert "force=True" in soft
    assert "(terminated)" in hard
    assert "stubborn-app ready" in hard  # the app's captured output comes back


def test_force_is_refused_for_apps_this_server_did_not_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``force`` cannot kill an app this server did not launch."""
    # NOTE: Qt is optional; this module must load without it.
    from tests.fakes import probes

    monkeypatch.setattr(registry, "pid_alive", lambda pid: True)  # fake probes, fake pids

    async def main() -> tuple[str, bool]:
        async with probes(("other", 4242)):
            return await call("qt_close", {"force": True})

    text, is_error = run(main)
    assert is_error
    assert "not started by qt_launch" in text


def _assert_only_kept_alive(doomed: LaunchedApp, kept: LaunchedApp) -> None:
    """Assert only the keep-alive app is still running and registered."""
    assert doomed.process.poll() is not None
    assert kept.process.poll() is None
    assert [kept.instance.id] == [i.id for i in registry.list_instances()]


def test_server_exit_stops_launched_apps_but_not_keep_alive_ones() -> None:
    """Server exit stops launched apps except those marked keep-alive."""
    doomed = lifecycle.launch([sys.executable, CLIENT_APP], name="doomed", timeout=STARTUP)
    kept = lifecycle.launch(
        [sys.executable, CLIENT_APP], name="kept", timeout=STARTUP, keep_alive=True
    )

    try:
        # NOTE: Qt is optional; this module must load without it.
        from qtpy_mcp.client.launcher import terminate

        lifecycle.stop_all()
        _assert_only_kept_alive(doomed, kept)
    finally:
        terminate(kept.process)
        registry.unregister(kept.instance.id)
