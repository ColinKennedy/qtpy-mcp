"""The RPC server answers every line it receives, and a call cannot freeze the host for long.

Each case used to leave the caller waiting for its timeout: a result JSON cannot hold, a request
nested deeper than the decoder allows, a reply longer than the client reads, or a wait
(``timeout_ms`` and friends) of hours on the GUI thread.
"""

from __future__ import annotations

import json
import socket
import time
from collections.abc import Iterator

import pytest

from qtpy_mcp.probe import _MAX_WAIT_MS, _bounded_waits, _clamp_wait
from qtpy_mcp.probe._qt import QtWidgets
from qtpy_mcp.probe.rpc_server import (
    _ERROR_PARSE,
    _ERROR_REPLY_UNSERIALISABLE,
    _ERROR_REQUEST_TOO_LARGE,
    _MAX_REPLY_BYTES,
    JsonRpcServer,
)

pytestmark = [pytest.mark.qt, pytest.mark.requires_socket]


def _pump(qapp: QtWidgets.QApplication, seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.005)


def _read_line(qapp: QtWidgets.QApplication, conn: socket.socket) -> dict[str, object]:
    """Pump the Qt loop until one reply line arrives on ``conn``."""
    conn.setblocking(False)
    buffer = b""
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        qapp.processEvents()
        try:
            chunk = conn.recv(1 << 22)
        except BlockingIOError:
            time.sleep(0.005)
            continue
        buffer += chunk
        if buffer.endswith(b"\n"):
            reply = json.loads(buffer)
            assert isinstance(reply, dict)
            return reply
    raise AssertionError(f"no reply within 5 s (got {len(buffer)} bytes)")


@pytest.fixture
def served(qapp: QtWidgets.QApplication) -> Iterator[tuple[JsonRpcServer, socket.socket]]:
    """``(server, connection)`` for a server whose handler returns what the method names."""
    results: dict[str, object] = {
        "set": {1, 2},
        "huge": "x" * (_MAX_REPLY_BYTES + 10),
        "ok": "fine",
    }
    server = JsonRpcServer(lambda method, params: results[method])
    assert server.start(0)
    conn = socket.create_connection(("127.0.0.1", server.port()), timeout=5)
    yield server, conn
    conn.close()
    server.close()
    _pump(qapp, 0.05)


def _call(conn: socket.socket, method: str, request_id: int = 1) -> None:
    request = {"jsonrpc": "2.0", "method": method, "id": request_id}
    conn.sendall(json.dumps(request).encode() + b"\n")


def test_a_result_json_cannot_hold_becomes_an_error_reply(
    qapp: QtWidgets.QApplication, served: tuple[JsonRpcServer, socket.socket]
) -> None:
    _, conn = served
    _call(conn, "set", request_id=7)

    reply = _read_line(qapp, conn)

    assert reply["id"] == 7
    assert isinstance(reply["error"], dict)
    assert reply["error"]["code"] == _ERROR_REPLY_UNSERIALISABLE
    assert "not JSON-serialisable" in reply["error"]["message"]


def test_a_reply_over_the_client_limit_becomes_an_error_reply(
    qapp: QtWidgets.QApplication, served: tuple[JsonRpcServer, socket.socket]
) -> None:
    _, conn = served
    _call(conn, "huge", request_id=3)

    reply = _read_line(qapp, conn)

    assert reply["id"] == 3
    assert isinstance(reply["error"], dict)
    assert reply["error"]["code"] == _ERROR_REQUEST_TOO_LARGE


@pytest.mark.parametrize(
    "line",
    [b"[" * 200_000 + b"]" * 200_000, b"\xff\xfe\xfd", b"{not json"],
    ids=["too-deep", "not-text", "garbage"],
)
def test_an_undecodable_line_gets_a_parse_error_and_the_connection_survives(
    qapp: QtWidgets.QApplication, served: tuple[JsonRpcServer, socket.socket], line: bytes
) -> None:
    _, conn = served
    conn.sendall(line + b"\n")

    reply = _read_line(qapp, conn)

    assert isinstance(reply["error"], dict)
    assert reply["error"]["code"] == _ERROR_PARSE
    assert reply["id"] is None
    _call(conn, "ok", request_id=9)
    follow_up = _read_line(qapp, conn)
    assert follow_up["result"] == "fine"
    assert follow_up["id"] == 9


@pytest.mark.parametrize("value", [10**12, float("inf"), _MAX_WAIT_MS + 1])
def test_a_wait_is_limited(value: float) -> None:
    assert _clamp_wait(value) == _MAX_WAIT_MS


@pytest.mark.parametrize("value", [0, 250, -5, _MAX_WAIT_MS])
def test_a_reasonable_wait_is_kept(value: int) -> None:
    assert _clamp_wait(value) == value


def test_a_nan_wait_is_no_wait() -> None:
    assert _clamp_wait(float("nan")) == 0


def test_a_non_number_wait_is_left_for_the_method_to_reject() -> None:
    assert _clamp_wait("5000") == "5000"
    assert _clamp_wait(True) is True
    assert _clamp_wait(None) is None


def test_every_timeout_key_of_a_call_is_limited() -> None:
    bounded = _bounded_waits(
        {"ref": "w1", "timeout_ms": 10**12, "wait_timeout_ms": 10**12, "idle_ms": 10**12}
    )

    assert bounded == {
        "ref": "w1",
        "timeout_ms": _MAX_WAIT_MS,
        "wait_timeout_ms": _MAX_WAIT_MS,
        "idle_ms": _MAX_WAIT_MS,
    }


def test_params_without_a_wait_are_passed_through_untouched() -> None:
    params = {"ref": "w1"}

    assert _bounded_waits(params) is params
