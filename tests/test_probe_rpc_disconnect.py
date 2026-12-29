"""Regression for QTMCP-005: a handler running a nested event loop outlives its client.

The reply must be dropped and logged, not written to the already-deleted socket
(``RuntimeError``).
"""

from __future__ import annotations

import gc
import json
import logging
import socket
import sys
import time
import weakref

import pytest

from qtpy_mcp.probe._qt import QT_BINDING, QtCore, QtNetwork, QtWidgets, is_valid_wrapper
from qtpy_mcp.probe.rpc_server import JsonRpcServer

pytestmark = pytest.mark.qt


def _pump(qapp: QtWidgets.QApplication, seconds: float) -> None:
    deadline = time.monotonic() + seconds

    while time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.005)


@pytest.mark.requires_socket
def test_reply_to_a_client_that_disconnected_mid_handler_is_dropped(
    qapp: QtWidgets.QApplication, caplog: pytest.LogCaptureFixture
) -> None:
    """A reply to a departed client is logged and dropped without error."""
    holder: dict[str, socket.socket] = {}
    ran: list[str] = []

    def handler(method: str, params: dict[str, object]) -> str:
        holder["conn"].close()  # the client goes away while the click is still running
        loop = QtCore.QEventLoop()
        QtCore.QTimer.singleShot(200, loop.quit)
        loop.exec() if hasattr(loop, "exec") else loop.exec_()
        ran.append(method)

        return "done"

    server = JsonRpcServer(handler)
    assert server.start(0)
    conn = socket.create_connection(("127.0.0.1", server.port()), timeout=5)
    holder["conn"] = conn
    request = {"jsonrpc": "2.0", "method": "click", "id": 1}
    conn.sendall(json.dumps(request).encode() + b"\n")

    errors: list[BaseException] = []

    with caplog.at_level(logging.DEBUG, logger="qtpy_mcp.probe.rpc_server"):
        previous = sys.excepthook
        sys.excepthook = lambda tp, val, tb: errors.append(val)

        try:
            _pump(qapp, 1.0)
        finally:
            sys.excepthook = previous

    server._server.close()
    server.setParent(None)
    server.deleteLater()
    qapp.processEvents()

    assert ["click"] == ran
    assert not errors, errors
    assert any("client disconnected" in rec.getMessage() for rec in caplog.records)


def _delete_now(sock: object) -> None:
    shiboken = pytest.importorskip("shiboken6")
    shiboken.delete(sock)


@pytest.mark.skipif(QT_BINDING != "PySide6", reason="deletes the socket with shiboken6")
@pytest.mark.requires_socket
def test_reply_to_a_socket_deleted_without_a_disconnect_signal_is_dropped(
    qapp: QtWidgets.QApplication, caplog: pytest.LogCaptureFixture
) -> None:
    """QTMCP-005 in Houdini: the socket's C++ object dies while still registered."""
    deleted: list[object] = []

    def handler(method: str, params: dict[str, object]) -> str:
        for sock in list(server._buffers):
            _delete_now(sock)  # no ``disconnected`` signal reaches _cleanup
            deleted.append(sock)

        return "done"

    server = JsonRpcServer(handler)
    assert server.start(0)
    conn = socket.create_connection(("127.0.0.1", server.port()), timeout=5)
    conn.sendall(json.dumps({"jsonrpc": "2.0", "method": "read", "id": 1}).encode() + b"\n")

    errors: list[BaseException] = []

    with caplog.at_level(logging.DEBUG, logger="qtpy_mcp.probe.rpc_server"):
        previous = sys.excepthook
        sys.excepthook = lambda tp, val, tb: errors.append(val)

        try:
            _pump(qapp, 0.5)
        finally:
            sys.excepthook = previous

    conn.close()
    server._server.close()

    assert deleted
    assert not errors, errors
    assert any("dropped a reply" in rec.getMessage() for rec in caplog.records)


@pytest.mark.slow
@pytest.mark.skipif(QT_BINDING != "PySide6", reason="checks Shiboken socket wrapper lifetime")
@pytest.mark.requires_socket
def test_disconnected_clients_release_their_socket_wrappers(qapp: QtWidgets.QApplication) -> None:
    """Disconnecting frees the server's per-socket state."""
    handled: list[str] = []

    def handle(method: str, params: dict[str, object]) -> dict[str, object]:
        handled.append(method)

        return {}

    server = JsonRpcServer(handle)
    assert server.start(0)
    sockets: list[weakref.ReferenceType[QtNetwork.QTcpSocket]] = []

    def wait_for_connections(count: int) -> None:
        deadline = time.monotonic() + 2

        while len(server._buffers) != count:
            assert time.monotonic() < deadline, (count, len(server._buffers))
            qapp.processEvents()
            time.sleep(0.001)

    try:
        for index in range(80):
            with socket.create_connection(("127.0.0.1", server.port()), timeout=2) as client:
                wait_for_connections(1)
                sockets.append(weakref.ref(next(iter(server._buffers))))
                client.sendall(
                    json.dumps({"jsonrpc": "2.0", "method": "ping", "id": index}).encode() + b"\n"
                )
                deadline = time.monotonic() + 2

                while len(handled) <= index:
                    assert time.monotonic() < deadline, "RPC request was not dispatched"
                    qapp.processEvents()
                    time.sleep(0.001)

            wait_for_connections(0)
            qapp.processEvents()
            qapp.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)

        _pump(qapp, 0.05)
        qapp.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        gc.collect()
        retained = [index for index, sock in enumerate(sockets) if sock() is not None]
        # PySide6 6.5 can keep the latest wrapper until the next acceptance.
        # The previous wrapper must be released instead of accumulating.
        assert retained in ([], [len(sockets) - 1]), retained
        latest = sockets[-1]()
        assert latest is None or not is_valid_wrapper(latest)
    finally:
        server.close()
        server.deleteLater()
        qapp.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
