"""Capability groups: ``--caps``, ``QTPY_MCP_CAPS``, ``--read-only``, and the tool list."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from mcp import Client
from mcp.shared.exceptions import MCPError

from qtpy_mcp.server import caps, mcp_server
from qtpy_mcp.server.__main__ import main
from tests.fakes import call, run


@pytest.fixture(autouse=True)
def _default_caps() -> Iterator[None]:
    """Every test starts and ends with the default configuration."""
    caps.apply(caps.CapsConfig())
    yield
    caps.apply(caps.CapsConfig())


async def _names() -> set[str]:
    async with Client(mcp_server.mcp) as client:
        return {tool.name for tool in (await client.list_tools()).tools}


def names() -> set[str]:
    return run(_names)


def tools_in(*groups: str) -> set[str]:
    return {n for n, spec in caps.specs().items() if spec.group in groups}


def test_every_group_is_known_and_every_tool_is_tagged() -> None:
    registered = set(caps.specs())
    assert registered, "no tools registered"
    assert {spec.group for spec in caps.specs().values()} <= set(caps.GROUPS)
    assert registered == names()  # default exposes everything (no eval tools yet)


def test_default_is_all_but_eval() -> None:
    assert set(caps.GROUPS) - {"eval"} == caps.DEFAULT_GROUPS
    assert caps.parse_caps(None) == caps.DEFAULT_GROUPS
    assert caps.parse_caps("") == caps.DEFAULT_GROUPS


def test_explicit_list_replaces_default_and_keeps_core() -> None:
    assert caps.parse_caps("input,vtk") == {"core", "input", "vtk"}
    assert caps.parse_caps("all") == set(caps.GROUPS)


def test_plus_minus_edit_the_default() -> None:
    assert caps.parse_caps("-input,-app") == caps.DEFAULT_GROUPS - {"input", "app"}
    assert caps.parse_caps("+eval") == set(caps.GROUPS)
    assert "core" in caps.parse_caps("-core")


def test_bad_caps_rejected() -> None:
    with pytest.raises(caps.CapsError, match="unknown group 'nope'"):
        caps.parse_caps("input,nope")
    with pytest.raises(caps.CapsError, match="cannot mix"):
        caps.parse_caps("input,-app")


def test_disabled_group_absent_from_tool_list() -> None:
    caps.apply(caps.CapsConfig(groups=caps.parse_caps("-app,-vtk")))
    listed = names()
    assert not listed & tools_in("app", "vtk")
    assert "qt_settings" not in listed
    assert "qt_click" in listed
    assert listed == set(caps.specs()) - tools_in("app", "vtk")


def test_disabled_tool_is_rejected_when_called() -> None:
    caps.apply(caps.CapsConfig(groups=caps.parse_caps("-app")))

    async def attempt() -> str:
        try:
            text, is_error = await call("qt_clipboard", {})
        except MCPError as exc:
            return str(exc)
        assert is_error
        return text

    assert "Unknown tool" in run(attempt)


def test_enabled_tool_still_dispatched() -> None:
    """An enabled tool is found (whatever the app state makes it answer)."""
    caps.apply(caps.CapsConfig(groups=caps.parse_caps("-app")))

    async def attempt() -> str:
        try:
            text, _ = await call("qt_click", {"ref": "w1"})
        except MCPError as exc:
            return str(exc)
        return text

    assert "Unknown tool" not in run(attempt)


def test_core_cannot_be_disabled() -> None:
    caps.apply(caps.CapsConfig(groups=frozenset({"input"})))
    assert tools_in("core") <= names()


def test_regrouping_adds_tools_back() -> None:
    caps.apply(caps.CapsConfig(groups=caps.parse_caps("core")))
    assert names() == tools_in("core")
    caps.apply(caps.CapsConfig())
    assert names() == set(caps.specs())


def test_read_only_keeps_only_read_only_tools() -> None:
    caps.apply(caps.CapsConfig(read_only=True))
    listed = names()
    expected = {n for n, s in caps.specs().items() if s.read_only}
    assert listed == expected
    assert {"qt_snapshot", "qt_find_widget", "qt_screenshot", "qt_expect"} <= listed
    assert not listed & {"qt_click", "qt_type", "qt_set_property", "qt_invoke_slot", "qt_stub"}
    assert not listed & {"qt_host", "qt_settings", "qt_clipboard", "qt_window", "qt_attach"}


def test_write_tools_rejected_in_read_only_mode() -> None:
    caps.apply(caps.CapsConfig(read_only=True))

    async def attempt() -> str:
        try:
            text, _ = await call("qt_click", {"ref": "w1"})
        except MCPError as exc:
            return str(exc)
        return text

    assert "Unknown tool" in run(attempt)


def test_read_only_combines_with_groups() -> None:
    caps.apply(caps.CapsConfig(groups=caps.parse_caps("core,evidence"), read_only=True))
    listed = names()
    assert listed <= tools_in("core", "evidence")
    assert "qt_record_gif" in listed
    assert "qt_trace" not in listed  # evidence, but writes files


def test_env_vars() -> None:
    cfg = caps.config_from_env({"QTPY_MCP_CAPS": "core,input", "QTPY_MCP_READ_ONLY": "1"})
    assert cfg.groups == {"core", "input"}
    assert cfg.read_only
    assert not caps.config_from_env({}).read_only
    assert not caps.config_from_env({"QTPY_MCP_READ_ONLY": "0"}).read_only


def test_cli_flags_beat_env() -> None:
    env = {"QTPY_MCP_CAPS": "core,input", "QTPY_MCP_READ_ONLY": "0"}
    assert caps.config_from_args("vtk", False, env).groups == {"core", "vtk"}
    assert caps.config_from_args(None, False, env).groups == {"core", "input"}
    assert caps.config_from_args(None, True, env).read_only


def test_cli_rejects_unknown_group(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--caps", "bogus"])
    assert exc.value.code == 2
    assert "unknown group 'bogus'" in capsys.readouterr().err


def test_cli_help_lists_groups(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["--help"])
    out = capsys.readouterr().out
    assert "--caps" in out
    assert "--read-only" in out
    assert all(group in out for group in caps.GROUPS)


def test_cli_applies_flags_before_serving(monkeypatch: pytest.MonkeyPatch) -> None:
    served: list[set[str]] = []
    monkeypatch.setattr(mcp_server.mcp, "run", lambda *a, **k: served.append(names()))
    main(["--caps", "core,input", "--read-only"])
    assert served
    assert served[0] == {n for n in tools_in("core", "input") if caps.specs()[n].read_only}


def test_duplicate_registration_rejected() -> None:
    with pytest.raises(caps.CapsError, match="registered twice"):

        @caps.qt_tool(group="core")
        async def qt_snapshot() -> str:  # same name as an existing tool
            return ""


def test_unknown_group_in_decorator_rejected() -> None:
    with pytest.raises(caps.CapsError, match="unknown group"):
        caps.qt_tool(group="nope")


def test_late_registration_follows_current_config() -> None:
    caps.apply(caps.CapsConfig(groups=caps.parse_caps("core")))

    @caps.qt_tool(group="eval")
    async def qt_dummy_eval() -> str:
        return "x"

    try:
        assert "qt_dummy_eval" not in names()
        caps.apply(caps.CapsConfig(groups=caps.parse_caps("core,eval")))
        assert "qt_dummy_eval" in names()
    finally:
        caps.unregister("qt_dummy_eval")
    assert "qt_dummy_eval" not in names()


# --- qt_batch must not bypass the groups ---


def test_batch_refuses_steps_from_disabled_groups() -> None:
    caps.apply(caps.CapsConfig(groups=caps.parse_caps("-input")))
    assert caps.batch_step_error("click") is not None
    assert caps.batch_step_error("get_text") is None
    # Methods outside the table are refused as soon as anything is restricted.
    assert caps.batch_step_error("host_run") is not None


def test_batch_read_only_allows_only_reads() -> None:
    caps.apply(caps.CapsConfig(read_only=True))
    assert "read-only" in (caps.batch_step_error("click") or "")
    assert caps.batch_step_error("snapshot") is None


def test_batch_default_allows_everything_but_eval() -> None:
    assert caps.batch_step_error("click") is None
    assert caps.batch_step_error("host_run") is None
    assert caps.batch_step_error("eval") is not None


def test_qt_batch_tool_raises_before_contacting_the_app() -> None:
    caps.apply(caps.CapsConfig(groups=caps.parse_caps("-input")))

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
    schema = {
        "title": "XArguments",
        "properties": {"title": {"title": "Title", "type": "string"}, "a": {"title": "A"}},
    }
    out = mcp_server._strip_titles(schema)
    assert out == {"properties": {"title": {"type": "string"}, "a": {}}}


def test_listed_schemas_have_no_titles() -> None:
    async def fetch() -> str:
        async with Client(mcp_server.mcp) as client:
            return (await client.list_tools()).model_dump_json(by_alias=True)

    assert '"title":"Max Depth"' not in run(fetch).replace(" ", "")


def test_readme_lists_every_tool_with_its_group() -> None:
    readme = (Path(__file__).parent.parent / "README.md").read_text(encoding="utf-8")
    rows = re.findall(r"^\| `(\w+)` \| (.*?) \|$", readme, flags=re.MULTILINE)
    documented = {group: set(re.findall(r"`(qt_\w+)`", tools)) for group, tools in rows}
    for group in caps.GROUPS:
        assert documented.get(group) == tools_in(group), group
