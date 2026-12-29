"""Print the size of the MCP tool list as a client receives it (``tools/list``).

Usage::

    python scripts/measure_tools.py [--capabilities core,input] [--read-only] [--per-tool]

Tokens are estimated as characters / 4 (a rough rule of thumb, not a tokenizer).
``--capabilities`` and ``--read-only`` are applied through ``QTPY_MCP_CAPABILITIES`` /
``QTPY_MCP_READ_ONLY`` before the server module is imported. Older versions of the
server ignore them, which keeps this script usable for before/after comparisons.
"""

from __future__ import annotations

import argparse
import asyncio
import os


def _parse_args() -> argparse.Namespace:
    """Read the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--capabilities", default="", help="comma-separated groups (sets QTPY_MCP_CAPABILITIES)"
    )
    parser.add_argument("--read-only", action="store_true")
    parser.add_argument("--per-tool", action="store_true", help="list the size of each tool")

    return parser.parse_args()


def _tool_sizes() -> list[tuple[int, str]]:
    """List each tool's schema size and name, largest first."""
    # NOTE: Qt is optional; this module must load without it.
    from qtpy_mcp.server import mcp_server

    tools = asyncio.run(mcp_server.mcp.list_tools())

    return sorted(
        ((len(t.model_dump_json(by_alias=True, exclude_none=True)), t.name) for t in tools),
        reverse=True,
    )


def main() -> None:
    """Print the size of the tool schemas the server publishes."""
    args = _parse_args()

    if args.capabilities:
        os.environ["QTPY_MCP_CAPABILITIES"] = args.capabilities

    if args.read_only:
        os.environ["QTPY_MCP_READ_ONLY"] = "1"

    sizes = _tool_sizes()

    if args.per_tool:
        for size, name in sizes:
            print(f"{size:7d}  {name}")  # noqa: T201

    total = sum(size for size, _ in sizes)
    print(f"tools={len(sizes)} chars={total} approx_tokens={total // 4}")  # noqa: T201


if __name__ == "__main__":
    main()
