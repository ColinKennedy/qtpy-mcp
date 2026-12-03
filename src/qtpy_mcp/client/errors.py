"""Errors raised by ``qtpy_mcp.client``.

A plain ``RuntimeError`` subclass, independent of the ``mcp`` package and of
``qtpy_mcp.server``'s ``ToolError`` hierarchy: this client talks straight to a probe's TCP
socket and never goes near the MCP protocol, so its errors should not require importing MCP
types either.
"""

from __future__ import annotations

__all__ = ["QtClientError"]


class QtClientError(RuntimeError):
    """Could not resolve a running instance, connect to its probe, or the probe errored."""
