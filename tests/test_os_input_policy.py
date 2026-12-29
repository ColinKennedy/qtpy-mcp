"""``os_input``: hide ``input_mode="os"`` from the model and refuse it when it is forbidden."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from mcp import Client
from mcp.types import Tool

from qtpy_mcp import registry
from qtpy_mcp.json_types import JsonObject
from qtpy_mcp.server import capabilities, config, mcp_server, os_input
from qtpy_mcp.server.instances import InstanceManager
from tests import fakes
from tests.fakes import call, run
from tests.test_input_tools import InputProbe

INPUT_TOOLS = ("qt_mouse", "qt_scroll", "qt_drag", "qt_keys")


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv(registry._ENV_DIR, str(tmp_path / "reg"))
    monkeypatch.delenv("QTPY_MCP_PORT", raising=False)
    monkeypatch.setattr(mcp_server, "instance_manager", InstanceManager())
    monkeypatch.setattr(registry, "pid_alive", lambda pid: True)
    monkeypatch.setattr(fakes, "FakeProbe", InputProbe)
    capabilities.apply(capabilities.CapabilitiesConfig(groups=frozenset(capabilities.GROUPS)))

    yield
    config.apply(config.Settings())
    capabilities.apply(capabilities.CapabilitiesConfig())


def _use(policy: str) -> None:
    config.apply(config.resolve({"os_input": policy}, {}))


def _tools() -> dict[str, Tool]:
    async def fetch() -> dict[str, Tool]:
        async with Client(mcp_server.mcp) as client:
            return {tool.name: tool for tool in (await client.list_tools()).tools}

    return run(fetch)


def _properties(tool: Tool) -> JsonObject:
    properties = tool.input_schema.get("properties")
    assert isinstance(properties, dict)

    return properties


# ------------------------------------------------------------------------------ policy


def test_on_allows_every_tool() -> None:
    """The ``on`` policy allows OS input for every input tool."""
    assert all(os_input._allows(name, "on") for name in INPUT_TOOLS)


def test_off_allows_no_tool() -> None:
    """The ``off`` policy allows OS input for no tool."""
    assert not any(os_input._allows(name, "off") for name in INPUT_TOOLS)


def test_minimal_keeps_only_the_tools_that_need_os() -> None:
    """``minimal`` allows OS input for drag and keys only."""
    allowed = {name for name in INPUT_TOOLS if os_input._allows(name, "minimal")}
    assert allowed == {"qt_drag", "qt_keys"}


def test_marked_text_is_kept_or_dropped() -> None:
    """``<os>`` markers keep or drop the enclosed text."""
    text = "Click<os>, or use input_mode='os'</os>."
    assert os_input._render_text(text, visible=True) == "Click, or use input_mode='os'."
    assert os_input._render_text(text, visible=False) == "Click."


def test_refusal_names_the_other_mode() -> None:
    """Each refusal says what to use instead."""
    assert "input_mode='qt'" in os_input._refusal("qt_mouse", "off")
    assert "qt_drag" in os_input._refusal("qt_mouse", "minimal")


# ------------------------------------------------------------------------ what is shown


@pytest.mark.parametrize("policy", ["off", "minimal"])
def test_hidden_tools_do_not_mention_os(policy: str) -> None:
    """A tool without OS input has no parameter or text about it."""
    _use(policy)

    for name, tool in _tools().items():
        if os_input._allows(name, "minimal" if policy == "minimal" else "off"):
            continue

        assert "input_mode" not in _properties(tool), name
        dumped = json.dumps(tool.model_dump(by_alias=True, mode="json"))
        assert "'os'" not in dumped and '"os"' not in dumped, name
        assert "<os>" not in dumped, name


def test_off_hides_the_parameter_everywhere() -> None:
    """``off`` removes ``input_mode`` and OS wording from all tools."""
    _use("off")
    tools = _tools()
    assert not [n for n, t in tools.items() if "input_mode" in _properties(t)]
    assert "<os>" not in json.dumps([t.model_dump(mode="json") for t in tools.values()])


def test_minimal_shows_it_on_drag_and_keys_only() -> None:
    """Only drag and keys expose ``input_mode`` under ``minimal``."""
    _use("minimal")
    shown = {n for n, t in _tools().items() if "input_mode" in _properties(t)}
    assert shown == {"qt_drag", "qt_keys"}


def test_on_shows_it_on_every_input_tool() -> None:
    """Under ``on`` every input tool exposes ``input_mode``."""
    _use("on")
    tools = _tools()
    assert all("input_mode" in _properties(tools[name]) for name in INPUT_TOOLS)
    assert "'os'" in (tools["qt_keys"].description or "")
    assert "<os>" not in (tools["qt_keys"].description or "")


def test_instructions_follow_the_policy() -> None:
    """Server instructions mention OS input only when it is allowed."""
    _use("on")
    assert 'input_mode="os"' in (mcp_server.mcp.instructions or "")
    _use("off")
    assert 'input_mode="os"' not in (mcp_server.mcp.instructions or "")
    assert "<os>" not in (mcp_server.mcp.instructions or "")


# -------------------------------------------------------------------------- when called


def _call_os(tool: str, extra: JsonObject) -> tuple[str, bool, list[str]]:
    async def main() -> tuple[str, bool, list[str]]:
        async with fakes.probes(("app", 4242)) as running:
            text, is_error = await call(tool, {"input_mode": "os", **extra})
            sent = [str(r["method"]) for r in running[0].requests if r["method"] != "instance_info"]

            return text, is_error, sent

    return run(main)


def _assert_nothing_sent(sent: list[str], text: str) -> None:
    """Assert the refusal message and that no input reached the app."""
    assert "input_mode='qt'" in text
    assert "mouse" not in sent and "drag" not in sent and "keys" not in sent
    assert "scroll" not in sent


@pytest.mark.parametrize(
    ("tool", "extra"),
    [
        ("qt_mouse", {"ref": "w3"}),
        ("qt_scroll", {"ref": "w3", "dy": 1}),
        ("qt_drag", {"source": "w3", "target": "w4"}),
        ("qt_keys", {"keys": "Return"}),
    ],
)
def test_off_refuses_os_before_reaching_the_app(tool: str, extra: JsonObject) -> None:
    """A refused OS call never sends input to the app."""
    _use("off")
    text, is_error, sent = _call_os(tool, extra)
    assert is_error
    _assert_nothing_sent(sent, text)


def test_minimal_refuses_mouse_but_not_keys() -> None:
    """``minimal`` refuses an OS mouse call and forwards an OS key call."""
    _use("minimal")
    text, is_error, _ = _call_os("qt_mouse", {"ref": "w3"})
    assert is_error
    assert "qt_drag" in text
    text, is_error, sent = _call_os("qt_keys", {"keys": "Return"})
    assert not is_error, text
    assert "keys" in sent


def test_qt_mode_still_works_when_off() -> None:
    """Turning OS input off leaves Qt input working."""
    _use("off")

    async def main() -> tuple[str, bool]:
        async with fakes.probes(("app", 4242)):
            return await call("qt_mouse", {"ref": "w3"})

    _, is_error = run(main)
    assert not is_error


def test_batch_refuses_an_os_step() -> None:
    """A batch step asking for OS input is refused when it is off."""
    _use("off")

    async def main() -> tuple[str, bool]:
        async with fakes.probes(("app", 4242)):
            return await call(
                "qt_batch",
                {"steps": [{"method": "click", "params": {"ref": "w3", "input_mode": "os"}}]},
            )

    text, is_error = run(main)
    assert is_error
    assert "input_mode='qt'" in text


# --------------------------------------------------------------------------- configuration


def test_default_is_minimal() -> None:
    """With nothing configured the policy is ``minimal``."""
    assert config.resolve({}, {}).os_input == "minimal"


def test_env_and_cli_choose_the_policy() -> None:
    """The environment sets the policy and the CLI overrides it."""
    assert config.resolve({}, {"QTPY_MCP_OS_INPUT": "on"}).os_input == "on"
    assert config.resolve({"os_input": "off"}, {"QTPY_MCP_OS_INPUT": "minimal"}).os_input == "off"


def test_bad_value_is_a_config_error() -> None:
    """An unknown policy raises and lists the valid ones."""
    with pytest.raises(config.ConfigError, match="on, off, minimal"):
        config.resolve({"os_input": "sometimes"}, {})
