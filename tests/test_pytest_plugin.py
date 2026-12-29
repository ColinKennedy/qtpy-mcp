"""Tests for the ``qtpy_mcp.pytest_plugin`` fixtures and on-failure screenshot hook.

The fixtures are ``qtpy_mcp_launch`` and ``qtpy_mcp_settings_env``.

Registered as a ``pytest11`` entry point, so these fixtures are already available here with
no import — exactly what an installed ``qtpy-mcp`` gives any other test suite. The hook test
uses pytest's own ``pytester`` fixture to run a deliberately failing test in a subprocess,
so it can be exercised without failing this suite.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Protocol

import pytest

from qtpy_mcp import registry
from qtpy_mcp.client import QtClient

pytestmark = [pytest.mark.requires_socket, pytest.mark.qt]
pytest_plugins = ["pytester"]

ROOT = Path(__file__).resolve().parent.parent
CLIENT_APP = ROOT / "tests" / "fixtures" / "client_app.py"
STARTUP_TIMEOUT = 30.0


@pytest.fixture(autouse=True)
def _isolated_registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(registry._ENV_DIR, str(tmp_path / "reg"))
    monkeypatch.delenv("QTPY_MCP_PORT", raising=False)


class _Launch(Protocol):
    """The part of the ``qtpy_mcp_launch`` fixture used here."""

    def __call__(self, command: list[str], *, name: str, timeout: float) -> QtClient:
        """Launch ``command`` and attach to it."""


def test_settings_env_points_away_from_the_real_profile(
    qtpy_mcp_settings_env: dict[str, str], tmp_path: Path
) -> None:
    """Settings directories are created under the test's temporary path."""
    for value in qtpy_mcp_settings_env.values():
        assert value.startswith(str(tmp_path))
        assert Path(value).is_dir()


def test_launch_attaches_and_cleans_up_automatically(
    qtpy_mcp_launch: _Launch,
) -> None:
    """The fixture launches an app and attaches to it."""
    qt = qtpy_mcp_launch(
        [sys.executable, str(CLIENT_APP)], name="plugin-fixture-app", timeout=STARTUP_TIMEOUT
    )
    found = qt.find_widget(object_name="IncrementButton")
    assert found["count"] == 1
    # No manual close()/terminate() here: the fixture's teardown does both.


def test_failed_test_saves_a_screenshot_artifact(
    pytester: pytest.Pytester, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failing test leaves a screenshot in the artifacts directory."""
    artifacts = tmp_path / "artifacts"
    monkeypatch.setenv("QTPY_MCP_ARTIFACTS_DIR", str(artifacts))
    monkeypatch.setenv(registry._ENV_DIR, str(tmp_path / "reg2"))
    client_app = str(CLIENT_APP)
    timeout = STARTUP_TIMEOUT
    pytester.makepyfile(
        "import sys\n"
        f"CLIENT_APP = {client_app!r}\n"
        f"TIMEOUT = {timeout!r}\n"
        "\n"
        "def test_will_fail(qtpy_mcp_launch):\n"
        "    qt = qtpy_mcp_launch(\n"
        "        [sys.executable, CLIENT_APP], name='failing-app', timeout=TIMEOUT\n"
        "    )\n"
        "    qt.find_widget(object_name='IncrementButton')\n"
        "    assert False\n"
    )
    result = pytester.runpytest_subprocess(timeout=STARTUP_TIMEOUT + 30)
    result.assert_outcomes(failed=1)
    assert list(artifacts.glob("*.png")), f"no screenshot under {artifacts}"
