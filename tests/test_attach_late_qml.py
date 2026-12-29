"""Attach before any QML engine exists, then discover and drive the late scene."""

import logging
import os
import subprocess
import time
from pathlib import Path

import pytest

from qtpy_mcp import registry
from qtpy_mcp.attach import attach
from qtpy_mcp.client import QtClient

logger = logging.getLogger(__name__)
pytestmark = [pytest.mark.requires_frida, pytest.mark.requires_socket]


def _stop_target(target: subprocess.Popen[bytes]) -> None:
    if target.poll() is not None:
        return

    try:
        target.wait(timeout=5)
    except subprocess.TimeoutExpired:
        logger.error(
            "Attached QML target PID '%s' did not quit after the control request", target.pid
        )

        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(target.pid), "/T", "/F"], capture_output=True, check=False
            )
        else:
            target.kill()

        target.wait(timeout=10)


# wanna-split: ignore[WS209]
def _exercise(target: subprocess.Popen[bytes], gate: Path, ready: Path, source: Path) -> None:
    deadline = time.monotonic() + 15

    while not ready.exists() and time.monotonic() < deadline:
        assert target.poll() is None, "target exited before its application loop started"
        time.sleep(0.05)

    assert ready.exists()
    pid = int(ready.read_text(encoding="utf-8"))
    attach(pid, package_root=source, name="late-qml-engine")
    deadline = time.monotonic() + 15

    while not any(item.pid == pid for item in registry.list_instances()):
        assert time.monotonic() < deadline, "attached probe did not register"
        assert target.poll() is None
        time.sleep(0.05)

    with QtClient.connect(pid) as client:
        assert 0 == client.find_widget(object_name="entry", visible_only=False)["count"]
        gate.write_text("load", encoding="utf-8")
        deadline = time.monotonic() + 10
        found = client.find_widget(object_name="entry", visible_only=False)

        while found["count"] == 0 and time.monotonic() < deadline:
            time.sleep(0.05)
            found = client.find_widget(object_name="entry", visible_only=False)

        assert 1 == found["count"], found
        ref = found["widgets"][0]["ref"]
        client.call("type_text", ref=ref, text="Attached late", clear_first=True)
        text = client.call("get_text", ref=ref)
        assert isinstance(text, dict)
        assert "Attached late" == text["text"]
        assert client.screenshot(ref=ref).startswith(b"\x89PNG")

    gate.write_text("quit", encoding="utf-8")
    assert 0 == target.wait(timeout=10)


@pytest.mark.parametrize("mode", ["gui", "widgets"])
def test_attach_discovers_an_engine_created_after_installation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, mode: str
) -> None:
    """Attach discovers an engine created after installation."""
    python = os.environ.get("QTPY_MCP_ATTACH_TEST_PYTHON")

    if not python:
        pytest.skip("set QTPY_MCP_ATTACH_TEST_PYTHON to run the standalone Frida test")

    pytest.importorskip("frida")
    package = Path(__file__).parents[1]
    source = package / "src"
    gate, ready = tmp_path / "control", tmp_path / "ready"
    registry_dir = tmp_path / "registry"
    registry_dir.mkdir()
    monkeypatch.setenv(registry._ENV_DIR, str(registry_dir))
    env = dict(os.environ)
    env.pop("QTPY_MCP_PROBE", None)
    env["PYTHONPATH"] = str(source)

    with (
        (tmp_path / "stdout.txt").open("wb") as stdout,
        (tmp_path / "stderr.txt").open("wb") as stderr,
    ):
        target = subprocess.Popen(
            [
                python,
                "-X",
                "faulthandler",
                str(package / "tests/fixtures/late_qml_attach.py"),
                mode,
                str(package / "tests/fixtures/qml/qgui_main.qml"),
                str(gate),
                str(ready),
            ],
            env=env,
            stdout=stdout,
            stderr=stderr,
        )

        try:
            _exercise(target, gate, ready, source)
        finally:
            gate.write_text("quit", encoding="utf-8")
            _stop_target(target)
