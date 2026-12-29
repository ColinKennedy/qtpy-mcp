"""The tool list documents every parameter and tells clients what a tool may do.

Glama's TDQS grade (and any schema-driven client) reads per-parameter descriptions and the
MCP annotations. These tests keep both complete as tools are added.
"""

from __future__ import annotations

import inspect
import re
from collections.abc import Iterator

import pytest
from mcp import Client
from mcp.types import Tool

from qtpy_mcp.server import capabilities, mcp_server
from qtpy_mcp.server.schema_docs import SHARED_PARAM_DOCS, _param_descriptions, split_args
from tests.fakes import run

#: Tools that ``--read-only`` keeps (``read_only=True``) but that can still change the app.
READ_ONLY_POLICY_BUT_MUTATES = {"qt_batch"}


@pytest.fixture(autouse=True)
def _every_tool() -> Iterator[None]:
    """List all tools, ``qt_eval`` included; restore the default afterwards."""
    capabilities.apply(capabilities.CapabilitiesConfig(groups=frozenset(capabilities.GROUPS)))

    yield
    capabilities.apply(capabilities.CapabilitiesConfig())


def _tools() -> dict[str, Tool]:
    async def fetch() -> dict[str, Tool]:
        async with Client(mcp_server.mcp) as client:
            return {tool.name: tool for tool in (await client.list_tools()).tools}

    return run(fetch)


def test_every_parameter_has_a_description() -> None:
    missing = [
        f"{tool.name}.{name}"
        for tool in _tools().values()
        for name, prop in (tool.input_schema.get("properties") or {}).items()
        if not prop.get("description")
    ]
    assert not missing, f"document these in the tool's Args: block: {missing}"


def test_args_blocks_are_not_repeated_in_the_tool_description() -> None:
    repeated = [name for name, tool in _tools().items() if "Args:" in (tool.description or "")]
    assert not repeated


def test_descriptions_only_name_tools_that_exist() -> None:
    tools = _tools()
    stale = {
        f"{tool.name}: {mentioned}"
        for tool in tools.values()
        for text in (
            tool.description or "",
            *(
                p.get("description", "")
                for p in (tool.input_schema.get("properties") or {}).values()
            ),
        )
        for mentioned in re.findall(r"qt_[a-z][a-z_]*", text)
        if mentioned not in tools
    }
    assert not stale, f"point these at a tool that exists: {sorted(stale)}"


def test_documented_parameters_exist() -> None:
    for name, spec in capabilities._specs().items():
        parameters = set(inspect.signature(spec.fn).parameters)
        unknown = (
            set(_param_descriptions(spec.fn.__doc__ or "")) - parameters - set(SHARED_PARAM_DOCS)
        )
        assert not unknown, f"{name}: Args: documents {sorted(unknown)}, which are not parameters"


def test_every_tool_has_annotations() -> None:
    for name, tool in _tools().items():
        assert tool.annotations is not None, name
        assert tool.annotations.open_world_hint is False, name
        assert tool.annotations.read_only_hint is not None, name


def test_read_only_hint_follows_the_read_only_flag() -> None:
    tools = _tools()

    for name, spec in capabilities._specs().items():
        expected = spec.read_only and name not in READ_ONLY_POLICY_BUT_MUTATES
        assert tools[name].annotations is not None
        assert tools[name].annotations.read_only_hint is expected, name


def test_qt_batch_is_not_hinted_read_only() -> None:
    annotations = _tools()["qt_batch"].annotations
    assert annotations is not None
    assert annotations.read_only_hint is False
    assert capabilities._specs()["qt_batch"].read_only  # --read-only still keeps it


@pytest.mark.parametrize("name", ["qt_close", "qt_eval", "qt_host", "qt_window", "qt_settings"])
def test_tools_that_can_lose_state_are_hinted_destructive(name: str) -> None:
    annotations = _tools()[name].annotations
    assert annotations is not None
    assert annotations.destructive_hint is True


def test_ordinary_input_tools_are_not_hinted_destructive() -> None:
    annotations = _tools()["qt_mouse"].annotations
    assert annotations is not None
    assert annotations.read_only_hint is False
    assert annotations.destructive_hint is False


def test_read_only_tools_carry_no_destructive_hint() -> None:
    annotations = _tools()["qt_snapshot"].annotations
    assert annotations is not None
    assert annotations.read_only_hint is True
    assert annotations.destructive_hint is None


def test_string_choices_are_enums() -> None:
    properties = _tools()["qt_window"].input_schema["properties"]
    assert "close" in properties["action"]["enum"]
    assert set(_tools()["qt_mouse"].input_schema["properties"]["button"]["enum"]) == {
        "left",
        "right",
        "middle",
    }


def test_instance_parameter_gets_the_shared_description() -> None:
    prop = _tools()["qt_click"].input_schema["properties"]["instance"]
    assert prop["description"] == SHARED_PARAM_DOCS["instance"]


# --- split_args ---------------------------------------------------------------------------


def test_split_args_moves_the_block_out_of_the_description() -> None:
    doc = """Do a thing.

    Args:
        ref: Widget ref.
        x, y: Position.
        text: Long text that
            continues here.

    Returns the result.
    """
    description, described = split_args(doc)
    assert description == "Do a thing.\n\nReturns the result."
    assert described == {
        "ref": "Widget ref.",
        "x": "Position.",
        "y": "Position.",
        "text": "Long text that continues here.",
    }


def test_split_args_without_a_block_changes_nothing() -> None:
    assert split_args("Just a summary.") == ("Just a summary.", {})


def test_split_args_ends_the_block_at_a_dedent() -> None:
    description, described = split_args("Summary.\n\nArgs:\n    a: One.\nTrailing note.")
    assert described == {"a": "One."}
    assert description == "Summary.\n\nTrailing note."
