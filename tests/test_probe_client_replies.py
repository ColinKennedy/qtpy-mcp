"""Regressions found by the real-app suite in how the server matches probe replies.

* A request that timed out used to raise a bare ``TimeoutError`` (no message for the model)
  and leave its late reply on the socket, to be read as the answer to the next call.
* The client held a lock while awaiting a reply, so one slow request (a click that opened a
  modal dialog) blocked every other tool call.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator

import pytest

from qtpy_mcp.json_types import JsonObject
from qtpy_mcp.server.probe_client import ProbeClient, ProbeConnectionError

pytestmark = [pytest.mark.requires_socket, pytest.mark.anyio]


@pytest.fixture
def anyio_backend() -> str:
    """Run the async tests on asyncio."""
    return "asyncio"


async def _serve(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter, delays: dict[str, float]
) -> None:
    """Echo server: replies with the method name after a per-method delay."""

    async def answer(req: JsonObject) -> None:
        await asyncio.sleep(delays.get(req["method"], 0))
        writer.write(
            json.dumps({"jsonrpc": "2.0", "result": req["method"], "id": req["id"]}).encode()
            + b"\n"
        )
        await writer.drain()

    tasks = []

    while line := await reader.readline():
        tasks.append(asyncio.create_task(answer(json.loads(line))))

    await asyncio.gather(*tasks, return_exceptions=True)
    writer.close()


@pytest.fixture
async def client_and_delays() -> AsyncIterator[tuple[ProbeClient, dict[str, float]]]:
    """Connect a client to a fake probe with per-method reply delays."""
    delays: dict[str, float] = {}
    server = await asyncio.start_server(lambda r, w: _serve(r, w, delays), "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    client = ProbeClient("127.0.0.1", port)
    await client.connect(retries=1)

    yield client, delays
    await client.close()
    server.close()
    await server.wait_closed()


async def test_timeout_is_a_readable_error_and_a_late_reply_is_not_reused(
    client_and_delays: tuple[ProbeClient, dict[str, float]],
) -> None:
    """A late reply to a timed-out call is not given to the next call."""
    client, delays = client_and_delays
    delays["slow"] = 0.4

    with pytest.raises(ProbeConnectionError, match="did not answer 'slow'"):
        await client.call("slow", timeout=0.1)

    await asyncio.sleep(0.5)  # the abandoned reply arrives now
    assert "fast" == await client.call("fast")


async def test_a_slow_request_does_not_block_others(
    client_and_delays: tuple[ProbeClient, dict[str, float]],
) -> None:
    """A fast call completes while a slow one is pending."""
    client, delays = client_and_delays
    delays["slow"] = 0.5
    slow = asyncio.create_task(client.call("slow"))
    await asyncio.sleep(0.05)
    assert "fast" == await asyncio.wait_for(client.call("fast"), timeout=0.3)
    assert not slow.done()
    assert "slow" == await slow


async def test_probe_exit_fails_pending_calls_with_a_clear_error() -> None:
    """A hang-up fails the pending call and marks the client disconnected."""

    async def hang_up(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.readline()
        writer.close()

    server = await asyncio.start_server(hang_up, "127.0.0.1", 0)
    client = ProbeClient("127.0.0.1", server.sockets[0].getsockname()[1])
    await client.connect(retries=1)

    try:
        with pytest.raises(ProbeConnectionError, match="exited or crashed"):
            await client.call("anything")

        assert not client.connected
    finally:
        await client.close()
        server.close()
        await server.wait_closed()
