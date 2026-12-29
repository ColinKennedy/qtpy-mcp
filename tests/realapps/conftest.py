"""Fixtures for the opt-in ``realapps`` suite: fetch, launch under the probe, connect."""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

from qtpy_mcp import registry
from qtpy_mcp.client import QtClient, QtClientError
from qtpy_mcp.client.launcher import launch_and_wait, terminate
from tests.realapps.fetch import App, FetchError, ensure_app, load_manifest

LAUNCHER = Path(__file__).with_name("qml_launcher.py")
STARTUP_TIMEOUT = 60.0
APPS = load_manifest() if sys.version_info >= (3, 11) else []


@dataclass
class RunningApp:
    """A launched real app and the client connected to it."""

    app: App
    client: QtClient
    qml_file: Path

    def hint(self, key: str) -> str:
        """Return the app's target for ``key``, skipping the test if it has none."""
        value = self.app.hints.get(key, "")

        if not value:
            pytest.skip(f"{self.app.name} has no `{key}` target in its start screen")

        return value

    def find_ref(self, class_name: str, *, text: str = "") -> str:
        """Return the ref of the first visible item matching, failing if none."""
        found = self.client.find_widget(class_name=class_name, text=text, visible_only=True)

        if not found["widgets"]:
            pytest.fail(
                f"{self.app.name}: no visible item with class_name={class_name!r}, text={text!r}"
            )

        return found["widgets"][0]["ref"]


# Looking the value up is part of this helper's job.
def pytest_collection_modifyitems(  # colint: ignore[API-002]
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    """Run only on request: ``-m realapps`` or ``QTPY_MCP_REALAPPS=1``."""
    # pytest calls this hook; there is no caller of ours to move this into.
    if os.environ.get("QTPY_MCP_REALAPPS") == "1" or "realapps" in str(  # colint: ignore[API-001]
        config.getoption("-m", default="")
    ):
        return

    skip = pytest.mark.skip(reason="opt-in: set QTPY_MCP_REALAPPS=1 or run `-m realapps`")

    for item in items:
        if "realapps" in item.keywords:
            item.add_marker(skip)


def _prepare_app(running: RunningApp) -> RunningApp:
    if running.app.name == "samegame":
        # The board's BoomBlock items are created when a new game starts.
        running.client.click(running.find_ref("Button", text="New Game"))

    return running


@pytest.fixture(scope="module", params=APPS, ids=[a.name for a in APPS])
def running_app(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[RunningApp]:
    """Launch each real app from the manifest and connect to it."""
    app: App = request.param

    try:
        qml_file = ensure_app(app)
    except FetchError as exc:
        pytest.skip(f"cannot fetch {app.name}: {exc}")

    os.environ[registry._ENV_DIR] = str(tmp_path_factory.mktemp("reg"))
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    try:
        launched = launch_and_wait(
            [
                sys.executable,
                str(LAUNCHER),
                app.mode,
                str(qml_file),
                app.style,
                *(["--initial", app.initial] if app.initial else []),
                *[a for spec in app.context for a in ("--context", spec)],
            ],
            name=f"realapp-{app.name}",
            cwd=str(qml_file.parent),
            timeout=STARTUP_TIMEOUT,
        )
    except QtClientError as exc:
        pytest.fail(f"{app.name} failed to launch under the probe: {exc}")

    client = QtClient.connect(launched.instance.id)

    try:
        yield _prepare_app(RunningApp(app, client, qml_file))
    finally:
        client.close()
        terminate(launched.process)
        os.environ.pop(registry._ENV_DIR, None)
