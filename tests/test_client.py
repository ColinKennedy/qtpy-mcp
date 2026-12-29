"""qtpy_mcp.client against a real, separate Qt process.

Same end-to-end proof as tests/test_multiprocess.py (a real subprocess, not a fake probe),
but driving ``qtpy_mcp.client`` directly instead of going through MCP tools, and launched
with ``qtpy_mcp.client.launcher.launch_and_wait`` instead of already running — exactly the
pattern a hand-written or generated pytest file (``qtpy_mcp.client.codegen``) uses.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from qtpy_mcp import registry
from qtpy_mcp.client import AsyncQtClient, QtClient, QtClientError
from qtpy_mcp.client.launcher import launch_and_wait, terminate
from tests import flaky

pytestmark = [pytest.mark.requires_socket, pytest.mark.qt]

ROOT = Path(__file__).resolve().parent.parent
CLIENT_APP = ROOT / "tests" / "fixtures" / "client_app.py"
STARTUP_TIMEOUT = 30.0


@pytest.fixture(autouse=True)
def _isolated_registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(registry._ENV_DIR, str(tmp_path / "reg"))
    monkeypatch.delenv("QTPY_MCP_PORT", raising=False)


@pytest.fixture
def running_app() -> Iterator[QtClient]:
    """Launches tests/fixtures/client_app.py (no qtpy_mcp import) and connects to it."""
    result = launch_and_wait(
        [sys.executable, str(CLIENT_APP)], name="client-test-app", timeout=STARTUP_TIMEOUT
    )
    client = QtClient.connect(result.instance.id)

    try:
        yield client
    finally:
        client.close()
        terminate(result.process)


def test_launch_attaches_with_no_code_change_in_the_target(running_app: QtClient) -> None:
    """Launch attaches with no code change in the target."""
    info = running_app.instance_info()
    assert any("client-test-app" in title for title in info.get("windows", []))


def test_find_widget_returns_a_usable_ref(running_app: QtClient) -> None:
    """Find widget returns a usable ref."""
    found = running_app.find_widget(object_name="IncrementButton")
    assert found["count"] == 1
    assert found["widgets"][0]["ref"]


def test_click_updates_the_label(running_app: QtClient) -> None:
    """Click updates the label."""
    button = running_app.find_widget(object_name="IncrementButton")["widgets"][0]["ref"]
    label = running_app.find_widget(object_name="CounterLabel")["widgets"][0]["ref"]
    assert running_app.get_text(label)["text"] == "Count: 0"

    running_app.click(button)
    running_app.click(button)

    assert running_app.get_text(label)["text"] == "Count: 2"


def test_type_text_writes_into_a_line_edit(running_app: QtClient) -> None:
    """Type text writes into a line edit."""
    edit = running_app.find_widget(object_name="NameEdit")["widgets"][0]["ref"]
    running_app.type_text(edit, "hello qtpy-mcp")
    assert running_app.get_text(edit)["text"] == "hello qtpy-mcp"


# wanna-split: ignore[WS204]
def test_snapshot_mentions_every_widget(running_app: QtClient) -> None:
    """Snapshot mentions every widget."""
    tree = running_app.snapshot()["tree"]
    assert "IncrementButton" in tree
    assert "CounterLabel" in tree
    assert "NameEdit" in tree


def test_screenshot_returns_decoded_image_bytes(running_app: QtClient) -> None:
    """Screenshot returns decoded image bytes."""
    png = running_app.screenshot(full_window=True)
    assert png.startswith(b"\x89PNG")


def test_generic_call_reaches_the_same_probe_methods(running_app: QtClient) -> None:
    """Generic call reaches the same probe methods."""
    pong = running_app.call("ping")
    assert pong == "pong"


def test_unknown_instance_raises_qt_client_error() -> None:
    """Unknown instance raises Qt client error."""
    with pytest.raises(QtClientError):
        QtClient.connect("no-such-instance")


@flaky.WINDOWS_INSTANCE_DISCOVERY
def test_async_client_drives_the_same_app() -> None:
    """Async client drives the same app."""
    import anyio

    async def run() -> None:
        result = launch_and_wait(
            [sys.executable, str(CLIENT_APP)], name="client-test-app-async", timeout=STARTUP_TIMEOUT
        )

        try:
            client = await AsyncQtClient.connect(result.instance.id)

            try:
                found = await client.find_widget(object_name="IncrementButton")
                assert found["count"] == 1
                await client.click(found["widgets"][0]["ref"])
                label = (await client.find_widget(object_name="CounterLabel"))["widgets"][0]["ref"]
                assert (await client.get_text(label))["text"] == "Count: 1"
            finally:
                await client.close()
        finally:
            terminate(result.process)

    anyio.run(run)
