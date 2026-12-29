"""DCC helpers, exercised against fake host modules (NOT real DCCs)."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from qtpy_mcp import registry as instance_registry
from qtpy_mcp.probe import dcc
from tests.fixtures import fake_hosts

ROOT = Path(__file__).resolve().parent.parent
STUB = ROOT / "tests" / "fixtures" / "dcc_stub.py"


@pytest.fixture
def host(request: pytest.FixtureRequest) -> Iterator[str]:
    """Install the fake modules of one host application."""
    names = fake_hosts.install(request.param)

    yield request.param
    fake_hosts.uninstall(names)


def test_no_host() -> None:
    """No host."""
    assert dcc._detect_host() is None

    with pytest.raises(ValueError, match="No supported host"):
        dcc._read_selection()

    with pytest.raises(ValueError, match="Unknown host"):
        dcc._read_selection("gimp")

    with pytest.raises(ValueError, match="not running"):
        dcc._read_selection("houdini")


@pytest.mark.parametrize("host", ["houdini", "blender", "maya", "nuke"], indirect=True)
def test_detect_and_selection(host: str) -> None:
    """Detect and selection."""
    assert dcc._detect_host() == host
    sel = dcc._read_selection()["selection"]
    assert (
        sel
        == {
            "houdini": ["/obj/geo1", "/obj/geo2"],
            "blender": ["Cube"],
            "maya": ["pCube1"],
            "nuke": ["Grade1"],
        }[host]
    )


@pytest.mark.parametrize("host", ["houdini"], indirect=True)
def test_houdini(host: str) -> None:
    """Houdini."""
    assert "ran echo hi\n" == dcc._run_command("echo hi")["output"]
    dcc._open_panel("NetworkEditor")
    assert ("pane", "NE") == fake_hosts.CALLS[-1]

    with pytest.raises(ValueError, match="paneTabType"):
        dcc._open_panel("Nope")


@pytest.mark.parametrize("host", ["blender"], indirect=True)
def test_blender(host: str) -> None:
    """Blender."""
    out = dcc._run_command("mesh.primitive_cube_add", kwargs={"size": 2})
    assert ["FINISHED"] == out["output"]
    assert ("cube", {"size": 2}) == fake_hosts.CALLS[-1]
    dcc._open_panel("ShaderNodeTree")
    # NOTE: this module only exists inside the host application.
    import bpy  # type: ignore[import-not-found]

    assert "ShaderNodeTree" == bpy.context.screen.areas[0].ui_type


@pytest.mark.parametrize("host", ["maya"], indirect=True)
def test_maya(host: str) -> None:
    """Maya."""
    assert "mel:polyCube" == dcc._run_command("polyCube")["output"]
    dcc._open_panel("outlinerPanel")
    assert "workspace" == fake_hosts.CALLS[-1][0]
    dcc._open_panel("NodeEditorWindow")
    assert ("mel", "NodeEditorWindow") == fake_hosts.CALLS[-1]


@pytest.mark.parametrize("host", ["nuke"], indirect=True)
def test_nuke(host: str) -> None:
    """Nuke."""
    assert "tcl:puts 1" == dcc._run_command("puts 1")["output"]
    dcc._open_panel("Node Graph")
    assert ("pane-item",) == fake_hosts.CALLS[-1]

    with pytest.raises(ValueError, match="Pane menu"):
        dcc._open_panel("Missing")


@pytest.mark.requires_socket
# wanna-split: ignore[WS201]
def test_stub_process_with_fake_host(tmp_path: Path) -> None:
    """The stub DCC process (own QApplication + probe) answers host_* over JSON-RPC."""
    reg = tmp_path / "reg"
    reg.mkdir()
    pid_file = tmp_path / "pid"
    env = dict(os.environ)
    env["QTPY_MCP_REGISTRY_DIR"] = str(reg)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT / "src"), str(ROOT), env.get("PYTHONPATH", "")])
    proc = subprocess.Popen(
        [
            sys.executable,
            str(STUB),
            "--name",
            "houdini",
            "--title",
            "T",
            "--color",
            "#ff0000",
            "--alt-color",
            "#00ff00",
            "--pid-file",
            str(pid_file),
            "--fake-host",
            "houdini",
        ],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    old = os.environ.get("QTPY_MCP_REGISTRY_DIR")
    os.environ["QTPY_MCP_REGISTRY_DIR"] = str(reg)

    try:
        info = None
        deadline = time.monotonic() + 60

        while time.monotonic() < deadline and info is None:
            found = instance_registry.list_instances()
            info = found[0] if found else None
            time.sleep(0.2)

        assert info is not None

        def rpc(method: str, params: dict[str, object]) -> object:
            with socket.create_connection(("127.0.0.1", info.port), timeout=10) as s:
                req = {
                    "jsonrpc": "2.0",
                    "method": method,
                    "params": params,
                    "id": 1,
                    "token": info.token,
                }
                s.sendall(json.dumps(req).encode() + b"\n")
                buf = b""

                while not buf.endswith(b"\n"):
                    buf += s.recv(4096)

            return json.loads(buf)["result"]

        assert {"host": "houdini"} == rpc("host_info", {})
        assert ["/obj/geo1", "/obj/geo2"] == rpc("host_selection", {})["selection"]
        assert "ran x\n" == rpc("host_run", {"command": "x"})["output"]
        assert "z" == rpc("clipboard", {"text": "z"})["text"]
    finally:
        if old is None:
            os.environ.pop("QTPY_MCP_REGISTRY_DIR", None)
        else:
            os.environ["QTPY_MCP_REGISTRY_DIR"] = old

        proc.terminate()
        proc.wait(timeout=10)
