"""Verification checklist for DCC hosts that need a licence (Houdini, Maya, Nuke).

CI cannot run these hosts, so ``docs/VERIFIED.md`` lists them as UNVERIFIED until a person
with a licence runs this script inside the host and records the result. It checks that the
probe starts in the host's own Qt application and that the ``qt_host`` actions
(``info``, ``run``, ``selection``, ``open_panel``) and screenshot/find work against the real
host modules. It makes no change to your scene beyond what is stated in each step.

How to run (inside the host, in its Python shell or script editor)::

    __file__ = r"/path/to/examples/verify/dcc_checklist.py"
    exec(open(__file__).read())

Use the Python shell (Houdini), Script Editor Python tab (Maya, Nuke). Setting ``__file__``
first lets the script find ``examples/_demo_ui.py``.

qtpy-mcp and Qt.py must be importable (``pip install --no-deps qtpy-mcp Qt.py`` into the
host's Python). The script prints one line per step and a Markdown row to paste into
``docs/VERIFIED.md`` (also written to ``qtpy-mcp-verify-<host>.md`` in the temp directory).
Do not paste a row for a run in which any step shows FAIL, and report FAIL steps as bugs.
"""

from __future__ import annotations

import datetime
import json
import os
import socket
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path

from qtpy_mcp.probe._qt import optional
from qtpy_mcp.untyped import ProbeResult

sys.path.insert(0, str(Path(globals().get("__file__", ".")).resolve().parents[1]))

from _demo_ui import build_window
from Qt import QtWidgets

from qtpy_mcp import registry
from qtpy_mcp.probe import dcc, install

TITLE = "PIPE-1234 - qtpy-mcp checklist"
results: list[tuple[str, str, str]] = []  # step, PASS or FAIL or SKIP, detail


def rpc(port: int, token: str, method: str, params: dict[str, object] | None = None) -> ProbeResult:
    """Send one JSON-RPC request to the probe and return its result."""
    with socket.create_connection(("127.0.0.1", port), timeout=20) as conn:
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


def step(name: str, func: Callable[[], object]) -> None:
    """Run one check and record whether it passed."""
    try:
        detail = func()
    except (RuntimeError, AssertionError, ValueError, OSError, KeyError) as exc:
        results.append((name, "FAIL", repr(exc)))
    else:
        results.append((name, "PASS", str(detail or "")[:160]))


def checklist(host: str, info: registry.InstanceInfo) -> None:
    """Run every check against the probe inside ``host``."""
    port, token = info.port, info.token

    def host_info() -> ProbeResult:
        got = rpc(port, token, "host_info")

        if got["host"] != host:
            raise RuntimeError(f"check failed: {got!r}")

        return got

    def screenshot() -> str:
        target = rpc(port, token, "find_target", {"describe": "Render Queue"})
        shot = rpc(port, token, "screenshot", {"ref": target["ref"]})

        if shot["width"] <= 0:
            raise RuntimeError("expected shot['width'] > 0")

        if not shot["image"]:
            raise RuntimeError("expected shot['image']")

        return f"{shot['width']}x{shot['height']}"

    def selection() -> list[object]:
        got = rpc(port, token, "host_selection", {"host": host})

        if not isinstance(got["selection"], list):
            raise RuntimeError(f"check failed: {got!r}")

        return got["selection"]

    commands = {
        "houdini": "echo qtpy-mcp-checklist",  # hscript, changes nothing
        "maya": "about -version",  # MEL, changes nothing
        "nuke": "return qtpy-mcp-checklist",  # Tcl, changes nothing
    }
    panels = {"houdini": "NetworkEditor", "maya": "NodeEditorWindow", "nuke": "Node Graph"}

    def run() -> ProbeResult:
        got = rpc(port, token, "host_run", {"command": commands[host], "host": host})

        if got["host"] != host:
            raise RuntimeError(f"check failed: {got!r}")

        return got

    def open_panel() -> ProbeResult:
        return rpc(port, token, "host_open_panel", {"name": panels[host], "host": host})

    step(
        "probe registered inside the host (instance_info)",
        lambda: rpc(port, token, "instance_info"),
    )
    step("qt_host info reports the host", host_info)
    step("qt_find_widget + qt_screenshot of a docked widget", screenshot)
    step("qt_host run (read-only command)", run)
    step("qt_host selection", selection)
    step(f"qt_host open_panel ({panels[host]}) - opens a window in the host", open_panel)


def _start_probe(host: str) -> registry.InstanceInfo:
    """Install the probe in this process and return its registry entry."""
    if install(name=host) is None:
        raise RuntimeError("probe failed to start")

    info = next((i for i in registry.list_instances() if i.pid == os.getpid()), None)

    if info is None:
        raise RuntimeError("probe did not register")

    return info


def main() -> None:
    """Start the probe in the detected host and run the checklist on a thread."""
    host = dcc._detect_host()

    if host not in ("houdini", "maya", "nuke"):
        print(f"This checklist is for Houdini, Maya or Nuke; detected host: {host!r}")

        return

    app = optional(QtWidgets.QApplication.instance())

    if app is None:
        print(
            "No QApplication yet: run this from the host's GUI session, not a bare mayapy/hython."
        )

        return

    os.environ["QTPY_MCP_REGISTRY_DIR"] = tempfile.mkdtemp(prefix="qtpy-mcp-verify-")
    window = build_window(TITLE)
    window.show()

    info = _start_probe(host)

    # The probe answers on the GUI thread, so the checks run from a worker thread while the
    # host's own event loop keeps running. Results appear when the thread finishes.
    def worker() -> None:
        checklist(host, info)
        stamp = datetime.date.today().isoformat()
        failed = [r for r in results if r[1] == "FAIL"]
        lines = [f"{name}: {status} {detail}" for name, status, detail in results]
        version = os.environ.get("QTPY_MCP_HOST_VERSION", "<version>")
        passed = len(results) - len(failed)
        verdict = "FAIL" if failed else "PASS"
        row = (
            f"| qt_host + inspect/screenshot | {host} {version} | {stamp} "
            f"| {verdict} ({passed}/{len(results)} steps) |"
        )
        report = "\n".join([*lines, "", "Row for docs/VERIFIED.md:", row])
        Path(tempfile.gettempdir(), f"qtpy-mcp-verify-{host}.md").write_text(
            report, encoding="utf-8"
        )
        print(report)

    threading.Thread(target=worker, daemon=True).start()
    time.sleep(0)  # return to the host's event loop; the report prints when done


# Uses, or must run after, a definition above it, so it cannot move up.
main()  # colint: ignore[STY-004]
