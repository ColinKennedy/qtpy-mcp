"""Configuration: file, environment and flags, and what each option does."""

from __future__ import annotations

import logging
import os
import socket
import subprocess
import sys
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from pathlib import Path

import anyio
import httpx2
import pytest
from mcp import Client

from qtpy_mcp import registry
from qtpy_mcp.client.launcher import launch_and_wait, terminate
from qtpy_mcp.server import __main__ as main_module
from qtpy_mcp.server import capabilities, config, mcp_server
from qtpy_mcp.server.__main__ import main
from qtpy_mcp.server.instances import InstanceManager
from qtpy_mcp.server.probe_client import ProbeClient, ProbeConnectionError
from tests.fakes import call, probes, run

ROOT = Path(__file__).resolve().parent.parent
CLIENT_APP = ROOT / "tests" / "fixtures" / "client_app.py"


# ------------------------------------------------------- precedence, one case per option


@dataclass(frozen=True)
class Case:
    """One row of the test table."""

    toml: str
    env: str
    cli: str
    get: Callable[[config.Settings], object]
    from_file: object
    from_env: object
    from_cli: object


# Uses, or must run after, a definition above it, so it cannot move up.
CASES: dict[str, Case] = {  # colint: ignore[STY-004]
    "capabilities": Case(
        'capabilities = ["core", "vtk"]',
        "core,input",
        "core,app",
        lambda s: set(s.capabilities.groups),
        {"core", "vtk"},
        {"core", "input"},
        {"core", "app"},
    ),
    "read_only": Case(
        "read_only = true", "false", "true", lambda s: s.capabilities.read_only, True, False, True
    ),
    "os_input": Case(
        'os_input = "off"', "minimal", "on", lambda s: s.os_input, "off", "minimal", "on"
    ),
    "instance": Case('instance = "a"', "b", "c", lambda s: s.instance, "a", "b", "c"),
    "action_timeout": Case(
        "[timeouts]\naction = 1", "2", "3", lambda s: s.action_timeout, 1.0, 2.0, 3.0
    ),
    "wait_timeout": Case("[timeouts]\nwait = 1", "2", "3", lambda s: s.wait_timeout, 1.0, 2.0, 3.0),
    "screenshot_timeout": Case(
        "[timeouts]\nscreenshot = 1", "2", "3", lambda s: s.screenshot_timeout, 1.0, 2.0, 3.0
    ),
    "file_paths": Case(
        'file_paths = "absolute"',
        "relative",
        "absolute",
        lambda s: s.file_paths,
        "absolute",
        "relative",
        "absolute",
    ),
    "screenshot_max_width": Case(
        "[screenshot]\nmax_width = 100",
        "200",
        "300",
        lambda s: s.screenshot_max_width,
        100,
        200,
        300,
    ),
    "screenshot_max_height": Case(
        "[screenshot]\nmax_height = 100",
        "200",
        "300",
        lambda s: s.screenshot_max_height,
        100,
        200,
        300,
    ),
    "redact": Case(
        'redact = ["a"]',
        "b",
        "c",
        lambda s: [p.pattern for p in s.redact],
        ["a"],
        ["b"],
        ["c"],
    ),
    "transport": Case(
        'transport = "http"', "stdio", "http", lambda s: s.transport, "http", "stdio", "http"
    ),
    "host": Case('[http]\nhost = "h1"', "h2", "h3", lambda s: s.host, "h1", "h2", "h3"),
    "port": Case("[http]\nport = 8001", "8002", "8003", lambda s: s.port, 8001, 8002, 8003),
    "allowed_hosts": Case(
        '[http]\nallowed_hosts = ["a"]',
        "b,c",
        "d",
        lambda s: s.allowed_hosts,
        ("a",),
        ("b", "c"),
        ("d",),
    ),
    "idle_timeout": Case("idle_timeout = 10", "20", "30", lambda s: s.idle_timeout, 10, 20, 30),
}


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv(registry._ENV_DIR, str(tmp_path / "reg"))
    monkeypatch.delenv("QTPY_MCP_PORT", raising=False)
    monkeypatch.setattr(registry, "pid_alive", lambda pid: True)
    monkeypatch.setattr(mcp_server, "instance_manager", InstanceManager())
    # config.apply() exports the output dir for child processes; undo that after the test.
    monkeypatch.setenv("QTPY_MCP_EVIDENCE_DIR", "")
    monkeypatch.delenv("QTPY_MCP_EVIDENCE_DIR")

    for option in config.OPTIONS:
        monkeypatch.delenv(option.env, raising=False)

    monkeypatch.delenv(config.ENV_CONFIG, raising=False)
    config.apply(config.Settings())

    yield
    config.apply(config.Settings())


def use(**changes: object) -> config.Settings:
    """Apply default settings with the given changes."""
    settings = replace(config.Settings(), **changes)
    config.apply(settings)

    return settings


def write_config(tmp_path: Path, text: str) -> Path:
    """Write a config file and return its path."""
    path = tmp_path / "qtpy-mcp.toml"
    path.write_text(text, encoding="utf-8")

    return path


def test_every_option_has_a_precedence_case() -> None:
    """Every option has a precedence case."""
    # output_dir and secrets resolve paths and have their own tests below.
    assert {"output_dir", "secrets"} == {o.key for o in config.OPTIONS} - set(CASES)


@pytest.mark.parametrize("key", CASES)
def test_precedence_cli_over_env_over_file_over_default(key: str, tmp_path: Path) -> None:
    """Precedence CLI over env over file over default."""
    case = CASES[key]
    path = write_config(tmp_path, case.toml)
    env_name = next(o.env for o in config.OPTIONS if o.key == key)
    default = case.get(config.resolve({}, {}))

    assert case.get(config.resolve({}, {}, path)) == case.from_file
    assert case.get(config.resolve({}, {env_name: case.env}, path)) == case.from_env
    assert case.get(config.resolve({key: case.cli}, {env_name: case.env}, path)) == case.from_cli
    assert default != case.from_file  # the file really changed something


def test_output_dir_precedence_and_relative_to_config_file(tmp_path: Path) -> None:
    """Output dir precedence and relative to config file."""
    path = write_config(tmp_path, 'output_dir = "from-file"')
    env = {"QTPY_MCP_OUTPUT_DIR": str(tmp_path / "from-env")}
    assert config.resolve({}, {}, path).output_dir == (tmp_path / "from-file").resolve()
    assert config.resolve({}, env, path).output_dir == (tmp_path / "from-env").resolve()
    cli = {"output_dir": str(tmp_path / "from-cli")}
    assert config.resolve(cli, env, path).output_dir == (tmp_path / "from-cli").resolve()
    assert config.resolve({}, {}).output_dir is None


# wanna-split: ignore[WS204]
def test_secrets_precedence_and_relative_to_config_file(tmp_path: Path) -> None:
    """Secrets precedence and relative to config file."""
    (tmp_path / "file.env").write_text("A=file\n", encoding="utf-8")
    (tmp_path / "env.env").write_text("A=env\n", encoding="utf-8")
    (tmp_path / "cli.env").write_text("A=cli\n", encoding="utf-8")
    path = write_config(tmp_path, 'secrets = "file.env"')
    env = {"QTPY_MCP_SECRETS": str(tmp_path / "env.env")}
    assert {"A": "file"} == config.resolve({}, {}, path).secrets
    assert {"A": "env"} == config.resolve({}, env, path).secrets
    assert {"A": "cli"} == config.resolve({"secrets": str(tmp_path / "cli.env")}, env, path).secrets


def test_config_path_comes_from_the_environment(tmp_path: Path) -> None:
    """Config path comes from the environment."""
    path = write_config(tmp_path, 'instance = "from-file"')
    assert "from-file" == config.resolve({}, {config.ENV_CONFIG: str(path)}).instance


# wanna-split: ignore[WS204]
def test_defaults() -> None:
    """Defaults."""
    settings = config.resolve({}, {})
    assert "stdio" == settings.transport
    assert "127.0.0.1" == settings.host
    assert settings.capabilities == capabilities.CapabilitiesConfig()
    assert 30 == settings.action_timeout
    assert 0 == settings.idle_timeout
    assert "relative" == settings.file_paths
    assert not settings.secrets


def test_unknown_key_in_file_is_an_error(tmp_path: Path) -> None:
    """Unknown key in file is an error."""
    path = write_config(tmp_path, "colour = 1")

    with pytest.raises(config.ConfigError, match="unknown key 'colour'"):
        config.resolve({}, {}, path)

    path = write_config(tmp_path, "[timeouts]\nactoin = 1")

    with pytest.raises(config.ConfigError, match=r"timeouts\.actoin"):
        config.resolve({}, {}, path)


def test_bad_values_name_the_source(tmp_path: Path) -> None:
    """Bad values name the source."""
    with pytest.raises(config.ConfigError, match="--action-timeout"):
        config.resolve({"action_timeout": "soon"}, {})

    with pytest.raises(config.ConfigError, match="QTPY_MCP_FILE_PATHS"):
        config.resolve({}, {"QTPY_MCP_FILE_PATHS": "sideways"})

    path = write_config(tmp_path, "[timeouts]\nwait = -1")

    with pytest.raises(config.ConfigError, match=r"config file \[timeouts.wait\]"):
        config.resolve({}, {}, path)

    with pytest.raises(config.ConfigError, match="unknown group"):
        config.resolve({"capabilities": "bogus"}, {})

    with pytest.raises(config.ConfigError, match="invalid regular expression"):
        config.resolve({"redact": ["("]}, {})


def test_missing_and_invalid_files_are_errors(tmp_path: Path) -> None:
    """Missing and invalid files are errors."""
    with pytest.raises(config.ConfigError, match="cannot read config file"):
        config.resolve({}, {}, tmp_path / "nope.toml")

    with pytest.raises(config.ConfigError, match="not valid TOML"):
        config.resolve({}, {}, write_config(tmp_path, "= ="))

    with pytest.raises(config.ConfigError, match="cannot read secrets file"):
        config.resolve({"secrets": str(tmp_path / "nope.env")}, {})


def test_port_selects_http_and_conflicts_with_stdio() -> None:
    """Port selects HTTP and conflicts with stdio."""
    assert "http" == config.resolve({"port": "9000"}, {}).transport
    assert config.resolve({"transport": "http"}, {}).port == config._DEFAULT_HTTP_PORT

    with pytest.raises(config.ConfigError, match="transport is 'stdio'"):
        config.resolve({"transport": "stdio", "port": "9000"}, {})


def test_config_file_limits_the_tool_list(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Config file limits the tool list."""
    path = write_config(tmp_path, 'capabilities = ["core"]\nread_only = true')
    seen: list[set[str]] = []

    async def fake_serve(settings: config.Settings) -> None:
        async with Client(mcp_server.mcp) as client:
            seen.append({t.name for t in (await client.list_tools()).tools})

    monkeypatch.setattr(main_module, "_serve", fake_serve)
    main(["--config", str(path)])
    expected = {n for n, s in capabilities._specs().items() if s.group == "core" and s.read_only}
    assert [expected] == seen


# wanna-split: ignore[WS204]
def test_help_documents_every_option(capsys: pytest.CaptureFixture[str]) -> None:
    """Help documents every option."""
    with pytest.raises(SystemExit):
        main(["--help"])

    out = capsys.readouterr().out.replace("\n", " ")
    out = " ".join(out.split())

    for option in config.OPTIONS:
        assert option.flag in out, option.flag
        assert option.env in out, option.env

    assert "--config" in out
    assert "CLI flag > environment > config file" in out


def test_bad_option_exits_with_a_message(capsys: pytest.CaptureFixture[str]) -> None:
    """Bad option exits with a message."""
    with pytest.raises(SystemExit):
        main(["--wait-timeout", "never"])

    assert "--wait-timeout" in capsys.readouterr().err


# ------------------------------------------------------- what the options do


def test_default_instance_routes_calls() -> None:
    """Default instance routes calls."""

    async def body() -> str:
        async with probes(("houdini", 111), ("blender", 222)):
            use(instance="blender")

            return (await call("qt_snapshot"))[0]

    assert "TREE-OF-blender" in run(body)


def test_default_instance_ambiguous_and_missing() -> None:
    """Default instance ambiguous and missing."""

    async def body() -> tuple[str, str]:
        async with probes(("houdini", 111), ("houdini", 222)):
            use(instance="houdini")
            ambiguous = (await call("qt_snapshot"))[0]
            use(instance="maya")
            missing = (await call("qt_snapshot"))[0]

            return ambiguous, missing

    ambiguous, missing = run(body)
    assert "ambiguous" in ambiguous
    assert "2 Qt apps are running" in missing  # unknown default: normal resolution


def test_action_timeout_applies_to_requests() -> None:
    """Action timeout applies to requests."""

    async def body() -> None:
        async with probes(("houdini", 111)) as (probe,):
            probe.delays["snapshot"] = 1.0
            use(action_timeout=0.1)
            client = ProbeClient(port=probe.info.port if probe.info else 0, token=probe.token)
            await client.connect(retries=1)

            try:
                with pytest.raises(ProbeConnectionError, match="did not answer"):
                    await client.call("snapshot")

                # an explicit timeout still wins
                with pytest.raises(ProbeConnectionError, match="did not answer"):
                    await client.call("snapshot", timeout=0.05)
            finally:
                await client.close()

    run(body)


def test_wait_timeout_is_the_default_for_qt_wait_for() -> None:
    """Wait timeout is the default for Qt wait for."""

    async def body() -> tuple[object, object]:
        async with probes(("houdini", 111)) as (probe,):
            use(wait_timeout=2.5)
            await call("qt_wait_for", {"condition": "window_count_changed"})
            await call("qt_wait_for", {"condition": "window_count_changed", "timeout_ms": 700})
            sent = [r["params"]["timeout_ms"] for r in probe.requests if r["method"] == "wait_for"]

            return sent[0], sent[1]

    assert (2500, 700) == run(body)


def test_screenshot_timeout_applies_to_screenshots_only() -> None:
    """Screenshot timeout applies to screenshots only."""

    async def body() -> tuple[tuple[str, bool], tuple[str, bool]]:
        async with probes(("houdini", 111)) as (probe,):
            probe.delays["screenshot"] = 1.0
            use(action_timeout=10, screenshot_timeout=0.1)
            shot = await call("qt_screenshot", {"full_window": True})
            snap = await call("qt_snapshot")

            return shot, snap

    shot, snap = run(body)
    assert shot[1]  # timed out
    assert not snap[1]  # other requests keep the action timeout


def test_screenshot_size_limits_every_request() -> None:
    """Screenshot size limits every request."""

    async def body() -> list[tuple[object, object]]:
        async with probes(("houdini", 111)) as (probe,):
            use(screenshot_max_width=640, screenshot_max_height=480)
            await call("qt_screenshot", {"full_window": True})
            await call("qt_screenshot", {"full_window": True, "max_width": 5000})
            await call("qt_screenshot", {"full_window": True, "max_width": 100, "max_height": 90})

            return [
                (r["params"]["max_width"], r["params"]["max_height"])
                for r in probe.requests
                if r["method"] == "screenshot"
            ]

    assert [(640, 480), (640, 480), (100, 90)] == run(body)


def test_output_dir_saves_files_and_reports_relative_paths(tmp_path: Path) -> None:
    """Output dir saves files and reports relative paths."""
    out = tmp_path / "out"

    async def body() -> str:
        async with probes(("houdini", 111)):
            use(output_dir=out)

            return (await call("qt_screenshot", {"full_window": True}))[0]

    run(body)
    saved = list(out.glob("screenshot-*.png"))
    assert 1 == len(saved)
    assert saved[0].read_bytes().startswith(b"\x89PNG")


def _screenshot_note(settings: config.Settings) -> str:
    async def body() -> str:
        async with probes(("houdini", 111)):
            config.apply(settings)

            async with Client(mcp_server.mcp) as client:
                result = await client.call_tool("qt_screenshot", {"full_window": True})

                return "".join(getattr(c, "text", "") for c in result.content)

    return run(body)


def test_file_paths_relative_and_absolute(tmp_path: Path) -> None:
    """File paths relative and absolute."""
    out = tmp_path / "out"
    relative = _screenshot_note(replace(config.Settings(), output_dir=out, file_paths="relative"))
    absolute = _screenshot_note(replace(config.Settings(), output_dir=out, file_paths="absolute"))
    assert "Saved: screenshot-" in relative
    assert str(tmp_path) not in relative
    assert f"Saved: {out / 'screenshot-'}" in absolute


def test_no_output_dir_saves_nothing(tmp_path: Path) -> None:
    """No output dir saves nothing."""
    assert "Saved:" not in _screenshot_note(config.Settings())


def test_display_path_leaves_paths_outside_the_output_dir_alone(tmp_path: Path) -> None:
    """Display path leaves paths outside the output dir alone."""
    settings = replace(config.Settings(), output_dir=tmp_path / "out")
    elsewhere = tmp_path / "elsewhere" / "trace"
    assert "traces/a.png" == settings.display_path(tmp_path / "out" / "traces" / "a.png")
    assert settings.display_path(elsewhere) == str(elsewhere)


def test_output_dir_is_exported_for_launched_apps(tmp_path: Path) -> None:
    """Output dir is exported for launched apps."""
    use(output_dir=tmp_path / "out")
    assert os.environ["QTPY_MCP_EVIDENCE_DIR"] == str(tmp_path / "out")


def test_redaction_rules_scrub_results() -> None:
    """Redaction rules scrub results."""

    async def body() -> str:
        async with probes(("houdini", 111)):
            settings = config.resolve({"redact": [r"TREE-OF-\w+"]}, {})
            config.apply(settings)

            return (await call("qt_snapshot"))[0]

    text = run(body)
    assert "TREE-OF" not in text
    assert config._REDACTED in text


def _secrets_file(tmp_path: Path) -> Path:
    path = tmp_path / "secrets.env"
    path.write_text(
        "# comment\nPASSWORD=hunter2-s3cret\nexport TOKEN='abc 123'\nEMPTY=\n", encoding="utf-8"
    )

    return path


def test_secret_placeholder_is_typed_but_never_echoed(tmp_path: Path) -> None:
    """Secret placeholder is typed but never echoed."""

    async def body() -> tuple[str, str, str, str]:
        async with probes(("houdini", 111)) as (probe,):
            config.apply(config.resolve({"secrets": str(_secrets_file(tmp_path))}, {}))
            typed, _ = await call("qt_type", {"ref": "w1", "text": "pw=${secret:PASSWORD}"})
            snap, _ = await call("qt_snapshot")  # the "field" now contains the secret
            batch, _ = await call(
                "qt_batch",
                {
                    "steps": [
                        {"method": "type_text", "params": {"ref": "w1", "text": "${secret:TOKEN}"}}
                    ]
                },
            )

            return typed, snap, batch, probe.typed

    typed, snap, batch, received = run(body)
    assert "abc 123" == received  # the app got the real value from the batch step
    assert "hunter2" not in typed + snap + batch
    assert "abc 123" not in typed + snap + batch
    assert "${secret:PASSWORD}" in snap  # shown as the placeholder it came from


def test_secret_reaches_the_app(tmp_path: Path) -> None:
    """Secret reaches the app."""

    async def body() -> str:
        async with probes(("houdini", 111)) as (probe,):
            config.apply(config.resolve({"secrets": str(_secrets_file(tmp_path))}, {}))
            await call("qt_type", {"ref": "w1", "text": "pw=${secret:PASSWORD}"})

            return probe.typed

    assert "pw=hunter2-s3cret" == run(body)


def test_unknown_secret_is_refused_without_typing(tmp_path: Path) -> None:
    """Unknown secret is refused without typing."""

    async def body() -> tuple[str, bool, str]:
        async with probes(("houdini", 111)) as (probe,):
            config.apply(config.resolve({"secrets": str(_secrets_file(tmp_path))}, {}))
            text, is_error = await call("qt_type", {"ref": "w1", "text": "${secret:NOPE}"})

            return text, is_error, probe.typed

    text, is_error, typed = run(body)
    assert is_error
    assert "unknown secret 'NOPE'" in text
    assert "PASSWORD" in text  # names are listed, values never
    assert "hunter2" not in text
    assert "" == typed


def test_placeholder_without_secrets_file_says_how_to_load_one() -> None:
    """Placeholder without secrets file says how to load one."""

    async def body() -> str:
        async with probes(("houdini", 111)):
            return (await call("qt_type", {"ref": "w1", "text": "${secret:PASSWORD}"}))[0]

    assert "--secrets" in run(body)


def test_dotenv_parser() -> None:
    """Dotenv parser."""
    assert (
        {
            "A": "1",
            "B": "two words",
            "C": "q",
            "D": "a=b",
        }
    ) == config._parse_dotenv("A=1\n# x\n\nexport B=\"two words\"\nC='q'\nD=a=b")

    with pytest.raises(config.ConfigError, match="line 2"):
        config._parse_dotenv("A=1\nnot a pair")


# ------------------------------------------------------- idle timeout


@asynccontextmanager
async def _managed(clock: Callable[[], float] = time.monotonic) -> AsyncIterator[InstanceManager]:
    """An InstanceManager whose connections are closed before the fake probe stops."""
    manager = InstanceManager(clock=clock)

    try:
        yield manager
    finally:
        await manager.aclose()


def test_idle_timeout_releases_adopted_process_and_connection() -> None:
    """Idle timeout releases adopted process and connection."""
    clock = [100.0]
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])

    async def body() -> tuple[list[str], list[str], str | None]:
        async with probes(("houdini", 111)), _managed(clock=lambda: clock[0]) as manager:
            info = await manager.resolve()
            await manager.client(info.id)
            manager.select(info)
            manager.adopt(info.id, proc)
            clock[0] += 5
            early = await manager.reap_idle(10)
            clock[0] += 10
            late = await manager.reap_idle(10)

            return early, late, manager.selected

    try:
        early, late, selected = run(body)
        assert [] == early
        assert ["houdini-111"] == late
        assert selected is None
        assert proc.wait(timeout=10) is not None  # terminated
    finally:
        proc.kill()
        proc.wait()


def test_idle_timeout_only_disconnects_apps_it_did_not_launch() -> None:
    """Idle timeout only disconnects apps it did not launch."""
    clock = [0.0]

    async def body() -> tuple[list[str], bool]:
        async with probes(("houdini", 111)), _managed(clock=lambda: clock[0]) as manager:
            await manager.client()
            clock[0] = 100
            reaped = await manager.reap_idle(10)
            alive = await manager.client()  # reconnects on demand

            return reaped, alive.connected

    assert (["houdini-111"], True) == run(body)


def test_use_resets_the_idle_clock() -> None:
    """Use resets the idle clock."""
    clock = [0.0]

    async def body() -> list[str]:
        async with probes(("houdini", 111)), _managed(clock=lambda: clock[0]) as manager:
            await manager.client()
            clock[0] = 8
            await manager.client()  # used again
            clock[0] = 15

            return await manager.reap_idle(10)

    assert [] == run(body)


def test_idle_reaper_task_runs_in_the_background() -> None:
    """Idle reaper task runs in the background."""

    async def body() -> list[str]:
        async with probes(("houdini", 111)), _managed() as manager:
            await manager.client()

            async with anyio.create_task_group() as tasks:
                tasks.start_soon(lambda: manager.run_idle_reaper(0.05, interval=0.02))
                await anyio.sleep(0.4)
                tasks.cancel_scope.cancel()

            return await manager.reap_idle(0.0)  # nothing left to release

    assert [] == run(body)


# ------------------------------------------------------- HTTP transport


def free_port() -> int:
    """Return a free local TCP port."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))

        return int(sock.getsockname()[1])


async def with_http_server(
    settings: config.Settings, body: Callable[[str], Awaitable[None]]
) -> None:
    """Run a body against an HTTP server with these settings."""
    config.apply(settings)

    async with anyio.create_task_group() as tasks:
        tasks.start_soon(main_module._serve, settings)

        with anyio.fail_after(15):
            while True:
                try:
                    stream = await anyio.connect_tcp(settings.host, settings.port)
                except OSError:
                    await anyio.sleep(0.05)
                else:
                    await stream.aclose()

                    break

        try:
            await body(f"http://{settings.host}:{settings.port}/mcp")
        finally:
            tasks.cancel_scope.cancel()


@pytest.mark.requires_socket
def test_http_client_lists_tools_and_calls_one() -> None:
    """HTTP client lists tools and calls one."""
    settings = replace(config.Settings(), transport="http", port=free_port())

    async def body(url: str) -> None:
        async with probes(("houdini", 111)), Client(url) as client:
            names = {t.name for t in (await client.list_tools()).tools}
            assert names == {
                name
                for name, spec in capabilities._specs().items()
                if spec.group in capabilities._DEFAULT_GROUPS
            }
            result = await client.call_tool("qt_snapshot", {})
            assert "TREE-OF-houdini" in "".join(getattr(c, "text", "") for c in result.content)

    run(lambda: with_http_server(settings, body))


@pytest.mark.requires_socket
def test_http_server_respects_capabilities() -> None:
    """HTTP server respects capabilities."""
    settings = replace(
        config.Settings(),
        transport="http",
        port=free_port(),
        capabilities=capabilities.CapabilitiesConfig(
            groups=capabilities.parse_capabilities("core"), read_only=True
        ),
    )

    async def body(url: str) -> None:
        async with Client(url) as client:
            names = {t.name for t in (await client.list_tools()).tools}
            assert "qt_click" not in names
            assert "qt_snapshot" in names

    run(lambda: with_http_server(settings, body))


@pytest.mark.requires_socket
def test_allowed_hosts_rejects_other_host_headers() -> None:
    """Allowed hosts rejects other host headers."""
    settings = replace(
        config.Settings(), transport="http", port=free_port(), allowed_hosts=("good.test",)
    )
    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    ping = '{"jsonrpc": "2.0", "id": 1, "method": "ping"}'

    async def body(url: str) -> None:
        async with httpx2.AsyncClient() as http:
            bad = await http.post(url, content=ping, headers={**headers, "Host": "evil.test"})
            good = await http.post(url, content=ping, headers={**headers, "Host": "good.test"})
            local = await http.post(url, content=ping, headers=headers)
            assert 421 == bad.status_code
            assert good.status_code != 421
            assert local.status_code != 421  # loopback stays allowed

    run(lambda: with_http_server(settings, body))


def test_transport_security_is_default_without_allowed_hosts() -> None:
    """Transport security is default without allowed hosts."""
    assert main_module._transport_security(config.Settings()) is None
    limited = main_module._transport_security(replace(config.Settings(), allowed_hosts=("a.test",)))
    assert limited is not None
    assert "a.test:*" in limited.allowed_hosts


def test_stdio_is_the_default_transport(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stdio is the default transport."""
    ran: list[str] = []

    async def fake_stdio() -> None:
        ran.append("stdio")

    async def fake_http(**_: object) -> None:
        ran.append("http")

    monkeypatch.setattr(mcp_server.mcp, "run_stdio_async", fake_stdio)
    monkeypatch.setattr(mcp_server.mcp, "run_streamable_http_async", fake_http)
    main([])
    main(["--port", "9"])
    assert ["stdio", "http"] == ran


def test_warning_when_binding_beyond_loopback(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Warning when binding beyond loopback."""

    async def fake_serve(settings: config.Settings) -> None:
        return None

    monkeypatch.setattr(main_module, "_serve", fake_serve)

    with caplog.at_level(logging.WARNING, logger="qtpy_mcp.server"):
        main(["--port", "9000"])
        assert "NO authentication" not in caplog.text
        main(["--host", "0.0.0.0", "--port", "9000"])

    assert "NO authentication" in caplog.text
    assert "0.0.0.0:9000" in caplog.text


# wanna-split: ignore[WS204]
def test_warning_text_only_for_http_beyond_loopback() -> None:
    """Warning text only for HTTP beyond loopback."""
    http = replace(config.Settings(), transport="http")
    assert config.http_warning(http) is None
    assert config.http_warning(replace(http, host="::1")) is None
    assert config.http_warning(replace(http, host="192.168.1.5")) is not None
    assert config.http_warning(replace(config.Settings(), host="0.0.0.0")) is None


# ------------------------------------------------------- real app over HTTP


@pytest.mark.requires_socket
@pytest.mark.qt
def test_http_client_drives_a_real_app_and_idle_timeout_stops_it(tmp_path: Path) -> None:
    """HTTP client drives a real app and idle timeout stops it."""
    result = launch_and_wait([sys.executable, str(CLIENT_APP)], name="http-app", timeout=60)
    mcp_server.instance_manager.adopt(result.instance.id, result.process)
    settings = replace(
        config.Settings(), transport="http", port=free_port(), output_dir=tmp_path / "shots"
    )

    async def body(url: str) -> None:
        async with Client(url) as client:
            found = await client.call_tool("qt_find_widget", {"object_name": "IncrementButton"})
            text = "".join(getattr(c, "text", "") for c in found.content)
            ref = text.split("[ref=")[1].split("]")[0]
            await client.call_tool("qt_click", {"ref": ref})
            label = await client.call_tool("qt_find_widget", {"object_name": "CounterLabel"})
            label_ref = "".join(getattr(c, "text", "") for c in label.content)
            label_ref = label_ref.split("[ref=")[1].split("]")[0]
            got = await client.call_tool("qt_get_text", {"ref": label_ref})
            assert "Count: 1" in "".join(getattr(c, "text", "") for c in got.content)
            shot = await client.call_tool("qt_screenshot", {"full_window": True})
            assert "Saved: screenshot-" in "".join(getattr(c, "text", "") for c in shot.content)

        assert [result.instance.id] == await mcp_server.instance_manager.reap_idle(0.0)

    try:
        run(lambda: with_http_server(settings, body))
        assert list((tmp_path / "shots").glob("screenshot-*.png"))
        assert result.process.wait(timeout=15) is not None
    finally:
        terminate(result.process)
