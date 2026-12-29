"""Integration test: probe + sample app, simulating what an MCP client would do."""

import json
import re
import socket
import threading
import time

import pytest

from qtpy_mcp.probe._qt import QtWidgets

READ_CHUNK_SIZE = 65536
SNAPSHOT_DEPTH = 10
CLIENT_START_DELAY_SEC = 0.3
EVENT_LOOP_POLL_SEC = 0.01
CLICK_SETTLE_SEC = 0.5
TYPE_SETTLE_SEC = 0.1
FLOW_TIMEOUT_SEC = 60
FLOW_JOIN_TIMEOUT_SEC = 5
LIST_TIMEOUT_SEC = 30
LIST_JOIN_TIMEOUT_SEC = 2

_REF_PATTERN = re.compile(r"\[ref=([^\]]+)\]")
pytestmark = pytest.mark.requires_socket


def _rpc_call(port, method, params=None, request_id=1, timeout=30):
    with socket.create_connection(("localhost", port), timeout=timeout) as conn:
        req = {
            "jsonrpc": "2.0",
            "method": method,
            "params": params or {},
            "id": request_id,
            "token": "qtpy-mcp-test-token",
        }
        conn.sendall(json.dumps(req).encode("utf-8") + b"\n")
        data = b""

        while not data.endswith(b"\n"):  # replies (screenshots) can exceed one recv
            chunk = conn.recv(READ_CHUNK_SIZE)

            if not chunk:
                break

            data += chunk

    return json.loads(data.strip())


def _find_ref_in_tree(tree_text, widget_name):
    """Parse snapshot tree text to find ref for a named widget."""
    for row in tree_text.splitlines():
        if widget_name not in row:
            continue

        match = _REF_PATTERN.search(row)

        if match:
            return match.group(1)

    return None


def _install_probe() -> int:
    """Install the probe on a free port and return the port."""
    from qtpy_mcp.probe import install

    probe = install(port=0)
    assert probe is not None

    return probe.port()


def _run_client_flow(port: int, qapp: QtWidgets.QApplication) -> dict[str, object]:
    """Drive the probe from a client thread while pumping Qt, and return what it saw."""
    results: dict[str, object] = {}
    t = threading.Thread(target=_click_flow, args=(port, results))
    t.start()

    deadline = time.time() + FLOW_TIMEOUT_SEC

    while t.is_alive() and time.time() < deadline:
        qapp.processEvents()
        time.sleep(EVENT_LOOP_POLL_SEC)

    t.join(timeout=FLOW_JOIN_TIMEOUT_SEC)
    assert results.get("ok"), f"Client flow failed: {results.get('error')}"

    return results


def _click_flow(port: int, results: dict[str, object]) -> None:
    """Snapshot, click the button and look again, recording each reply in ``results``."""
    time.sleep(CLIENT_START_DELAY_SEC)

    try:
        resp = _rpc_call(port, "snapshot", {"max_depth": SNAPSHOT_DEPTH}, request_id=1)
        tree = resp["result"]["tree"]
        results["tree"] = tree
        _click_increment(port, tree, results)
        _capture_after_click(port, results)
        results["ok"] = True
    except Exception as exc:
        results["error"] = str(exc)


def _click_increment(port: int, tree: str, results: dict[str, object]) -> None:
    """Find the button and counter in the snapshot, then click the button."""
    btn_ref = _find_ref_in_tree(tree, "IncrementButton")
    counter_ref = _find_ref_in_tree(tree, "CounterLabel")
    assert btn_ref is not None, "IncrementButton not found"
    assert counter_ref is not None, "CounterLabel not found"
    results["btn_ref"] = btn_ref
    results["counter_ref"] = counter_ref

    resp = _rpc_call(port, "widget_details", {"ref": counter_ref}, request_id=2)
    results["initial_details"] = resp["result"]

    resp = _rpc_call(port, "click", {"ref": btn_ref}, request_id=3)
    results["click_result"] = resp["result"]
    time.sleep(CLICK_SETTLE_SEC)


def _capture_after_click(port: int, results: dict[str, object]) -> None:
    """Record the tree, screenshot and scene after the click."""
    resp = _rpc_call(port, "snapshot", {"max_depth": SNAPSHOT_DEPTH}, request_id=4)
    results["tree_after"] = resp["result"]["tree"]

    resp = _rpc_call(port, "screenshot", {"full_window": True}, request_id=5)
    results["screenshot"] = resp["result"]

    gv_ref = _find_ref_in_tree(str(results["tree_after"]), "TestGraphicsView")

    if gv_ref:
        resp = _rpc_call(port, "scene_snapshot", {"ref": gv_ref}, request_id=6)
        results["scene"] = resp["result"]


def _assert_click_results(results: dict[str, object]) -> None:
    """Check the click succeeded and the counter changed."""
    assert results["click_result"]["ok"] is True
    assert "Count: 1" in str(results["tree_after"])


def _assert_render_results(results: dict[str, object]) -> None:
    """Check the screenshot and scene replies."""
    assert results["screenshot"]["width"] > 0
    assert len(results["screenshot"]["image"]) > 100  # base64 PNG

    if "scene" in results:
        items = results["scene"]["items"]
        assert len(items) == 3


def _assert_flow_results(results: dict[str, object]) -> None:
    """Check the snapshot, click, screenshot and scene replies."""
    for name in ("MainWindow", "IncrementButton", "CounterLabel"):
        assert name in str(results["tree"])

    _assert_click_results(results)
    _assert_render_results(results)


class TestFullFlow:
    """Simulate an MCP client: snapshot, click a button, verify the change."""

    def test_snapshot_click_verify(self, qapp, sample_window):
        """Snapshot click verify."""
        port = _install_probe()

        results = _run_client_flow(port, qapp)

        _assert_flow_results(results)

    def test_type_and_read_back(self, qapp, sample_window):
        """Type text into search field and read it back."""
        from qtpy_mcp.probe import install

        probe = install(port=0)

        assert probe is not None
        port = probe.port()

        results = {}

        def client_flow():
            time.sleep(CLIENT_START_DELAY_SEC)

            try:
                resp = _rpc_call(port, "snapshot", {"max_depth": SNAPSHOT_DEPTH}, request_id=1)
                tree = resp["result"]["tree"]
                edit_ref = _find_ref_in_tree(tree, "SearchField")
                assert edit_ref, "SearchField not found"

                resp = _rpc_call(
                    port,
                    "type_text",
                    {"ref": edit_ref, "text": "test query"},
                    request_id=2,
                )
                assert resp["result"]["ok"]

                time.sleep(TYPE_SETTLE_SEC)
                resp = _rpc_call(port, "widget_details", {"ref": edit_ref}, request_id=3)
                results["details"] = resp["result"]
                results["ok"] = True

            except Exception as exc:
                results["error"] = str(exc)

        t = threading.Thread(target=client_flow)
        t.start()

        deadline = time.time() + FLOW_TIMEOUT_SEC

        while t.is_alive() and time.time() < deadline:
            qapp.processEvents()
            time.sleep(EVENT_LOOP_POLL_SEC)

        t.join(timeout=FLOW_JOIN_TIMEOUT_SEC)

        assert results.get("ok"), f"Failed: {results.get('error')}"
        props = results["details"].get("properties", {})
        assert props.get("text") == "test query"

    def test_list_windows(self, qapp, sample_window):
        """List windows via RPC."""
        from qtpy_mcp.probe import install

        probe = install(port=0)

        assert probe is not None
        port = probe.port()

        results = {}

        def client_flow():
            time.sleep(CLIENT_START_DELAY_SEC)

            try:
                resp = _rpc_call(port, "list_windows", {}, request_id=1)
                results["windows"] = resp["result"]["windows"]
                results["ok"] = True
            except Exception as exc:
                results["error"] = str(exc)

        t = threading.Thread(target=client_flow)
        t.start()

        deadline = time.time() + LIST_TIMEOUT_SEC

        while t.is_alive() and time.time() < deadline:
            qapp.processEvents()
            time.sleep(EVENT_LOOP_POLL_SEC)

        t.join(timeout=LIST_JOIN_TIMEOUT_SEC)

        assert results.get("ok"), f"Failed: {results.get('error')}"
        windows = results["windows"]
        assert any(w["objectName"] == "MainWindow" for w in windows)
