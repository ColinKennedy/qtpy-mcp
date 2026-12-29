"""Capability groups: ``--capabilities``, ``QTPY_MCP_CAPABILITIES``, ``--read-only``."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from mcp import Client
from mcp.shared.exceptions import MCPError

from qtpy_mcp.server import __main__ as main_module
from qtpy_mcp.server import capabilities, mcp_server
from qtpy_mcp.server.__main__ import main
from tests.fakes import call, run


@pytest.fixture(autouse=True)
def _default_capabilities() -> Iterator[None]:
    """Every test starts and ends with the default configuration."""
    capabilities.apply(capabilities.CapabilitiesConfig())

    yield
    capabilities.apply(capabilities.CapabilitiesConfig(groups=capabilities._ALL_BUT_EVAL))


async def _names() -> set[str]:
    async with Client(mcp_server.mcp) as client:
        return {tool.name for tool in (await client.list_tools()).tools}


def names() -> set[str]:
    """Return the names of the listed tools."""
    return run(_names)


def tools_in(*groups: str) -> set[str]:
    """Return the names of the tools in the given groups."""
    return {n for n, spec in capabilities._specs().items() if spec.group in groups}


# wanna-split: ignore[WS204]
def test_every_group_is_known_and_every_tool_is_tagged() -> None:
    """Every group is known and every tool is tagged."""
    registered = set(capabilities._specs())
    assert registered, "no tools registered"
    assert {spec.group for spec in capabilities._specs().values()} <= set(capabilities.GROUPS)
    assert tools_in(*capabilities._DEFAULT_GROUPS) == names()  # the default list


# wanna-split: ignore[WS204]
def test_default_is_the_core_working_set() -> None:
    """Default is the core working set."""
    assert {
        "core", "input", "widgets", "assert", "lifecycle", "attach"
    } == capabilities._DEFAULT_GROUPS  # fmt: skip
    assert set(capabilities.GROUPS) - {"eval"} == capabilities._ALL_BUT_EVAL
    assert capabilities.parse_capabilities(None) == capabilities._DEFAULT_GROUPS
    assert capabilities.parse_capabilities("") == capabilities._DEFAULT_GROUPS


def test_default_leaves_window_evidence_app_vtk_and_eval_to_opt_in() -> None:
    """Default leaves window evidence app VTK and eval to opt in."""
    listed = names()
    assert not listed & tools_in("window", "evidence", "app", "vtk", "eval")
    assert {"qt_click", "qt_snapshot", "qt_launch", "qt_attach", "qt_expect"} <= listed


def test_opt_in_groups_add_their_tools() -> None:
    """Opt in groups add their tools."""
    capabilities.apply(
        capabilities.CapabilitiesConfig(groups=capabilities.parse_capabilities("+window,+vtk"))
    )
    assert tools_in("window", "vtk") <= names()
    assert not names() & tools_in("app", "evidence")


def test_every_group_but_eval_restores_the_old_default() -> None:
    """Every group but eval restores the old default."""
    groups = capabilities.parse_capabilities("+window,+evidence,+app,+vtk")
    assert groups == capabilities._ALL_BUT_EVAL


def test_explicit_list_replaces_default_and_keeps_core() -> None:
    """Explicit list replaces default and keeps core."""
    assert {"core", "input", "vtk"} == capabilities.parse_capabilities("input,vtk")
    assert capabilities.parse_capabilities("all") == set(capabilities.GROUPS)


def test_plus_minus_edit_the_default() -> None:
    """Plus minus edit the default."""
    assert capabilities.parse_capabilities("-input,-assert") == capabilities._DEFAULT_GROUPS - {
        "input",
        "assert",
    }
    assert capabilities.parse_capabilities("+window") == capabilities._DEFAULT_GROUPS | {"window"}
    assert "core" in capabilities.parse_capabilities("-core")


def test_bad_capabilities_rejected() -> None:
    """Bad capabilities rejected."""
    with pytest.raises(capabilities.CapabilitiesError, match="unknown group 'nope'"):
        capabilities.parse_capabilities("input,nope")

    with pytest.raises(capabilities.CapabilitiesError, match="cannot mix"):
        capabilities.parse_capabilities("input,-app")


# wanna-split: ignore[WS204]
def test_disabled_group_absent_from_tool_list() -> None:
    """Disabled group absent from tool list."""
    capabilities.apply(
        capabilities.CapabilitiesConfig(groups=capabilities._ALL_BUT_EVAL - {"app", "vtk"})
    )
    listed = names()
    assert not listed & tools_in("app", "vtk")
    assert "qt_settings" not in listed
    assert "qt_click" in listed
    assert listed == set(capabilities._specs()) - tools_in("app", "vtk", "eval")


def test_disabled_tool_is_rejected_when_called() -> None:
    """Disabled tool is rejected when called."""

    async def attempt() -> str:
        try:
            text, is_error = await call("qt_clipboard", {})
        except MCPError as exc:
            return str(exc)

        assert is_error

        return text

    assert "Unknown tool" in run(attempt)


@pytest.mark.slow
def test_enabled_tool_still_dispatched() -> None:
    """An enabled tool is found (whatever the app state makes it answer)."""

    async def attempt() -> str:
        try:
            text, _ = await call("qt_click", {"ref": "w1"})
        except MCPError as exc:
            return str(exc)

        return text

    assert "Unknown tool" not in run(attempt)


def test_core_cannot_be_disabled() -> None:
    """Core cannot be disabled."""
    capabilities.apply(capabilities.CapabilitiesConfig(groups=frozenset({"input"})))
    assert tools_in("core") <= names()


def test_regrouping_adds_tools_back() -> None:
    """Regrouping adds tools back."""
    capabilities.apply(
        capabilities.CapabilitiesConfig(groups=capabilities.parse_capabilities("core"))
    )
    assert names() == tools_in("core")
    capabilities.apply(capabilities.CapabilitiesConfig())
    assert names() == tools_in(*capabilities._DEFAULT_GROUPS)


# wanna-split: ignore[WS204]
def test_read_only_keeps_only_read_only_tools() -> None:
    """Read only keeps only read only tools."""
    capabilities.apply(
        capabilities.CapabilitiesConfig(groups=capabilities._ALL_BUT_EVAL, read_only=True)
    )
    listed = names()
    expected = {n for n, s in capabilities._specs().items() if s.read_only}
    assert listed == expected
    assert {"qt_snapshot", "qt_find_widget", "qt_screenshot", "qt_expect"} <= listed
    assert not listed & {"qt_click", "qt_type", "qt_set_property", "qt_invoke_slot", "qt_stub"}
    assert not listed & {"qt_host", "qt_settings", "qt_clipboard", "qt_window", "qt_attach"}


def test_write_tools_rejected_in_read_only_mode() -> None:
    """Write tools rejected in read only mode."""
    capabilities.apply(capabilities.CapabilitiesConfig(read_only=True))

    async def attempt() -> str:
        try:
            text, _ = await call("qt_click", {"ref": "w1"})
        except MCPError as exc:
            return str(exc)

        return text

    assert "Unknown tool" in run(attempt)


# wanna-split: ignore[WS204]
def test_read_only_combines_with_groups() -> None:
    """Read only combines with groups."""
    capabilities.apply(
        capabilities.CapabilitiesConfig(
            groups=capabilities.parse_capabilities("core,evidence"), read_only=True
        )
    )
    listed = names()
    assert listed <= tools_in("core", "evidence")
    assert "qt_record" in listed
    assert "qt_trace" not in listed  # evidence, but writes files


# wanna-split: ignore[WS204]
def test_env_vars() -> None:
    """Env vars."""
    cfg = capabilities._config_from_env(
        {"QTPY_MCP_CAPABILITIES": "core,input", "QTPY_MCP_READ_ONLY": "1"}
    )
    assert {"core", "input"} == cfg.groups
    assert cfg.read_only
    assert not capabilities._config_from_env({}).read_only
    assert not capabilities._config_from_env({"QTPY_MCP_READ_ONLY": "0"}).read_only


# wanna-split: ignore[WS204]
def test_cli_flags_beat_env() -> None:
    """CLI flags beat env."""
    env = {"QTPY_MCP_CAPABILITIES": "core,input", "QTPY_MCP_READ_ONLY": "0"}
    assert {"core", "vtk"} == capabilities._config_from_args("vtk", False, env).groups
    assert {"core", "input"} == capabilities._config_from_args(None, False, env).groups
    assert capabilities._config_from_args(None, True, env).read_only


def test_cli_rejects_unknown_group(capsys: pytest.CaptureFixture[str]) -> None:
    """CLI rejects unknown group."""
    with pytest.raises(SystemExit) as exc:
        main(["--capabilities", "bogus"])

    assert 2 == exc.value.code
    assert "unknown group 'bogus'" in capsys.readouterr().err


def test_cli_help_lists_groups(capsys: pytest.CaptureFixture[str]) -> None:
    """CLI help lists groups."""
    with pytest.raises(SystemExit):
        main(["--help"])

    out = capsys.readouterr().out
    assert "--capabilities" in out
    assert "--read-only" in out
    assert all(group in out for group in capabilities.GROUPS)


def test_cli_applies_flags_before_serving(monkeypatch: pytest.MonkeyPatch) -> None:
    """CLI applies flags before serving."""
    served: list[set[str]] = []

    async def fake_serve(settings: object) -> None:
        served.append(await _names())

    monkeypatch.setattr(main_module, "_serve", fake_serve)
    main(["--capabilities", "core,input", "--read-only"])
    assert served
    assert served[0] == {n for n in tools_in("core", "input") if capabilities._specs()[n].read_only}


def test_duplicate_registration_rejected() -> None:
    """Duplicate registration rejected."""
    with pytest.raises(capabilities.CapabilitiesError, match="registered twice"):

        @capabilities.qt_tool(group="core")
        async def qt_snapshot() -> str:  # same name as an existing tool
            return "duplicate"


def test_unknown_group_in_decorator_rejected() -> None:
    """Unknown group in decorator rejected."""
    with pytest.raises(capabilities.CapabilitiesError, match="unknown group"):
        capabilities.qt_tool(group="nope")


def test_late_registration_follows_current_config() -> None:
    """Late registration follows current config."""
    capabilities.apply(
        capabilities.CapabilitiesConfig(groups=capabilities.parse_capabilities("core"))
    )

    @capabilities.qt_tool(group="eval")
    async def qt_dummy_eval() -> str:
        return "x"

    try:
        assert "qt_dummy_eval" not in names()
        capabilities.apply(
            capabilities.CapabilitiesConfig(groups=capabilities.parse_capabilities("core,eval"))
        )
        assert "qt_dummy_eval" in names()
    finally:
        capabilities._unregister("qt_dummy_eval")

    assert "qt_dummy_eval" not in names()


# --- qt_batch must not bypass the groups ---


# wanna-split: ignore[WS204]
def test_batch_refuses_steps_from_disabled_groups() -> None:
    """Batch refuses steps from disabled groups."""
    capabilities.apply(
        capabilities.CapabilitiesConfig(groups=capabilities.parse_capabilities("-input"))
    )
    assert capabilities.batch_step_error("click") is not None
    assert capabilities.batch_step_error("get_text") is None
    # Methods outside the table are refused as soon as anything is restricted.
    assert capabilities.batch_step_error("host_run") is not None


def test_batch_read_only_allows_only_reads() -> None:
    """Batch read only allows only reads."""
    capabilities.apply(capabilities.CapabilitiesConfig(read_only=True))
    assert "read-only" in (capabilities.batch_step_error("click") or "")
    assert capabilities.batch_step_error("snapshot") is None


def test_batch_default_allows_the_default_groups_only() -> None:
    """Batch default allows the default groups only."""
    assert capabilities.batch_step_error("click") is None
    assert capabilities.batch_step_error("host_run") is not None  # `app` is off by default
    assert capabilities.batch_step_error("eval") is not None


def test_batch_with_every_group_but_eval_allows_any_method() -> None:
    """Batch with every group but eval allows any method."""
    capabilities.apply(capabilities.CapabilitiesConfig(groups=capabilities._ALL_BUT_EVAL))
    assert capabilities.batch_step_error("host_run") is None
    assert capabilities.batch_step_error("eval") is not None


def test_qt_batch_tool_raises_before_contacting_the_app() -> None:
    """Qt batch tool raises before contacting the app."""
    capabilities.apply(
        capabilities.CapabilitiesConfig(groups=capabilities.parse_capabilities("-input"))
    )

    async def attempt() -> str:
        text, is_error = await call(
            "qt_batch", {"steps": [{"method": "click", "params": {"ref": "w1"}}]}
        )
        assert is_error

        return text

    assert "step 0" in run(attempt)
    assert "input" in run(attempt)


# --- tool list size and docs ---


def test_titles_stripped_from_schemas_but_not_property_named_title() -> None:
    """Titles stripped from schemas but not property named title."""
    schema = {
        "title": "XArguments",
        "properties": {"title": {"title": "Title", "type": "string"}, "a": {"title": "A"}},
    }
    out = mcp_server._strip_titles(schema)
    assert {"properties": {"title": {"type": "string"}, "a": {}}} == out


def test_listed_schemas_have_no_titles() -> None:
    """Listed schemas have no titles."""

    async def fetch() -> str:
        async with Client(mcp_server.mcp) as client:
            return str((await client.list_tools()).model_dump_json(by_alias=True))

    assert '"title":"Max Depth"' not in run(fetch).replace(" ", "")


# wanna-split: ignore[WS201]
def test_readme_lists_every_tool_with_its_group() -> None:
    """Readme lists every tool with its group."""
    readme = (Path(__file__).parent.parent / "README.md").read_text(encoding="utf-8")
    rows = re.findall(r"^\| `(\w+)` \| (.*?) \|$", readme, flags=re.MULTILINE)
    documented = {group: set(re.findall(r"`(qt_\w+)`", tools)) for group, tools in rows}

    for group in capabilities.GROUPS:
        assert documented.get(group) == tools_in(group), group
