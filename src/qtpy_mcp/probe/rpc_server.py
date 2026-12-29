"""Newline-delimited JSON-RPC 2.0 server over QTcpServer."""

from __future__ import annotations

import hmac
import json
import logging
from collections import deque
from collections.abc import Callable, Mapping

from qtpy_mcp.json_types import JSON, JsonObject
from qtpy_mcp.probe._qt import QtCore, QtNetwork, is_valid_wrapper, optional, scoped

QObject = QtCore.QObject
_QTimer = QtCore.QTimer
_Slot = QtCore.Slot
_QHostAddress = QtNetwork.QHostAddress
_QTcpServer = QtNetwork.QTcpServer

logger = logging.getLogger(__name__)

_ERROR_INVALID_REQUEST = -32600
_ERROR_INVALID_PARAMS = -32602
_ERROR_INTERNAL = -32000
_ERROR_UNAUTHORIZED = -32001
_ERROR_REQUEST_TOO_LARGE = -32002
_ERROR_REPLY_UNSERIALISABLE = -32003
_ERROR_PARSE = -32700

# A request is one JSON line (method name and a few parameters), so this is generous. It
# bounds memory used by a client that never sends a newline.
_MAX_REQUEST_BYTES = 4 * 1024 * 1024
# The MCP server reads one reply per line with a 16 MiB limit; a longer line makes it drop the
# whole connection ("Connection to probe lost") instead of failing the one call. Answer with
# an error that says what happened before that point.
_MAX_REPLY_BYTES = 15 * 1024 * 1024


class _SocketServer(_QTcpServer):
    """Create accepted sockets with a native wrapper owned by the Python binding."""

    def incomingConnection(self, socketDescriptor: int) -> None:
        sock = QtNetwork.QTcpSocket(self)

        if not sock.setSocketDescriptor(socketDescriptor):
            logger.warning("Unable to adopt an accepted RPC socket: '%s'", sock.errorString())
            sock.deleteLater()

            return

        self.addPendingConnection(sock)


class JsonRpcServer(QObject):
    """JSON-RPC 2.0 server integrated with the Qt event loop via QTcpServer."""

    def __init__(
        self,
        handler: Callable[[str, JsonObject], object],
        parent: QObject | None = None,
        token: str | None = None,
    ) -> None:
        """Serve requests with the handler once ``start`` is called."""
        super().__init__(parent)
        self._handler = handler
        self._token = token
        self._server = _SocketServer(self)
        self._server.newConnection.connect(self._on_connection)
        self._buffers: dict[QtNetwork.QTcpSocket, bytes] = {}
        self._pending: deque[tuple[QtNetwork.QTcpSocket, JSON] | QtNetwork.QTcpSocket] = deque()
        self._deferred_timer = _QTimer(self)
        self._deferred_timer.setSingleShot(True)
        self._deferred_timer.timeout.connect(self._run_next)
        self._closed = False
        self._localhost = scoped(_QHostAddress).SpecialAddress.LocalHost

    def start(self, port: int) -> bool:
        """Listen on the local port, returning whether it succeeded."""
        return bool(self._server.listen(self._localhost, port))

    def port(self) -> int:
        """Return the port being listened on."""
        return int(self._server.serverPort())

    def close(self) -> None:
        """Stop serving: no Python callback of this server runs after this returns.

        Called when the host is about to exit. A host such as Nuke finalises Python right after
        ``aboutToQuit``; a socket or timer callback that Qt delivers after that calls into Python
        without a thread state and crashes the host.
        """
        # Safe to call in any state is this function's contract.
        if self._closed:  # colint: ignore[API-001]
            return

        self._closed = True
        self._server.close()
        _disconnect(self._server.newConnection.disconnect, "server newConnection")

        for sock in list(self._buffers):
            self._drop_socket(sock)

        self._buffers.clear()
        self._deferred_timer.stop()

        while self._pending:
            work = self._pending.popleft()

            if isinstance(work, QtNetwork.QTcpSocket):
                _release_socket(work)

    def _drop_socket(self, sock: QtNetwork.QTcpSocket) -> None:
        _disconnect_socket(sock)
        _abort(sock)
        _detach_socket(sock)

    @_Slot()
    def _on_connection(self) -> None:
        if self._closed:
            return

        # The stubs declare a non-optional socket, but Qt returns None when none is pending.
        sock = optional(self._server.nextPendingConnection())

        if sock is None:
            return

        self._buffers[sock] = b""
        sock.readyRead.connect(lambda s=sock: self._on_data(s))
        sock.disconnected.connect(lambda s=sock: self._cleanup(s))

    def _on_data(self, sock: QtNetwork.QTcpSocket) -> None:
        if self._closed:
            return

        raw = bytes(sock.readAll())
        self._buffers[sock] = self._buffers.get(sock, b"") + raw

        while True:
            line, self._buffers[sock] = _pop_line(self._buffers[sock])

            if line is None:
                if len(self._buffers[sock]) > _MAX_REQUEST_BYTES:
                    self._reject_oversized(sock)

                break

            if len(line) > _MAX_REQUEST_BYTES:
                self._reject_oversized(sock)

                break

            line = line.strip()

            if not line:
                continue

            req, problem = _parse_line(line)

            if problem is not None:
                logger.debug("rejected a request line that is not JSON (%d bytes)", len(line))
                self._write_response(
                    sock,
                    {
                        "jsonrpc": "2.0",
                        "error": {"code": _ERROR_PARSE, "message": f"Parse error: {problem[:200]}"},
                        "id": None,
                    },
                )

                continue

            # Run the handler from the event loop, not from inside readyRead: Qt does not emit
            # readyRead again while a slot for it is running, so a handler that spins a nested
            # event loop (a modal dialog opened by a click) would otherwise leave every other
            # request on this connection unanswered until the dialog closed.
            self._defer((sock, req))

    def _defer(self, work: tuple[QtNetwork.QTcpSocket, JSON] | QtNetwork.QTcpSocket) -> None:
        # Keep socket and request references in a Python queue. PySide 6.5 can
        # retain singleShot callables and their arguments even after they run.
        self._pending.append(work)

        if not self._deferred_timer.isActive():
            self._deferred_timer.start(0)

    @_Slot()
    def _run_next(self) -> None:
        if self._closed or not self._pending:
            return

        work = self._pending.popleft()

        # Arrange the next dispatch before running a handler so a nested dialog
        # can still process a second request from any client.
        if self._pending:
            self._deferred_timer.start(0)

        if isinstance(work, QtNetwork.QTcpSocket):
            _release_socket(work)
        else:
            self._dispatch_later(*work)

    def _dispatch_later(self, sock: QtNetwork.QTcpSocket, req: JSON) -> None:
        if self._closed:
            return

        if sock not in self._buffers:  # disconnected in the meantime
            logger.debug("dropped a request: client disconnected before it ran")

            return

        if not is_valid_wrapper(sock):
            logger.debug("dropped a request: client socket deleted before it ran")
            self._buffers.pop(sock, None)

            return

        self._dispatch(sock, req)

    def _reject_oversized(self, sock: QtNetwork.QTcpSocket) -> None:
        """Answer an oversized request and drop the connection."""
        self._buffers[sock] = b""
        self._write_response(
            sock,
            {
                "jsonrpc": "2.0",
                "error": {
                    "code": _ERROR_REQUEST_TOO_LARGE,
                    "message": f"request exceeds {_MAX_REQUEST_BYTES} bytes",
                },
                "id": None,
            },
        )
        sock.disconnectFromHost()

    def _write_response(self, sock: QtNetwork.QTcpSocket, resp: Mapping[str, object]) -> None:
        # A handler may run a nested event loop (a modal dialog), during which the client can
        # disconnect; _cleanup then forgets the socket and schedules its deletion, so writing
        # to it would raise "already deleted". The caller is gone: log and drop the reply.
        if sock not in self._buffers:
            logger.debug("dropped a reply for id %r: client disconnected", resp.get("id"))

            return

        # The socket can also be deleted while still registered (its ``disconnected`` signal
        # never reached _cleanup, e.g. a host that deletes it with its parent). Forget it.
        if not is_valid_wrapper(sock):
            logger.debug("dropped a reply for id %r: client socket deleted", resp.get("id"))
            self._buffers.pop(sock, None)

            return

        payload = _encode_reply(resp)

        if not _write_and_flush(sock, payload):
            logger.debug(
                "dropped a reply for id %r: client socket deleted mid-write", resp.get("id")
            )
            self._buffers.pop(sock, None)

    def _dispatch(self, sock: QtNetwork.QTcpSocket, req: JSON) -> None:
        if not isinstance(req, dict):
            self._write_response(
                sock,
                {
                    "jsonrpc": "2.0",
                    "error": {
                        "code": _ERROR_INVALID_REQUEST,
                        "message": "Invalid Request: payload must be an object",
                    },
                    "id": None,
                },
            )

            return

        method = req.get("method", "")
        params = req.get("params", {})
        request_id = req.get("id")

        if not isinstance(method, str):
            self._write_response(
                sock,
                {
                    "jsonrpc": "2.0",
                    "error": {
                        "code": _ERROR_INVALID_REQUEST,
                        "message": "Invalid Request: method must be a string",
                    },
                    "id": request_id,
                },
            )

            return

        if self._token and not _token_matches(req.get("token", ""), self._token):
            self._write_response(
                sock,
                {
                    "jsonrpc": "2.0",
                    "error": {"code": _ERROR_UNAUTHORIZED, "message": "unauthorized"},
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
                        "code": _ERROR_INVALID_PARAMS,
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
                "error": {"code": _ERROR_INTERNAL, "message": str(exc)},
                "id": request_id,
            }

        self._write_response(sock, resp)

    def _cleanup(self, sock: QtNetwork.QTcpSocket) -> None:
        if self._closed or sock not in self._buffers:
            return

        self._buffers.pop(sock, None)
        # Detach after the signal returns. Shiboken can otherwise retain a
        # deleted socket under its QTcpServer parent for the server's lifetime.
        self._defer(sock)


def _pop_line(buffer: bytes) -> tuple[bytes | None, bytes]:
    idx = buffer.find(b"\n")

    if idx == -1:
        return None, buffer

    return buffer[:idx], buffer[idx + 1 :]


def _parse_line(line: bytes) -> tuple[JSON, str | None]:
    """``(request, None)`` for a JSON line, or ``(None, reason)`` when it cannot be decoded.

    Deeply nested input raises ``RecursionError`` from the decoder and bytes that are not valid
    text raise ``UnicodeDecodeError``; neither may escape into the Qt slot that read the line.
    """
    try:
        return json.loads(line), None
    except (ValueError, RecursionError) as exc:  # JSONDecodeError and UnicodeDecodeError are both
        return None, f"{type(exc).__name__}: {exc}"


def _token_matches(supplied: object, expected: str) -> bool:
    """Constant-time token check (bytes, so non-ASCII input cannot raise)."""
    if not isinstance(supplied, str):
        return False

    return hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8"))


def _disconnect_socket(sock: QtNetwork.QTcpSocket) -> None:
    _disconnect(sock.readyRead.disconnect, "client readyRead")
    _disconnect(sock.disconnected.disconnect, "client disconnected")


def _release_socket(sock: QtNetwork.QTcpSocket) -> None:
    if not is_valid_wrapper(sock):
        return

    _disconnect_socket(sock)
    _detach_socket(sock)


def _detach_socket(sock: QtNetwork.QTcpSocket) -> None:
    try:
        sock.setParent(None)
    except RuntimeError as exc:
        logger.debug("client socket already deleted before detaching from its server: '%s'", exc)

        return

    _delete_later(sock)


def _disconnect(disconnect: Callable[[], object], what: str) -> None:
    """Drop every Python slot connected to a signal (pass its bound ``disconnect``)."""
    try:
        disconnect()
    except (RuntimeError, TypeError) as exc:
        logger.debug("nothing to disconnect on '%s': '%s'", what, exc)


def _abort(sock: QtNetwork.QTcpSocket) -> None:
    try:
        sock.abort()
    except RuntimeError as exc:
        logger.debug("client socket already deleted, not aborted: '%s'", exc)


def _error_reply(request_id: object, code: int, message: str) -> bytes:
    error = {"jsonrpc": "2.0", "error": {"code": code, "message": message}, "id": request_id}

    return json.dumps(error).encode("utf-8") + b"\n"


def _encode_reply(resp: Mapping[str, object]) -> bytes:
    """One reply line; a result that cannot be encoded or is too large becomes an error reply.

    Without this a result JSON cannot express (or one past the client's line limit) would
    leave the caller waiting for its timeout, or cost it the connection.
    """
    request_id = resp.get("id")

    try:
        payload = json.dumps(resp).encode("utf-8") + b"\n"
    except (TypeError, ValueError, RecursionError) as exc:
        logger.warning("reply for id %r is not JSON-serialisable: '%s'", request_id, exc)

        return _error_reply(
            request_id, _ERROR_REPLY_UNSERIALISABLE, f"result is not JSON-serialisable: {exc}"
        )

    if len(payload) > _MAX_REPLY_BYTES:
        logger.warning("reply for id %r is %d bytes; over the limit", request_id, len(payload))

        return _error_reply(
            request_id,
            _ERROR_REQUEST_TOO_LARGE,
            f"reply is {len(payload)} bytes, over the {_MAX_REPLY_BYTES} byte limit; "
            "narrow the request (a ref, a smaller max_depth or max_results)",
        )

    return payload


def _write_and_flush(sock: QtNetwork.QTcpSocket, payload: bytes) -> bool:
    """Write one reply; ``False`` when the socket's C++ object is already deleted."""
    try:
        sock.write(payload)
    except RuntimeError as exc:
        logger.debug("client socket deleted before the reply was written: '%s'", exc)

        return False

    try:
        sock.flush()
    except RuntimeError as exc:
        logger.debug("client socket deleted before the reply was flushed: '%s'", exc)

        return False

    return True


def _delete_later(sock: QtNetwork.QTcpSocket) -> None:
    try:
        sock.deleteLater()
    except RuntimeError as exc:
        logger.debug("client socket already deleted: '%s'", exc)
