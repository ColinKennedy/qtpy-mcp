"""The tools marked ``needs_window`` in code match ``docs/HEADLESS.md``, and say so to agents."""

from __future__ import annotations

import inspect
import re
from pathlib import Path

import qtpy_mcp.server.mcp_server  # noqa: F401  (registers the tools)
from qtpy_mcp.server.capabilities import _HEADLESS_WINDOW_NOTE, _specs

DOC = (Path(__file__).resolve().parent.parent / "docs" / "HEADLESS.md").read_text(encoding="utf-8")


def _tools_listed_after(marker: str) -> set[str]:
    section = DOC.split(marker, 1)[1].split("\n\n", 1)[0]

    return set(re.findall(r"`(qt_[a-z_]+)`", section))


def test_window_tools_in_code_match_the_doc() -> None:
    """The window-bound tools in code are exactly the ones the doc lists."""
    in_code = {n for n, s in _specs().items() if s.needs_window}
    # the doc lists them in two sentences (rendering tools, then input tools)
    section = DOC.split("Tools that **need a shown window**:", 1)[1].split("\n\n", 1)[0]
    assert in_code == set(re.findall(r"`(qt_[a-z_]+)`", section))


def test_os_input_tools_in_code_match_the_doc() -> None:
    """The tools needing a real desktop for OS input match the doc's list."""
    in_code = {n for n, s in _specs().items() if s.needs_desktop_for_os_input}
    assert in_code == _tools_listed_after('Tools whose **`input_mode="os"`** needs a real desktop:')


def test_tool_descriptions_carry_the_requirements() -> None:
    """A tool's docstring mentions a shown window exactly when the tool needs one."""
    for name, spec in _specs().items():
        doc = inspect.getdoc(spec.fn) or ""
        assert (_HEADLESS_WINDOW_NOTE in doc) is spec.needs_window, name


def test_the_os_input_warning_is_in_the_server_instructions() -> None:
    """Agents get the warning once, at connect time, instead of on every tool."""
    # NOTE: Qt is optional; this module must load without it.
    from qtpy_mcp.server.mcp_server import mcp

    text = mcp.instructions or ""
    assert 'input_mode="os"' in text

    for phrase in ("REAL cursor and keyboard", "steals focus", "Do NOT"):
        assert phrase in text
