"""Entry point: ``qtpy-mcp`` / ``python -m qtpy_mcp.server`` (MCP over stdio or HTTP)."""

from __future__ import annotations

import argparse
import logging
import sys

import anyio
from mcp.server.transport_security import TransportSecuritySettings

from qtpy_mcp import __version__
from qtpy_mcp.server import capabilities, config

logger = logging.getLogger("qtpy_mcp.server")


def _parser() -> argparse.ArgumentParser:
    groups = "\n".join(f"  {name:9} {text}" for name, text in capabilities.GROUPS.items())
    parser = argparse.ArgumentParser(
        prog="qtpy-mcp",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=(
            f"qtpy-mcp {__version__}\n\n"
            "MCP server for Qt apps and DCCs (stdio by default, streamable HTTP with --port).\n"
            "Start it from your MCP client; it finds every running app that has the probe\n"
            "installed (see README) and routes tool calls by window title, process id, name\n"
            "or description."
        ),
        epilog=(
            "Every option can also be set by the environment variable shown in its help and\n"
            "by a key in the --config file. Precedence: CLI flag > environment > config file\n"
            "> default.\n\n"
            "capability groups:\n"
            f"{groups}\n\n"
            "Default: core, input, widgets, assert, lifecycle, attach. Plain names replace the\n"
            "default set (core is always on); +name / -name change it, e.g.\n"
            "--capabilities=+window,+evidence,+app. 'all' is every group, eval included."
        ),
    )
    parser.add_argument("--version", action="store_true", help="print the version and exit")
    parser.add_argument(
        "--config",
        metavar="FILE",
        help=f"TOML config file, e.g. qtpy-mcp.toml (env: {config.ENV_CONFIG})",
    )

    for option in config.OPTIONS:
        text = f"{option.help} (env: {option.env})"

        if option.key == "read_only":
            parser.add_argument(
                option.flag, dest=option.key, action="store_const", const=True, help=text
            )
        elif option.key == "redact":
            parser.add_argument(
                option.flag, dest=option.key, action="append", metavar="REGEX", help=text
            )
        elif option.key == "capabilities":
            parser.add_argument(option.flag, dest=option.key, metavar="GROUPS", help=text)
        else:
            parser.add_argument(
                option.flag,
                dest=option.key,
                metavar=option.key.upper().replace("_", "-"),
                help=text,
            )

    return parser


def _transport_security(settings: config.Settings) -> TransportSecuritySettings | None:
    """DNS-rebinding rules for ``--allowed-hosts``; ``None`` keeps the SDK default."""
    if not settings.allowed_hosts:
        return None

    hosts = ["127.0.0.1:*", "localhost:*", "[::1]:*"]
    origins = ["http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*"]

    for host in settings.allowed_hosts:
        hosts += [host, f"{host}:*"] if ":" not in host else [host]
        origins += [f"http://{host}", f"http://{host}:*"] if ":" not in host else [f"http://{host}"]

    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True, allowed_hosts=hosts, allowed_origins=origins
    )


async def _serve(settings: config.Settings) -> None:
    """Run the MCP server on the configured transport until it ends."""
    # NOTE: Qt is optional; this module must load without it.
    from qtpy_mcp.server import mcp_server

    async with anyio.create_task_group() as tasks:
        if settings.idle_timeout > 0:
            tasks.start_soon(mcp_server.instance_manager.run_idle_reaper, settings.idle_timeout)

        try:
            if settings.transport == "http":
                await mcp_server.mcp.run_streamable_http_async(
                    host=settings.host,
                    port=settings.port,
                    transport_security=_transport_security(settings),
                )
            else:
                await mcp_server.mcp.run_stdio_async()
        finally:
            tasks.cancel_scope.cancel()


def main(argv: list[str] | None = None) -> None:
    """Parse the command line and run the MCP server."""
    parser = _parser()
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)

    if args.version:
        print(f"qtpy-mcp {__version__}")  # noqa: T201

        return

    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(levelname)s %(message)s")
    cli = {key: value for key, value in vars(args).items() if key not in {"version", "config"}}

    try:
        settings = config.resolve(cli, config_path=args.config)
    except config.ConfigError as exc:
        parser.error(str(exc))

    # NOTE: Qt is optional; this module must load without it.
    from qtpy_mcp.server import mcp_server  # noqa: F401  (registers the tools)

    config.apply(settings)
    warning = config.http_warning(settings)

    if warning:
        logger.warning(warning)

    anyio.run(_serve, settings)


if __name__ == "__main__":
    main()
