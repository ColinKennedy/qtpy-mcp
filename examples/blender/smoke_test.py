"""Headless Blender smoke test used by CI: probe starts in Blender and answers RPC.

Run: ``xvfb-run -a blender -b --python examples/blender/smoke_test.py``
Exits non-zero on failure.
"""

from __future__ import annotations

import json
import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

from qtpy_mcp.probe._qt import optional
from qtpy_mcp.untyped import ProbeResult

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QTPY_MCP_REGISTRY_DIR"] = tempfile.mkdtemp(prefix="qtpy-mcp-blender-")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bpy  # type: ignore[import-not-found]
from _demo_ui import build_window
from Qt import QtWidgets

from qtpy_mcp import registry
from qtpy_mcp.probe import install

TITLE = "PIPE-1234 - Blender smoke"
outcome: dict[str, object] = {}


app = optional(QtWidgets.QApplication.instance()) or QtWidgets.QApplication(sys.argv[:1])
window = build_window(TITLE)
window.show()
assert install(name="blender") is not None, "probe failed to start"
print("blender", bpy.app.version_string, "- probe installed")


def rpc(port: int, token: str, method: str, params: dict[str, object] | None = None) -> ProbeResult:
    """Send one JSON-RPC request to the probe and return its result."""
    with socket.create_connection(("127.0.0.1", port), timeout=10) as conn:
        req = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}, "token": token}
        conn.sendall(json.dumps(req).encode() + b"\n")
        buf = b""

        while not buf.endswith(b"\n"):
            chunk = conn.recv(1 << 20)

            if not chunk:
                break

            buf += chunk

    reply: dict[str, ProbeResult] = json.loads(buf)

    if "error" in reply:
        raise RuntimeError(reply["error"])

    return reply["result"]


def _wait_for_probe() -> registry.InstanceInfo | None:
    """Wait up to 20 s for this process to register its probe."""
    deadline = time.monotonic() + 20
    info = None

    while time.monotonic() < deadline and info is None:
        found = [i for i in registry.list_instances() if i.pid == os.getpid()]
        info = found[0] if found else None
        time.sleep(0.1)

    return info


def _add_cube(info: registry.InstanceInfo) -> ProbeResult:
    """Add a cube through ``host_run`` and return the selection afterwards."""
    objects_before = len(bpy.data.objects)
    ran = rpc(
        info.port,
        info.token,
        "host_run",
        {"command": "mesh.primitive_cube_add", "host": "blender", "kwargs": {"size": 2.0}},
    )
    assert "FINISHED" in json.dumps(ran), ran
    assert len(bpy.data.objects) == objects_before + 1, "host_run did not add a cube"
    selection = rpc(info.port, info.token, "host_selection", {"host": "blender"})
    assert isinstance(selection["selection"], list), selection

    return selection


def client() -> None:
    """Query the probe from a worker thread and record the outcome."""
    try:
        info = _wait_for_probe()

        assert info is not None, "probe never registered"
        details = rpc(info.port, info.token, "instance_info")
        assert TITLE in json.dumps(details), details
        target = rpc(info.port, info.token, "find_target", {"describe": "Render Queue"})
        shot = rpc(info.port, info.token, "screenshot", {"ref": target["ref"]})
        assert shot["width"] > 0, "empty screenshot"
        assert shot["image"], "empty screenshot"
        # qt_host against the real bpy: identify the host, run an operator, read the selection.
        host = rpc(info.port, info.token, "host_info")
        assert "blender" == host["host"], host
        selection = _add_cube(info)
        print("blender selection after host_run:", selection["selection"])
        outcome["ok"] = True
    except Exception as exc:  # reported below, in the main thread
        outcome["error"] = repr(exc)


# Uses, or must run after, a definition above it, so it cannot move up.
thread = threading.Thread(target=client, daemon=True)  # colint: ignore[STY-004]
thread.start()  # colint: ignore[STY-004]
end = time.monotonic() + 60  # colint: ignore[STY-004]

# Uses, or must run after, a definition above it, so it cannot move up.
while thread.is_alive() and time.monotonic() < end:  # colint: ignore[STY-004]
    app.processEvents()  # the probe lives on this thread's event loop
    time.sleep(0.005)

# Uses, or must run after, a definition above it, so it cannot move up.
if not outcome.get("ok"):  # colint: ignore[STY-004]
    print("SMOKE TEST FAILED:", outcome.get("error", "timeout"))
    sys.exit(1)

# Uses, or must run after, a definition above it, so it cannot move up.
print("SMOKE TEST OK")  # colint: ignore[STY-004]
