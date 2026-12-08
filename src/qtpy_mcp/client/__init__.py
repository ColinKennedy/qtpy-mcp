"""Plain Python access to a running probe — no agent, MCP client or MCP server needed.

Connects straight to the probe's JSON-RPC TCP socket (reusing
``qtpy_mcp.server.probe_client.ProbeClient`` and ``qtpy_mcp.server.instances.InstanceManager``
for the wire protocol and instance discovery/routing), the same way
``tests/test_multiprocess.py`` does. This is what ``qtpy_mcp.pytest_plugin`` and
``qtpy_mcp.client.codegen`` are built on, and what a hand-written pytest file should import
directly::

    from qtpy_mcp.client import QtClient

    def test_increment_button() -> None:
        with QtClient.connect() as qt:
            btn = qt.find_widget(object_name="IncrementButton")["widgets"][0]["ref"]
            qt.click(btn)
            label = qt.find_widget(object_name="CounterLabel")["widgets"][0]["ref"]
            assert "1" in qt.get_text(label)["text"]

An async equivalent, :class:`AsyncQtClient`, is available for callers already running an
event loop (e.g. inside ``pytest-asyncio`` tests).
"""

from __future__ import annotations

from qtpy_mcp.client._async import AsyncQtClient
from qtpy_mcp.client._sync import QtClient
from qtpy_mcp.client.errors import QtClientError
from qtpy_mcp.client.inprocess import InProcessAsyncClient, InProcessQtClient

__all__ = [
    "AsyncQtClient",
    "InProcessAsyncClient",
    "InProcessQtClient",
    "QtClient",
    "QtClientError",
    "connect",
    "connect_async",
]


def connect(instance: str | int | None = None) -> QtClient:
    """Shorthand for ``QtClient.connect(instance)``."""
    return QtClient.connect(instance)


async def connect_async(instance: str | int | None = None) -> AsyncQtClient:
    """Shorthand for ``await AsyncQtClient.connect(instance)``."""
    return await AsyncQtClient.connect(instance)
