"""pytest plugin: launch a Qt app, attach a probe client, close it, per test.

Registered as a ``pytest11`` entry point (see ``pyproject.toml``), so installing
``qtpy-mcp`` is enough for these fixtures to be available in any test suite — no
``conftest.py`` import needed. Built entirely on ``qtpy_mcp.client`` (direct TCP to the
probe) and ``qtpy_mcp.client.launcher`` (a synchronous, self-contained launch-and-wait),
never on an MCP server or the MCP protocol.

Fixtures:

- ``qtpy_mcp_settings_env``: environment variables that point a launched app's QSettings
  (and similar user-config lookups) at a fresh per-test directory instead of real user
  config. See the docstring on that fixture for exactly what it isolates.
- ``qtpy_mcp_inprocess``: a ``qtpy_mcp.client.inprocess.InProcessQtClient`` for widgets and QML
  the test builds itself: no subprocess, no socket, headless (offscreen) by default.
- ``qtpy_mcp_launch``: a callable that starts a command, waits for its probe to register,
  and returns a connected ``QtClient``. Every app it starts is terminated and every client
  closed automatically at the end of the test.

A screenshot of each app still running at the time a test fails is written under
``test-artifacts/`` (configurable via ``QTPY_MCP_ARTIFACTS_DIR``) and linked from the
pytest failure report.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
from collections.abc import Generator, Iterator
from pathlib import Path

import pytest

from qtpy_mcp.client import QtClient
from qtpy_mcp.client.inprocess import InProcessQtClient
from qtpy_mcp.client.launcher import headless_default, headless_env, launch_and_wait, terminate
from qtpy_mcp.untyped import Factory

__all__ = [
    "pytest_runtest_makereport",
    "qtpy_mcp_inprocess",
    "qtpy_mcp_launch",
    "qtpy_mcp_settings_env",
]

_ARTIFACTS_DIR_ENV = "QTPY_MCP_ARTIFACTS_DIR"
_DEFAULT_ARTIFACTS_DIR = "test-artifacts"

# nodeid -> every QtClient still open for that test, so the failure hook can screenshot them.
_log = logging.getLogger(__name__)
_live_clients: dict[str, list[QtClient]] = {}


@pytest.fixture
def qtpy_mcp_settings_env(tmp_path: Path) -> dict[str, str]:
    """Env vars that redirect a launched app's ``QSettings``/config to a throwaway directory.

    ``QSettings`` with ``IniFormat`` (the default on Linux and macOS) reads config under
    ``$HOME`` / ``$XDG_CONFIG_HOME``; this points those at a fresh ``tmp_path`` subdirectory
    so one test's settings never leak into another's, or into the real user profile. Pass
    the result as ``env=`` to :func:`qtpy_mcp.client.launcher.launch_and_wait`, or merge it
    into the ``env`` argument given to the ``qtpy_mcp_launch`` fixture below (which does
    this automatically).

    Windows' *native* ``QSettings`` format stores in the real Windows registry, which no
    environment variable redirects — unaffected by this fixture. An app that wants clean
    settings on Windows too should call ``QSettings.setDefaultFormat(QSettings.IniFormat)``
    before creating any ``QSettings``, which then does honor ``APPDATA``/``LOCALAPPDATA``
    here.
    """
    home = tmp_path / "home"
    config = tmp_path / "config"
    data = tmp_path / "data"
    appdata = tmp_path / "appdata"
    local_appdata = tmp_path / "local-appdata"

    for d in (home, config, data, appdata, local_appdata):
        d.mkdir(parents=True, exist_ok=True)

    return {
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(config),
        "XDG_DATA_HOME": str(data),
        "APPDATA": str(appdata),
        "LOCALAPPDATA": str(local_appdata),
    }


@pytest.fixture
def qtpy_mcp_launch(
    request: pytest.FixtureRequest, qtpy_mcp_settings_env: dict[str, str]
) -> Iterator[Factory[QtClient]]:
    """A callable that launches an app, waits for its probe, and returns a ``QtClient``.

    ``launch(command, name=None, cwd=None, env=None, timeout=30.0, shell=False, headless=None)
    -> QtClient``

    Apps start **headless** by default (``QT_QPA_PLATFORM=offscreen``: no window on the
    desktop, no focus stolen, no real input), like a headless browser. Pass ``headless=False``
    for one launch, or set ``QTPY_MCP_HEADLESS=0``, to get real windows (needed only for
    ``input_mode="os"`` and native-window features). An explicit ``QT_QPA_PLATFORM`` always wins.

    Every app started this way is terminated, and every client closed, when the test ends
    — in reverse start order — whether the test passed or failed. ``qtpy_mcp_settings_env``
    is merged into each launch's environment automatically; pass ``env=`` to override or
    add to it for one particular launch.
    """
    started: list[tuple[QtClient, subprocess.Popen[bytes]]] = []
    clients = _live_clients.setdefault(request.node.nodeid, [])

    def launch(
        command: list[str] | str,
        *,
        name: str | None = None,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        timeout: float = 30.0,
        shell: bool = False,
        headless: bool | None = None,
    ) -> QtClient:
        merged_env = dict(qtpy_mcp_settings_env)

        if env:
            merged_env.update(env)

        merged_env = headless_env(
            headless_default(True) if headless is None else headless, merged_env
        )
        result = launch_and_wait(
            command, name=name, cwd=cwd, env=merged_env, timeout=timeout, shell=shell
        )
        client = QtClient.connect(result.instance.id)
        started.append((client, result.process))
        clients.append(client)

        return client

    try:
        yield launch
    finally:
        for client, process in reversed(started):
            try:
                client.close()
            except Exception:
                _log.warning("closing a test client failed", exc_info=True)

            try:
                terminate(process)
            except Exception:
                _log.warning("stopping a test app failed", exc_info=True)

        _live_clients.pop(request.node.nodeid, None)


@pytest.fixture
def qtpy_mcp_inprocess() -> Iterator[InProcessQtClient]:
    """Drive widgets/QML created inside the test process, without a subprocess or a desktop.

    Creates the ``QApplication`` on the offscreen platform if the test has not (headless
    unless ``QTPY_MCP_HEADLESS=0``), attaches a server-less probe and shuts it down after
    the test. Build and ``show()`` your widgets, then use the client like any other::

        def test_counter(qtpy_mcp_inprocess):
            window = make_window(); window.show()
            qt = qtpy_mcp_inprocess
            button = qt.find_widget(object_name="IncrementButton")["widgets"][0]["ref"]
            qt.click(button)
    """
    client = InProcessQtClient.create()

    try:
        yield client
    finally:
        client.close()


def _artifacts_dir(config: pytest.Config) -> Path:
    override = os.environ.get(_ARTIFACTS_DIR_ENV)
    base = Path(override) if override else Path(str(config.rootpath)) / _DEFAULT_ARTIFACTS_DIR
    base.mkdir(parents=True, exist_ok=True)

    return base


def _safe_name(nodeid: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", nodeid).strip("_") or "test"


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item, call: pytest.CallInfo[None]
) -> Generator[None, pytest.TestReport | None, pytest.TestReport | None]:
    """On a test failure, screenshot every app the ``qtpy_mcp_launch`` fixture still has open."""
    report = yield

    if report is None or report.when != "call" or not report.failed:
        return report

    clients = _live_clients.get(item.nodeid, [])

    if not clients:
        return report

    out_dir = _artifacts_dir(item.config)
    saved: list[str] = []

    for i, client in enumerate(clients):
        try:
            png = client.screenshot(full_window=True)
        except Exception:  # best-effort artifact: never masks the test's real failure
            continue

        path = out_dir / f"{_safe_name(item.nodeid)}-{i}.png"
        path.write_bytes(png)
        saved.append(str(path))

    if saved:
        report.sections.append(("qtpy-mcp screenshot(s) on failure", "\n".join(saved)))

    return report
