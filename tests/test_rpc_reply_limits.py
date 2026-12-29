"""A reply JSON cannot carry, or one past the client's line limit, is an error, not a hang.

The MCP server reads each reply as one line with a 16 MiB limit; a longer line costs it the
whole connection. A result that ``json.dumps`` rejects used to raise inside the Qt slot and
send no reply at all, so the caller waited for its timeout.
"""

from __future__ import annotations

import json
import socket
import time

import pytest

from qtpy_mcp.probe._qt import QtWidgets
from qtpy_mcp.probe.rpc_server import (
    _ERROR_REPLY_UNSERIALISABLE,
    _ERROR_REQUEST_TOO_LARGE,
    _MAX_REPLY_BYTES,
    JsonRpcServer,
)

pytestmark = [pytest.mark.qt, pytest.mark.requires_socket]


def _ask(
    qapp: QtWidgets.QApplication, handler_result: object, request_id: int = 7
) -> dict[str, object]:
    server = JsonRpcServer(lambda method, params: handler_result)
    assert server.start(0)
    conn = socket.create_connection(("127.0.0.1", server.port()), timeout=5)
    conn.setblocking(False)
    conn.sendall(json.dumps({"jsonrpc": "2.0", "method": "m", "id": request_id}).encode() + b"\n")
    data = b""
    deadline = time.monotonic() + 8

    while b"\n" not in data and time.monotonic() < deadline:
        qapp.processEvents()

        try:
            data += conn.recv(65536)
        except BlockingIOError:
            time.sleep(0.005)

    conn.close()
    server._server.close()
    server.setParent(None)
    server.deleteLater()
    qapp.processEvents()
    assert b"\n" in data, "no reply line arrived: the caller would hang until its timeout"
    reply = json.loads(data)
    assert isinstance(reply, dict)

    return reply


def _expect_narrow_request_error(error: object) -> None:
    """Expect narrow request error."""
    assert isinstance(error, dict)
    assert error["code"] == _ERROR_REQUEST_TOO_LARGE
    assert "narrow the request" in str(error["message"])


def test_oversized_reply_becomes_an_error_that_names_the_limit(
    qapp: QtWidgets.QApplication,
) -> None:
    """Oversized reply becomes an error that names the limit."""
    reply = _ask(qapp, "x" * (_MAX_REPLY_BYTES + 10))
    assert reply["id"] == 7
    error = reply["error"]
    _expect_narrow_request_error(error)


def test_unserialisable_result_becomes_an_error_instead_of_silence(
    qapp: QtWidgets.QApplication,
) -> None:
    """Unserialisable result becomes an error instead of silence."""
    reply = _ask(qapp, {"value": {1, 2, 3}})
    assert reply["id"] == 7
    error = reply["error"]
    assert isinstance(error, dict)
    assert error["code"] == _ERROR_REPLY_UNSERIALISABLE


def _ask_with_cycle(qapp: QtWidgets.QApplication) -> object:
    """The error sent back for a result that contains itself."""
    cycle: list[object] = []
    cycle.append(cycle)
    reply = _ask(qapp, cycle)

    return reply["error"]


def test_cyclic_result_becomes_an_error(qapp: QtWidgets.QApplication) -> None:
    """Cyclic result becomes an error."""
    error = _ask_with_cycle(qapp)
    assert isinstance(error, dict)
    assert error["code"] == _ERROR_REPLY_UNSERIALISABLE


def test_a_normal_reply_is_unchanged(qapp: QtWidgets.QApplication) -> None:
    """A normal reply is unchanged."""
    assert _ask(qapp, {"ok": True})["result"] == {"ok": True}
