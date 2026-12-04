"""Entry point: ``qtpy-mcp`` / ``python -m qtpy_mcp.server`` (MCP over stdio)."""

from __future__ import annotations

import argparse
import sys

from qtpy_mcp import __version__
from qtpy_mcp.server import capabilities


def _parser() -> argparse.ArgumentParser:
    groups = "\n".join(f"  {name:9} {text}" for name, text in capabilities.GROUPS.items())
    parser = argparse.ArgumentParser(
        prog="qtpy-mcp",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=(
            f"qtpy-mcp {__version__}\n\n"
            "MCP server (stdio) for Qt apps and DCCs. Start it from your MCP client; it finds\n"
            "every running app that has the probe installed (see README) and routes tool\n"
            "calls by window title, process id, name or description."
        ),
        epilog=(
            "capability groups:\n"
            f"{groups}\n\n"
            "Default: every group except eval. Plain names replace the default set (core is\n"
            "always on); +name / -name change it, e.g. --capabilities=-input,-app."
        ),
    )
    parser.add_argument("--version", action="store_true", help="print the version and exit")
    parser.add_argument(
        "--capabilities",
        metavar="GROUPS",
        help="comma-separated capability groups to expose (env: QTPY_MCP_CAPABILITIES)",
    )
    parser.add_argument(
        "--read-only",
        action="store_true",
        help="expose only tools that never change the app (env: QTPY_MCP_READ_ONLY=1)",
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    parser = _parser()
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    if args.version:
        print(f"qtpy-mcp {__version__}")  # noqa: T201
        return
    try:
        config = capabilities.config_from_args(args.capabilities, args.read_only)
    except capabilities.CapabilitiesError as exc:
        parser.error(str(exc))
    from qtpy_mcp.server.mcp_server import mcp

    capabilities.apply(config)
    mcp.run()


if __name__ == "__main__":
    main()
