"""Policy for real operating-system input (``input_mode="os"``).

``input_mode="os"`` drives the user's real cursor and keyboard. Most tasks never need it, and
an agent that can see the option will sometimes pick it and steal the user's focus. The
``os_input`` setting (``--os-input`` / ``QTPY_MCP_OS_INPUT`` / ``os_input = ...``) controls it:

* ``on``: every input tool offers ``input_mode="os"``.
* ``minimal`` (default): only the tools that cannot do their job without it
  (:data:`OS_REQUIRED_TOOLS`: a native ``QDrag``, OS-wide shortcuts) offer it. The others
  behave as in ``off``.
* ``off``: no tool offers it.

Where a tool does not offer ``os``, the server hides it completely from the agent: the
``input_mode`` parameter is dropped from the tool's input schema, and the sentences about it
are removed from tool descriptions and the server instructions (they are wrapped in
``<os>...</os>`` in the source). A call that passes ``input_mode="os"`` anyway is refused with
:class:`OsInputDisabledError`, whose message tells the agent to use the default mode.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from typing import Literal

from mcp.server.mcpserver.exceptions import ToolError

OsInput = Literal["on", "off", "minimal"]
OS_INPUT_CHOICES: tuple[OsInput, ...] = ("on", "off", "minimal")
DEFAULT_OS_INPUT: OsInput = "minimal"

#: The parameter that is hidden from the schema.
_PARAMETER = "input_mode"

#: Tools that keep ``input_mode="os"`` under ``minimal``: a native ``QDrag`` loop and
#: OS-wide key handling cannot be reached with synthesized Qt events.
_OS_REQUIRED_TOOLS: frozenset[str] = frozenset({"qt_drag", "qt_keys"})

#: ``qt_batch`` step method -> the tool that has the same ``input_mode`` parameter.
_BATCH_METHOD_TOOLS: Mapping[str, str] = {
    "click": "qt_mouse",
    "mouse": "qt_mouse",
    "scroll": "qt_scroll",
    "drag": "qt_drag",
    "key_press": "qt_keys",
    "keys": "qt_keys",
}

_MARKED = re.compile(r"<os>(.*?)</os>", re.DOTALL)

_policy: OsInput = DEFAULT_OS_INPUT
_listeners: list[Callable[[], None]] = []


class OsInputDisabledError(ToolError):
    """``input_mode="os"`` was requested where the server's ``os_input`` setting forbids it."""


def set_policy(policy: OsInput) -> None:
    """Make ``policy`` the active setting (called when the configuration is applied)."""
    global _policy
    _policy = policy

    for listener in _listeners:
        listener()


def on_change(listener: Callable[[], None]) -> None:
    """Call ``listener`` whenever the policy is set (to re-render text built from it)."""
    _listeners.append(listener)


def _allows(tool: str, setting: OsInput | None = None) -> bool:
    """Whether ``tool`` offers ``input_mode="os"`` under ``setting`` (default: the active one)."""
    active = _policy if setting is None else setting

    if active == "on":
        return True

    return active == "minimal" and tool in _OS_REQUIRED_TOOLS


def _any_allowed(setting: OsInput | None = None) -> bool:
    """Whether at least one tool offers ``input_mode="os"``."""
    return (_policy if setting is None else setting) != "off"


def _refusal(tool: str, setting: OsInput | None = None) -> str:
    """The message for an agent that asked ``tool`` for ``input_mode="os"``."""
    active = _policy if setting is None else setting

    if active == "minimal":
        scope = f"is only available on {', '.join(sorted(_OS_REQUIRED_TOOLS))}"
    else:
        scope = "is disabled on this server"

    return (
        f"input_mode='os' {scope} (os_input={active}), so {tool} cannot use it. "
        "Use input_mode='qt' (the default) instead: it sends synthesized Qt events that work "
        "on background and offscreen windows without touching the user's real mouse or keyboard."
    )


def resolve(tool: str, input_mode: str) -> str | None:
    """The ``input_mode`` to send to the probe: ``None`` for ``qt``, ``"os"`` when allowed.

    Raises :class:`OsInputDisabledError` when ``os`` is asked for and the policy forbids it.
    """
    # Safe to call in any state is this function's contract.
    if input_mode == "qt":  # colint: ignore[API-001]
        return None

    if input_mode == "os" and not _allows(tool):
        raise OsInputDisabledError(_refusal(tool))

    return input_mode


# Looking the value up is part of this helper's job.
def check_batch_step(  # colint: ignore[API-002]
    method: str, params: Mapping[str, object]
) -> str | None:
    """Why a ``qt_batch`` step may not run under the policy, or ``None``."""
    # Safe to call in any state is this function's contract.
    if params.get(_PARAMETER) != "os":  # colint: ignore[API-001]
        return None

    tool = _BATCH_METHOD_TOOLS.get(method, method)

    return None if _allows(tool) else _refusal(tool)


def hide_parameter(tool: str, schema: dict[str, object]) -> None:
    """Remove ``input_mode`` from a tool's input schema (in place) unless the tool offers os."""
    # Safe to call in any state is this function's contract.
    if _allows(tool):  # colint: ignore[API-001]
        return

    properties = schema.get("properties")

    if isinstance(properties, dict):
        properties.pop(_PARAMETER, None)

    required = schema.get("required")

    if isinstance(required, list) and _PARAMETER in required:
        required.remove(_PARAMETER)


def _render_text(text: str, *, visible: bool) -> str:
    """Resolve ``<os>...</os>`` spans: keep the inside when ``visible``, else drop the span."""
    return _MARKED.sub(lambda m: m.group(1) if visible else "", text)


def render_for_tool(tool: str, text: str) -> str:
    """Fill in the OS input text for one tool's description."""
    return _render_text(text, visible=_allows(tool))


def render_global(text: str) -> str:
    """Fill in the OS input text for the server instructions."""
    return _render_text(text, visible=_any_allowed())
