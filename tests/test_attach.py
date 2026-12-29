"""Portable unit coverage for the Frida retroactive attach bootstrap."""

import asyncio
import os
import subprocess
import tempfile
import time
from pathlib import Path

import pytest

from qtpy_mcp import registry
from qtpy_mcp.attach import AttachError, AttachResult, _agent_source, _bootstrap_source, attach
from qtpy_mcp.server import mcp_server
from qtpy_mcp.server.probe_client import ProbeClient


# wanna-split: ignore[WS204]
def test_bootstrap_adds_root_and_queues_install() -> None:
    """Bootstrap adds root and queues install."""
    source = _bootstrap_source(Path("C:/work/src"), "attached-app")
    assert "sys.path.insert(0, _qtpy_mcp_root)" in source
    assert "QMetaObject.invokeMethod(" in source
    assert "QueuedConnection" in source
    assert "_qtpy_mcp_install(name='attached-app')" in source


def test_bootstrap_has_blender_main_thread_path() -> None:
    """Bootstrap has Blender main thread path."""
    source = _bootstrap_source(Path("C:/work/src"))
    assert "bpy.app.timers.register" in source
    assert "_qtpy_mcp_blender_app.processEvents()" in source


# wanna-split: ignore[WS204]
def test_agent_uses_gil_and_cpython_runner() -> None:
    """Agent uses GIL and CPython runner."""
    source = _agent_source("print('hello')")
    assert "PyGILState_Ensure" in source
    assert "PyRun_SimpleStringFlags" in source
    assert "PyGILState_Release" in source


def test_attach_rejects_invalid_pid() -> None:
    """Attach rejects invalid PID."""
    with pytest.raises(AttachError, match="positive"):
        attach(0)


def test_mcp_attach_tool_runs_retroactive_attach(monkeypatch: pytest.MonkeyPatch) -> None:
    """MCP attach tool runs retroactive attach."""
    captured: dict[str, object] = {}

    def fake_attach(pid: int, **kwargs: object) -> AttachResult:
        captured.update(pid=pid, **kwargs)

        return AttachResult(pid=pid, message="Probe installation queued on QApplication thread")

    monkeypatch.setattr(mcp_server, "attach", fake_attach)
    result = asyncio.run(mcp_server.qt_attach(1234, name="target", timeout=4))
    assert captured == {"pid": 1234, "name": "target", "timeout": 4}
    assert "Attached to pid 1234" in result


@pytest.mark.requires_frida
@pytest.mark.requires_socket
def test_attach_standalone_qt_when_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    """Attach to a running non-DCC Qt application using a CPython chosen by CI."""
    target_python = os.environ.get("QTPY_MCP_ATTACH_TEST_PYTHON")

    if not target_python:
        pytest.skip("set QTPY_MCP_ATTACH_TEST_PYTHON to run the standalone Frida test")

    pytest.importorskip("frida")
    package_root = Path(__file__).parents[1] / "src"

    with tempfile.TemporaryDirectory(prefix="qtpy-mcp-attach-") as registry_dir:
        monkeypatch.setenv("QTPY_MCP_REGISTRY_DIR", registry_dir)
        env = os.environ.copy()
        env.pop("QTPY_MCP_PROBE", None)
        env["QTPY_MCP_REGISTRY_DIR"] = registry_dir
        env["PYTHONPATH"] = str(package_root)
        target = subprocess.Popen(
            [
                target_python,
                "-c",
                "from Qt import QtWidgets; app = QtWidgets.QApplication([]); app.exec()",
            ],
            env=env,
        )

        try:
            time.sleep(1)
            assert target.poll() is None
            attach(target.pid, package_root=package_root, name="standalone-frida-test")
            deadline = time.monotonic() + 15
            info = None

            while time.monotonic() < deadline:
                info = next(
                    (item for item in registry.list_instances() if item.pid == target.pid), None
                )

                if info is not None:
                    break

                time.sleep(0.1)

            assert info is not None

            async def ping() -> str:
                client = ProbeClient(info.host, info.port, info.token)
                await client.connect()

                try:
                    return str(await client.call("ping"))
                finally:
                    await client.close()

            assert asyncio.run(ping()) == "pong"
        finally:
            target.terminate()

            try:
                target.wait(timeout=10)
            except subprocess.TimeoutExpired:
                target.kill()
                target.wait(timeout=10)


@pytest.mark.requires_frida
@pytest.mark.requires_socket
def test_attach_blender_when_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    """Real cross-platform smoke test; CI supplies QTPY_MCP_BLENDER when provisioned."""
    blender = os.environ.get("QTPY_MCP_BLENDER")

    if not blender:
        pytest.skip("set QTPY_MCP_BLENDER to run the Blender/Frida integration test")

    pytest.importorskip("frida")
    package_root = Path(__file__).parents[1] / "src"

    with tempfile.TemporaryDirectory(prefix="qtpy-mcp-attach-") as registry_dir:
        monkeypatch.setenv("QTPY_MCP_REGISTRY_DIR", registry_dir)
        env = os.environ.copy()
        env.pop("QTPY_MCP_PROBE", None)
        env["QTPY_MCP_REGISTRY_DIR"] = registry_dir
        target = subprocess.Popen([blender, "--factory-startup"], env=env)

        try:
            time.sleep(2)
            assert target.poll() is None
            attach(target.pid, package_root=package_root, name="blender-frida-test")
            deadline = time.monotonic() + 15
            info = None

            while time.monotonic() < deadline:
                info = next(
                    (item for item in registry.list_instances() if item.pid == target.pid), None
                )

                if info is not None:
                    break

                time.sleep(0.1)

            assert info is not None

            async def ping() -> str:
                client = ProbeClient(info.host, info.port, info.token)
                await client.connect()

                try:
                    return str(await client.call("ping"))
                finally:
                    await client.close()

            assert asyncio.run(ping()) == "pong"
        finally:
            target.terminate()

            try:
                target.wait(timeout=10)
            except subprocess.TimeoutExpired:
                target.kill()
                target.wait(timeout=10)


def test_stage_qt_py_copies_only_qt_py(tmp_path: Path) -> None:
    """Stage Qt py copies only Qt py."""
    from qtpy_mcp.attach import _find_qt_py_file, _stage_qt_py

    if _find_qt_py_file() is None:
        pytest.skip("Qt.py is not installed in the server's environment")

    staged = _stage_qt_py(tmp_path / "qt_py")

    assert staged == tmp_path / "qt_py"
    assert [p.name for p in staged.iterdir()] == ["Qt.py"]


def test_stage_qt_py_without_qt_py_returns_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stage Qt py without Qt py returns none."""
    from qtpy_mcp import attach as attach_module

    monkeypatch.setattr(attach_module, "_find_qt_py_file", lambda: None)

    assert attach_module._stage_qt_py(tmp_path / "qt_py") is None
    assert not (tmp_path / "qt_py").exists()


# wanna-split: ignore[WS204]
def test_bootstrap_offers_qt_py_only_when_the_host_has_none(tmp_path: Path) -> None:
    """Bootstrap offers Qt py only when the host has none."""
    offered = _bootstrap_source(Path("C:/work/src"), "app", None, tmp_path)
    plain = _bootstrap_source(Path("C:/work/src"), "app")

    assert tmp_path.resolve().as_posix() in offered.replace("\\\\", "/")
    assert "hutil.Qt" in offered  # a host's own Qt.py (Houdini's) is checked first
    assert "_qtpy_mcp_qt_py = None" in plain
