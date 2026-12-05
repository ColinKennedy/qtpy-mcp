"""Async TCP client for communicating with the probe's JSON-RPC server."""

from __future__ import annotations

import asyncio
import json
from typing import Any, ClassVar, Protocol

from mcp.server.mcpserver.exceptions import ToolError

from qtpy_mcp.server import config

SCREENSHOT_STREAM_LIMIT_BYTES = 16 * 1024 * 1024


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

    async def before_call(
        self, client: ProbeClient, method: str, params: dict[str, Any]
    ) -> int | None: ...

    def after_call(self, token: int, result: object, ok: bool) -> None: ...


class ProbeClient:
    """Connects to the probe's JSON-RPC TCP server and sends requests."""

    observer: ClassVar[CallObserver | None] = None

    def __init__(self, host: str = "127.0.0.1", port: int = 0, token: str = "") -> None:
        self._host = host
        self._port = port
        self._token = token
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._request_id = 0
        self._lock = asyncio.Lock()

    async def connect(self, retries: int = 5, delay: float = 1.0) -> None:
        """Connect to the probe with retries."""
        last_err: Exception | None = None
        for attempt in range(retries):
            try:
                # 16MB limit to handle large base64-encoded screenshots
                self._reader, self._writer = await asyncio.open_connection(
                    self._host,
                    self._port,
                    limit=SCREENSHOT_STREAM_LIMIT_BYTES,
                )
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
        return self._port

    @property
    def connected(self) -> bool:
        return self._writer is not None and not self._writer.is_closing()

    async def call(
        self, method: str, params: dict[str, Any] | None = None, timeout: float | None = None
    ) -> Any:
        """Send a JSON-RPC request and wait for the response.

        ``timeout`` (seconds) defaults to the configured action timeout.
        """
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
        self, method: str, params: dict[str, Any] | None = None, timeout: float | None = None
    ) -> Any:
        if not self.connected:
            raise ProbeConnectionError("Not connected to probe")

        async with self._lock:
            self._request_id += 1
            req = {
                "jsonrpc": "2.0",
                "method": method,
                "params": params or {},
                "id": self._request_id,
            }
            if self._token:
                req["token"] = self._token

            if self._writer is None or self._reader is None:
                raise ProbeConnectionError("Not connected to probe")

            self._writer.write(json.dumps(req).encode("utf-8") + b"\n")
            await self._writer.drain()

            line = await asyncio.wait_for(
                self._reader.readline(),
                timeout=config.current().action_timeout if timeout is None else timeout,
            )
            if not line:
                raise ProbeConnectionError("Connection closed by probe")

            resp = json.loads(line)
            if "error" in resp:
                err = resp["error"]
                raise ProbeError(f"Probe error: {err.get('message', err)}")
            return resp.get("result")

    async def close(self) -> None:
        if self._writer is not None:
            self._writer.close()
            try:
                await self._writer.wait_closed()
            except (OSError, ConnectionError):
                pass
            finally:
                self._writer = None
                self._reader = None
