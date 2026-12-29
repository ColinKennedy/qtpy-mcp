"""Regression: a handler that runs a nested event loop must not stall the connection.

A click that opens a modal dialog does exactly that. Qt does not emit ``readyRead`` again
while a slot for it is running, so when the server ran handlers inside that slot, a second
request on the same connection went unanswered until the dialog closed.
"""

from __future__ import annotations

import json
import socket
import threading
import time

import pytest

from qtpy_mcp.json_types import JsonObject
from qtpy_mcp.probe._qt import QT_BINDING, QtCore, QtWidgets
from qtpy_mcp.probe.rpc_server import JsonRpcServer

pytestmark = [
    pytest.mark.requires_socket,
    pytest.mark.qt,
    pytest.mark.skipif(
        QT_BINDING == "PySide2",
        reason="PySide2 aborts during re-entrant nested QEventLoop callbacks",
    ),
]


def _start_nested_loop_server() -> JsonRpcServer:
    """Start nested loop server."""
    release = {"flag": False}

    def handler(method: str, params: JsonObject) -> str:
        """Answer one RPC request on the GUI thread."""
        if method == "block":  # like QMessageBox.exec(): returns only when told to
            loop = QtCore.QEventLoop()
            ticker = QtCore.QTimer()
            ticker.timeout.connect(lambda: loop.quit() if release["flag"] else None)
            ticker.start(10)
            loop.exec() if hasattr(loop, "exec") else loop.exec_()
            ticker.stop()

            return "unblocked"

        if method == "release":
            release["flag"] = True

        return method

    return JsonRpcServer(handler)


def _exchange_while_blocked(
    qapp: QtWidgets.QApplication, server: JsonRpcServer
) -> list[JsonObject]:
    """Exchange while blocked."""
    port = server.port()
    replies: list[JsonObject] = []
    errors: list[BaseException] = []

    def client() -> None:
        """Send this client's requests and collect the replies."""
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=10) as conn:
                reader = conn.makefile("rb")

                for request_id, method in ((1, "block"), (2, "ping"), (3, "release")):
                    payload = {"jsonrpc": "2.0", "method": method, "id": request_id}
                    conn.sendall(json.dumps(payload).encode() + b"\n")
                    time.sleep(0.2)

                for _ in range(3):
                    replies.append(json.loads(reader.readline()))
        except OSError as exc:
            errors.append(exc)

    thread = threading.Thread(target=client, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10

    while thread.is_alive() and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.005)

    server._server.close()  # stop listening, then drop the server before the next test
    server.setParent(None)
    server.deleteLater()
    qapp.processEvents()
    assert not errors, errors
    by_id = {r["id"]: r["result"] for r in replies}
    assert by_id == {1: "unblocked", 2: "ping", 3: "release"}

    return replies


def test_second_request_is_answered_while_the_first_runs_a_nested_loop(
    qapp: QtWidgets.QApplication,
) -> None:
    """Second request is answered while the first runs a nested loop."""
    server = _start_nested_loop_server()
    assert server.start(0)
    replies = _exchange_while_blocked(qapp, server)
    assert replies[0]["id"] == 2, "ping should be answered before the dialog closes"
