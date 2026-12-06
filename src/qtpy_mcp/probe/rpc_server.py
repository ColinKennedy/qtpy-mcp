"""Newline-delimited JSON-RPC 2.0 server over QTcpServer."""

from __future__ import annotations

import hmac
import json
import logging
from collections.abc import Callable
from typing import Any, cast

from qtpy_mcp.probe._qt import QtCore, QtNetwork, scoped

QObject = QtCore.QObject
QTimer = QtCore.QTimer
Slot = QtCore.Slot
QHostAddress = QtNetwork.QHostAddress
QTcpServer = QtNetwork.QTcpServer

logger = logging.getLogger(__name__)

ERROR_METHOD_NOT_FOUND = -32601
ERROR_INVALID_REQUEST = -32600
ERROR_INVALID_PARAMS = -32602
ERROR_INTERNAL = -32000
ERROR_UNAUTHORIZED = -32001
ERROR_REQUEST_TOO_LARGE = -32002

# A request is one JSON line (method name and a few parameters), so this is generous. It
# bounds memory used by a client that never sends a newline.
MAX_REQUEST_BYTES = 4 * 1024 * 1024


def _pop_line(buffer: bytes) -> tuple[bytes | None, bytes]:
    idx = buffer.find(b"\n")
    if idx == -1:
        return None, buffer
    return buffer[:idx], buffer[idx + 1 :]


def _token_matches(supplied: object, expected: str) -> bool:
    """Constant-time token check (bytes, so non-ASCII input cannot raise)."""
    if not isinstance(supplied, str):
        return False
    return hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8"))


class JsonRpcServer(QObject):
    """JSON-RPC 2.0 server integrated with the Qt event loop via QTcpServer."""

    def __init__(
        self,
        handler: Callable[[str, dict[str, Any]], Any],
        parent: QObject | None = None,
        token: str | None = None,
    ) -> None:
        super().__init__(parent)
        self._handler = handler
        self._token = token
        self._server = QTcpServer(self)
        self._server.newConnection.connect(self._on_connection)
        self._buffers: dict[Any, bytes] = {}
        self._localhost = scoped(QHostAddress).SpecialAddress.LocalHost

    def start(self, port: int) -> bool:
        return bool(self._server.listen(self._localhost, port))

    def port(self) -> int:
        return int(self._server.serverPort())

    @Slot()
    def _on_connection(self) -> None:
        # The stubs declare a non-optional socket, but Qt returns None when none is pending.
        sock = cast("QtNetwork.QTcpSocket | None", self._server.nextPendingConnection())
        if sock is None:
            return
        self._buffers[sock] = b""
        sock.readyRead.connect(lambda s=sock: self._on_data(s))
        sock.disconnected.connect(lambda s=sock: self._cleanup(s))

    def _on_data(self, sock: Any) -> None:
        raw = bytes(sock.readAll())
        self._buffers[sock] = self._buffers.get(sock, b"") + raw
        while True:
            line, self._buffers[sock] = _pop_line(self._buffers[sock])
            if line is None:
                if len(self._buffers[sock]) > MAX_REQUEST_BYTES:
                    self._reject_oversized(sock)
                break
            if len(line) > MAX_REQUEST_BYTES:
                self._reject_oversized(sock)
                break
            line = line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except json.JSONDecodeError:
                continue
            # Run the handler from the event loop, not from inside readyRead: Qt does not emit
            # readyRead again while a slot for it is running, so a handler that spins a nested
            # event loop (a modal dialog opened by a click) would otherwise leave every other
            # request on this connection unanswered until the dialog closed.
            QTimer.singleShot(0, lambda s=sock, r=req: self._dispatch_later(s, r))

    def _dispatch_later(self, sock: Any, req: Any) -> None:
        if sock in self._buffers:  # not disconnected in the meantime
            self._dispatch(sock, req)

    def _reject_oversized(self, sock: Any) -> None:
        """Answer an oversized request and drop the connection."""
        self._buffers[sock] = b""
        self._write_response(
            sock,
            {
                "jsonrpc": "2.0",
                "error": {
                    "code": ERROR_REQUEST_TOO_LARGE,
                    "message": f"request exceeds {MAX_REQUEST_BYTES} bytes",
                },
                "id": None,
            },
        )
        sock.disconnectFromHost()

    def _write_response(self, sock: Any, resp: dict[str, Any]) -> None:
        sock.write(json.dumps(resp).encode("utf-8") + b"\n")
        sock.flush()

    def _dispatch(self, sock: Any, req: Any) -> None:
        if not isinstance(req, dict):
            self._write_response(
                sock,
                {
                    "jsonrpc": "2.0",
                    "error": {
                        "code": ERROR_INVALID_REQUEST,
                        "message": "Invalid Request: payload must be an object",
                    },
                    "id": None,
                },
            )
            return

        method = req.get("method", "")
        params = req.get("params", {})
        request_id = req.get("id")

        if self._token and not _token_matches(req.get("token", ""), self._token):
            self._write_response(
                sock,
                {
                    "jsonrpc": "2.0",
                    "error": {"code": ERROR_UNAUTHORIZED, "message": "unauthorized"},
                    "id": request_id,
                },
            )
            return

        if params is None:
            params = {}
        if not isinstance(params, dict):
            self._write_response(
                sock,
                {
                    "jsonrpc": "2.0",
                    "error": {
                        "code": ERROR_INVALID_PARAMS,
                        "message": "Invalid params: params must be an object",
                    },
                    "id": request_id,
                },
            )
            return

        try:
            result = self._handler(method, params)
            resp = {"jsonrpc": "2.0", "result": result, "id": request_id}
        except Exception as exc:  # the RPC boundary reports every handler failure to the caller
            logger.debug("probe method %r failed", method, exc_info=True)
            resp = {
                "jsonrpc": "2.0",
                "error": {"code": ERROR_INTERNAL, "message": str(exc)},
                "id": request_id,
            }

        self._write_response(sock, resp)

    def _cleanup(self, sock: Any) -> None:
        self._buffers.pop(sock, None)
        try:
            sock.deleteLater()
        except RuntimeError:
            return
