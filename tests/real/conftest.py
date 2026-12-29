"""Harness for the opt-in real-world suite (``pytest -m real``).

Every test drives a real, separate Qt process (``widget_app.py``) through the actual MCP
server, the way an agent would. Nothing here fakes the probe, the socket or the app.

Display rules, so a developer's desktop is never poked by accident:

* The app runs on the Qt platform named by ``QTPY_MCP_REAL_PLATFORM`` (default
  ``offscreen``). CI sets it to ``xcb`` under Xvfb on Linux.
* Real OS keystrokes and mouse events (``input_mode="os"``) are only sent when
  ``QTPY_MCP_REAL_OS_INPUT=1`` is set. Only CI sets it, on a throwaway virtual display.
"""

from __future__ import annotations

import base64
import io
import os
import re
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import anyio
import anyio.from_thread
import pytest
from mcp import Client
from mcp.types import CallToolResult, ImageContent
from PIL import Image

from qtpy_mcp import registry
from qtpy_mcp.server import mcp_server, os_input
from qtpy_mcp.server.instances import InstanceManager

ROOT = Path(__file__).resolve().parents[2]
APP = Path(__file__).resolve().parent / "widget_app.py"
STARTUP_TIMEOUT = 60.0


class RealApp:
    """One running copy of the widget app plus a way to call MCP tools against it."""

    def __init__(
        self, harness: Harness, reg_dir: Path, workdir: Path, block_seconds: float = 4.0
    ) -> None:
        """Start the widget app and wait for its probe to register."""
        self.harness = harness
        self.reg_dir = reg_dir
        self.pid_file = workdir / f"app-{time.monotonic_ns()}.pid"
        env = dict(os.environ)
        env["QTPY_MCP_REGISTRY_DIR"] = str(reg_dir)
        env["QT_QPA_PLATFORM"] = platform()
        env["PYTHONPATH"] = os.pathsep.join(
            [str(ROOT / "src"), str(ROOT), env.get("PYTHONPATH", "")]
        )
        self.proc = subprocess.Popen(
            [
                sys.executable,
                str(APP),
                "--pid-file",
                str(self.pid_file),
                "--block-seconds",
                str(block_seconds),
            ],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        self.pid = self._wait_registered()

    def _wait_registered(self) -> int:
        deadline = time.monotonic() + STARTUP_TIMEOUT

        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                err = self.proc.stderr.read().decode() if self.proc.stderr else ""
                pytest.fail(f"widget app exited early ({self.proc.returncode}):\n{err}")

            if self.pid_file.exists() and self.pid_file.read_text(encoding="utf-8").strip():
                pid = int(self.pid_file.read_text(encoding="utf-8"))

                if any(i.pid == pid for i in registry.list_instances()):
                    return pid

            time.sleep(0.2)

        pytest.fail(f"widget app did not register within {STARTUP_TIMEOUT}s")

    def call(self, tool: str, **args: object) -> CallToolResult:
        """Call an MCP tool addressed to this app (``instance`` is its pid)."""
        return self.harness.drive(tool, {**args, "instance": self.pid})

    def text(self, tool: str, **args: object) -> str:
        """Call a tool, assert it succeeded and return its text."""
        result = self.call(tool, **args)
        assert not result.is_error, f"{tool} failed: {text_of(result)}"

        return text_of(result)

    def ref(self, object_name: str) -> str:
        """Ref of the (single) widget with this objectName, through qt_find_widget."""
        out = self.text("qt_find_widget", object_name=object_name, visible_only=False)
        match = re.search(r"\[ref=([^\]]+)\]", out)
        assert match, f"{object_name} not found: {out}"

        return match.group(1)

    def alive(self) -> bool:
        """Return whether the process is still running."""
        return self.proc.poll() is None

    def stop(self) -> None:
        """Terminate the process, killing it if it does not exit."""
        self.proc.terminate()

        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=10)


class Harness:
    """Calls MCP tools in-process through the real server, on one shared event loop."""

    def __init__(self) -> None:
        """Start the shared event loop."""
        self._cm = anyio.from_thread.start_blocking_portal()
        self._portal = self._cm.__enter__()

    def drive(self, tool: str, args: dict[str, object] | None = None) -> CallToolResult:
        """Call an MCP tool on the shared event loop."""

        async def main() -> CallToolResult:
            async with Client(mcp_server.mcp) as client:
                return await client.call_tool(tool, args or {})

        return self._portal.call(main)

    def reset_connections(self) -> None:
        """Drop the server's cached instance connections."""
        self._portal.call(mcp_server.instance_manager.aclose)

    def close(self) -> None:
        """Drop connections and stop the event loop."""
        self._portal.call(mcp_server.instance_manager.aclose)
        self._cm.__exit__(None, None, None)


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Mark this folder's tests as ``real``."""
    for item in items:
        if "tests/real" in item.nodeid.replace("\\", "/"):
            item.add_marker(pytest.mark.real)


def platform() -> str:
    """Return the Qt platform that real apps run on."""
    return os.environ.get("QTPY_MCP_REAL_PLATFORM", "offscreen")


def os_input_allowed() -> bool:
    """Return whether tests may send real OS input."""
    return os.environ.get("QTPY_MCP_REAL_OS_INPUT") == "1" and platform() != "offscreen"


def text_of(result: CallToolResult) -> str:
    """Join the text blocks of a tool result."""
    return "".join(getattr(c, "text", "") for c in result.content)


def png_of(result: CallToolResult) -> Image.Image:
    """Decode the first image block of a tool result."""
    block = next(c for c in result.content if isinstance(c, ImageContent))

    return Image.open(io.BytesIO(base64.b64decode(block.data))).convert("RGB")


@pytest.fixture(scope="session")
def _registry_env(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    reg = tmp_path_factory.mktemp("registry")
    old = os.environ.get(registry._ENV_DIR)
    os.environ[registry._ENV_DIR] = str(reg)
    os.environ.pop("QTPY_MCP_PORT", None)

    yield reg

    if old is None:
        os.environ.pop(registry._ENV_DIR, None)
    else:
        os.environ[registry._ENV_DIR] = old


@pytest.fixture(scope="session")
def harness(_registry_env: Path) -> Iterator[Harness]:
    """Provide a harness connected to a fresh instance manager."""
    mcp_server.instance_manager = InstanceManager()
    # These tests drive real OS input through every tool; the default hides it from most.
    os_input.set_policy("on")
    h = Harness()

    yield h
    h.close()
    os_input.set_policy(os_input.DEFAULT_OS_INPUT)


@pytest.fixture(scope="session")
def real_app(
    harness: Harness, _registry_env: Path, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[RealApp]:
    """Provide one widget app shared by the module."""
    app = RealApp(harness, _registry_env, tmp_path_factory.mktemp("app"))

    yield app

    if app.proc.poll() is None:
        app.stop()


@pytest.fixture
def fresh_app(harness: Harness, tmp_path: Path, _registry_env: Path) -> Iterator[RealApp]:
    """A private copy of the app for tests that wreck it (hang, crash, exit)."""
    # Other apps may be registered; tests that use this pass ``instance=app.pid``.
    app = RealApp(harness, _registry_env, tmp_path, block_seconds=2.0)

    yield app

    if app.proc.poll() is None:
        app.stop()

    harness.reset_connections()
