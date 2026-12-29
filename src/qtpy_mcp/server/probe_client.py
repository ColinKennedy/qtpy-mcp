"""Async TCP client for communicating with the probe's JSON-RPC server."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import ClassVar, Protocol

from mcp.server.mcpserver.exceptions import ToolError

from qtpy_mcp import audit
from qtpy_mcp.json_types import JsonObject
from qtpy_mcp.server import config
from qtpy_mcp.untyped import ProbeResult

_SCREENSHOT_STREAM_LIMIT_BYTES = 16 * 1024 * 1024

logger = logging.getLogger(__name__)


class ProbeConnectionError(ToolError):
    """Raised when connection to the probe fails (message is shown to the model)."""


class ProbeError(ToolError, ValueError):
    """The probe reported an error (message is shown to the model)."""


class CallObserver(Protocol):
    """Sees every request a :class:`ProbeClient` sends (used by ``qt_codegen`` to record).

    ``before_call`` runs before the request goes out, so it can still ask the probe about the
    widgets involved (it may call ``client.call``; those nested calls are observed too, so
    an observer must ignore the methods it uses itself). It returns a token, or ``None`` to
    ignore this call. ``after_call`` then reports the outcome for a token.
    """

    async def before_call(self, client: ProbeClient, method: str, params: JsonObject) -> int | None:
        """Note a call about to be made and return a token for it."""

    def after_call(self, token: int, result: object, ok: bool) -> None:
        """Receive the outcome of the call that returned the token."""


class ProbeClient:
    """Connects to the probe's JSON-RPC TCP server and sends requests.

    Requests are matched to replies by id and several may be in flight at once. That matters
    when a handler runs a nested event loop (a modal dialog opened by a click): its reply
    only comes once the dialog closes, and other tools must still get through meanwhile. A
    request that times out is abandoned; its late reply is recognised by id and dropped, so
    it can never be mistaken for the answer to a later call.
    """

    observer: ClassVar[CallObserver | None] = None

    def __init__(self, host: str = "127.0.0.1", port: int = 0, token: str = "") -> None:
        """Prepare a client. The connection is made on first use."""
        self._host = host
        self._port = port
        self._token = token
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._reader_task: asyncio.Task[None] | None = None
        self._pending: dict[int, asyncio.Future[JsonObject]] = {}
        self._request_id = 0

    async def connect(self, retries: int = 5, delay: float = 1.0) -> None:
        """Connect to the probe with retries."""
        last_err: Exception | None = None

        for attempt in range(retries):
            try:
                # 16MB limit to handle large base64-encoded screenshots
                self._reader, self._writer = await asyncio.open_connection(
                    self._host,
                    self._port,
                    limit=_SCREENSHOT_STREAM_LIMIT_BYTES,
                )
                self._reader_task = asyncio.create_task(self._read_replies(self._reader))

                return
            except (OSError, ConnectionRefusedError) as exc:
                last_err = exc

                if attempt < retries - 1:
                    await asyncio.sleep(delay)

        raise ProbeConnectionError(
            f"Failed to connect to probe at {self._host}:{self._port} "
            f"after {retries} attempts: {last_err}"
        )

    @property
    def port(self) -> int:
        """Return the probe's port."""
        return self._port

    @property
    def endpoint(self) -> tuple[str, int]:
        """Return the probe's host and port."""
        return self._host, self._port

    @property
    def connected(self) -> bool:
        """Return whether the connection is open."""
        return (
            self._writer is not None
            and not self._writer.is_closing()
            and self._reader_task is not None
            and not self._reader_task.done()
        )

    async def _read_replies(self, reader: asyncio.StreamReader) -> None:
        """Hand each reply line to the call waiting for its id, until the socket closes."""
        reason = "Connection closed by probe (the app exited or crashed)"

        while True:
            try:
                line = await reader.readline()
            except (OSError, ValueError) as exc:
                reason = f"Connection to probe lost: {exc}"

                break

            if not line:
                break

            try:
                resp = json.loads(line)
            except json.JSONDecodeError:
                logger.warning("Dropped a malformed reply from the probe: %r", line[:200])

                continue

            reply_id = resp.get("id") if isinstance(resp, dict) else None
            waiter = self._pending.pop(reply_id, None) if isinstance(reply_id, int) else None

            if waiter is None:
                logger.debug("Dropped a late reply for an abandoned request: %r", line[:200])
            elif not waiter.done():
                waiter.set_result(resp)

        for waiter in self._pending.values():
            if not waiter.done():
                waiter.set_exception(ProbeConnectionError(reason))

        self._pending.clear()

    async def call(
        self, method: str, params: JsonObject | None = None, timeout: float | None = None
    ) -> ProbeResult:
        """Send a JSON-RPC request and wait for the response (audited when enabled).

        ``timeout`` (seconds) defaults to the configured action timeout.
        """
        outcome = "error"

        try:
            result = await self._observed(method, params, timeout)
            outcome = "ok"

            return result
        finally:
            audit.record(
                "probe_call",
                port=self._port,
                method=method,
                params=audit.redact_params(method, params or {}),
                outcome=outcome,
            )

    async def _observed(
        self, method: str, params: JsonObject | None = None, timeout: float | None = None
    ) -> ProbeResult:
        observer = ProbeClient.observer

        if observer is None:
            return await self._send(method, params, timeout)

        token = await observer.before_call(self, method, dict(params or {}))

        try:
            result = await self._send(method, params, timeout)
        except ToolError:
            if token is not None:
                observer.after_call(token, None, ok=False)

            raise

        if token is not None:
            observer.after_call(token, result, ok=True)

        return result

    async def _send(
        self, method: str, params: JsonObject | None = None, timeout: float | None = None
    ) -> ProbeResult:
        if not self.connected or self._writer is None:
            raise ProbeConnectionError("Not connected to probe")

        self._request_id += 1
        request_id = self._request_id
        req = {
            "jsonrpc": "2.0",
            "method": method,
            "params": params or {},
            "id": request_id,
        }

        if self._token:
            req["token"] = self._token

        waiter: asyncio.Future[JsonObject] = asyncio.get_running_loop().create_future()
        self._pending[request_id] = waiter

        try:
            self._writer.write(json.dumps(req).encode("utf-8") + b"\n")
            await self._writer.drain()
            timeout = config.current().action_timeout if timeout is None else timeout

            try:
                resp = await asyncio.wait_for(waiter, timeout=timeout)
            except asyncio.TimeoutError as exc:  # builtin TimeoutError only from Python 3.11
                raise ProbeConnectionError(
                    f"The app did not answer {method!r} within {timeout:g}s. Its GUI thread is "
                    "probably blocked (a long handler, or an event loop that is not running), "
                    "or a handler is still waiting on a modal dialog. Other calls still work "
                    "while a modal dialog is open; use qt_dialog to answer it."
                ) from exc
        except OSError as exc:
            raise ProbeConnectionError(f"Connection to probe lost: {exc}") from exc
        finally:
            self._pending.pop(request_id, None)

        _raise_probe_error(resp)

        return resp.get("result")  # type: ignore[return-value]  # shape is per method

    async def close(self) -> None:
        """Close the connection and stop reading."""
        if self._reader_task is not None:
            self._reader_task.cancel()

            try:
                await self._reader_task
            except asyncio.CancelledError:
                # NOTE: the connection is being closed; this outcome is expected.
                pass

            self._reader_task = None

        if self._writer is not None:
            self._writer.close()

            try:
                await self._writer.wait_closed()
            except (OSError, ConnectionError):
                # NOTE: the connection is being closed; this outcome is expected.
                pass
            finally:
                self._writer = None
                self._reader = None


def _raise_probe_error(resp: JsonObject) -> None:
    """Raise ``ProbeError`` if the reply carries an error."""
    if "error" in resp:
        err = resp["error"]
        message = err.get("message", err) if isinstance(err, dict) else err

        raise ProbeError(f"Probe error: {message}")
