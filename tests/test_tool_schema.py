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
from mcp.types import Tool, ToolAnnotations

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
        """Fetch a reply."""
        async with Client(mcp_server.mcp) as client:
            return {tool.name: tool for tool in (await client.list_tools()).tools}

    return run(fetch)


def test_every_parameter_has_a_description() -> None:
    """Every parameter has a description."""
    missing = [
        f"{tool.name}.{name}"
        for tool in _tools().values()
        for name, prop in (tool.input_schema.get("properties") or {}).items()
        if not prop.get("description")
    ]
    assert not missing, f"document these in the tool's Args: block: {missing}"


def test_args_blocks_are_not_repeated_in_the_tool_description() -> None:
    """Args blocks are not repeated in the tool description."""
    repeated = [name for name, tool in _tools().items() if "Args:" in (tool.description or "")]
    assert not repeated


def test_descriptions_only_name_tools_that_exist() -> None:
    """Descriptions only name tools that exist."""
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
    """Documented parameters exist."""
    for name, spec in capabilities._specs().items():
        parameters = set(inspect.signature(spec.fn).parameters)
        unknown = (
            set(_param_descriptions(spec.fn.__doc__ or "")) - parameters - set(SHARED_PARAM_DOCS)
        )
        assert not unknown, f"{name}: Args: documents {sorted(unknown)}, which are not parameters"


def _expect_closed_world_hints(name: str, tool: Tool) -> None:
    """Expect closed world hints."""
    assert tool.annotations is not None, name
    assert tool.annotations.open_world_hint is False, name
    assert tool.annotations.read_only_hint is not None, name


def test_every_tool_has_annotations() -> None:
    """Every tool has annotations."""
    for name, tool in _tools().items():
        _expect_closed_world_hints(name, tool)


def test_read_only_hint_follows_the_read_only_flag() -> None:
    """Read only hint follows the read only flag."""
    tools = _tools()

    for name, spec in capabilities._specs().items():
        expected = spec.read_only and name not in READ_ONLY_POLICY_BUT_MUTATES
        assert tools[name].annotations is not None
        assert tools[name].annotations.read_only_hint is expected, name


def _expect_batch_writable(annotations: ToolAnnotations | None) -> None:
    """Expect batch writable."""
    assert annotations is not None
    assert annotations.read_only_hint is False
    assert capabilities._specs()["qt_batch"].read_only  # --read-only still keeps it


def test_qt_batch_is_not_hinted_read_only() -> None:
    """Qt batch is not hinted read only."""
    annotations = _tools()["qt_batch"].annotations
    _expect_batch_writable(annotations)


@pytest.mark.parametrize("name", ["qt_close", "qt_eval", "qt_host", "qt_window", "qt_settings"])
def test_tools_that_can_lose_state_are_hinted_destructive(name: str) -> None:
    """Tools that can lose state are hinted destructive."""
    annotations = _tools()[name].annotations
    assert annotations is not None
    assert annotations.destructive_hint is True


def _expect_not_destructive(annotations: ToolAnnotations | None) -> None:
    """Expect not destructive."""
    assert annotations is not None
    assert annotations.read_only_hint is False
    assert annotations.destructive_hint is False


def test_ordinary_input_tools_are_not_hinted_destructive() -> None:
    """Ordinary input tools are not hinted destructive."""
    annotations = _tools()["qt_mouse"].annotations
    _expect_not_destructive(annotations)


def _expect_read_only(annotations: ToolAnnotations | None) -> None:
    """Expect read only."""
    assert annotations is not None
    assert annotations.read_only_hint is True
    assert annotations.destructive_hint is None


def test_read_only_tools_carry_no_destructive_hint() -> None:
    """Read only tools carry no destructive hint."""
    annotations = _tools()["qt_snapshot"].annotations
    _expect_read_only(annotations)


def test_string_choices_are_enums() -> None:
    """String choices are enums."""
    properties = _tools()["qt_window"].input_schema["properties"]
    assert "close" in properties["action"]["enum"]
    assert (
        {
            "left",
            "right",
            "middle",
        }
    ) == set(_tools()["qt_mouse"].input_schema["properties"]["button"]["enum"])


def test_instance_parameter_gets_the_shared_description() -> None:
    """Instance parameter gets the shared description."""
    prop = _tools()["qt_click"].input_schema["properties"]["instance"]
    assert prop["description"] == SHARED_PARAM_DOCS["instance"]


# --- split_args ---------------------------------------------------------------------------


def test_split_args_moves_the_block_out_of_the_description() -> None:
    """Split args moves the block out of the description."""
    doc = """Do a thing.

    Args:
        ref: Widget ref.
        x, y: Position.
        text: Long text that
            continues here.

    Returns the result.
    """
    description, described = split_args(doc)
    assert "Do a thing.\n\nReturns the result." == description
    assert (
        {
            "ref": "Widget ref.",
            "x": "Position.",
            "y": "Position.",
            "text": "Long text that continues here.",
        }
    ) == described


def test_split_args_without_a_block_changes_nothing() -> None:
    """Split args without a block changes nothing."""
    assert ("Just a summary.", {}) == split_args("Just a summary.")


def test_split_args_ends_the_block_at_a_dedent() -> None:
    """Split args ends the block at a dedent."""
    description, described = split_args("Summary.\n\nArgs:\n    a: One.\nTrailing note.")
    assert {"a": "One."} == described
    assert "Summary.\n\nTrailing note." == description
