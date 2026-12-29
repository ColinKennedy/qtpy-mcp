"""Capability groups: choose which tools the server exposes.

Every tool is registered with :func:`qt_tool`, which tags it with one *group* and says
whether it only reads state (``read_only=True``). The server then exposes only the tools
whose group is enabled. A disabled tool is absent from ``tools/list`` and a call to it
fails with "Unknown tool".

Configuration (CLI flag beats environment variable):

* ``--capabilities`` / ``QTPY_MCP_CAPABILITIES``: comma-separated group names. Plain names
  replace the default set (``core`` is always on). Names starting with ``+`` or ``-``
  change the default set instead, e.g. ``+window,+evidence`` or ``-input``. ``all`` means every
  group, ``eval`` included.
* ``--read-only`` / ``QTPY_MCP_READ_ONLY=1``: keep only tools tagged ``read_only``.

Adding a tool from another module::

    from qtpy_mcp.server.capabilities import qt_tool

    @qt_tool(group="app")
    async def qt_my_tool(...) -> str: ...
"""

from __future__ import annotations

import inspect
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol, TypeVar

from mcp.types import ToolAnnotations

from qtpy_mcp.untyped import AnyCallable

_ENV_CAPABILITIES = "QTPY_MCP_CAPABILITIES"
_ENV_READ_ONLY = "QTPY_MCP_READ_ONLY"

#: Group name -> what it holds.
GROUPS: Mapping[str, str] = {
    "core": "Find, snapshot, read and screenshot. Always on.",
    "input": "Click, type, keys, mouse, scroll, drag, drop, focus, set property, invoke slot.",
    "widgets": "Widget-specific helpers: values, item views, menus, containers, dialogs.",
    "window": "Window geometry, docks, resize sweeps, DPI and palette.",
    "evidence": "GIF recording, visual diffs, traces, highlights, accessibility audit, timing.",
    "assert": "Expectations and waits.",
    "app": "Signals, QSettings, clipboard, animations, stubs, DCC host commands.",
    "lifecycle": "Start and close Qt apps (qt_launch, qt_close).",
    "attach": "Inject the probe into a running process.",
    "eval": "Run arbitrary code in the app. Off by default.",
    "vtk": "VTK scene inspection.",
}

#: Groups that are on unless configured otherwise: find, read, drive and assert on an app, and
#: start or attach to one. The rest (window geometry, evidence, app control, VTK) is opt-in
#: with ``--capabilities +window,+evidence,+app,+vtk``, so a client does not pay for about 20
#: tools it may never call.
_DEFAULT_GROUPS: frozenset[str] = frozenset(
    {"core", "input", "widgets", "assert", "lifecycle", "attach"}
)
#: Every group except ``eval``: what the default was before the set was reduced.
_ALL_BUT_EVAL: frozenset[str] = frozenset(GROUPS) - {"eval"}
#: Groups that cannot be switched off.
_ALWAYS_ON: frozenset[str] = frozenset({"core"})

_F = TypeVar("_F", bound=AnyCallable)


_SPECS: dict[str, _ToolSpec] = {}
_server: _ToolServer | None = None


_HEADLESS_WINDOW_NOTE = "Needs a shown window (offscreen is fine; no desktop or focus needed)."


#: Probe RPC method -> (group, read_only), for tools that run other tools' methods
#: (``qt_batch``). A method missing from this table is refused unless the configuration
#: is the unrestricted default.
_BATCH_METHODS: Mapping[str, tuple[str, bool]] = {
    "click": ("input", False),
    "type_text": ("input", False),
    "key_press": ("input", False),
    "set_property": ("input", False),
    "invoke_slot": ("input", False),
    "trigger_action": ("input", False),
    "get_text": ("core", True),
    "wait_for": ("core", True),
    "wait": ("core", True),
    "snapshot": ("core", True),
    "find_widget": ("core", True),
    "screenshot": ("core", True),
    "eval": ("eval", False),
}


class CapabilitiesError(ValueError):
    """Bad ``--capabilities`` value."""


@dataclass(frozen=True)
class _ToolSpec:
    name: str
    group: str
    read_only: bool
    fn: AnyCallable
    annotations: ToolAnnotations
    needs_window: bool = False
    needs_desktop_for_os_input: bool = False


@dataclass(frozen=True)
class CapabilitiesConfig:
    """Which tool groups the server exposes, and whether only read-only tools."""

    groups: frozenset[str] = _DEFAULT_GROUPS
    read_only: bool = False

    def allows(self, group: str, *, read_only: bool) -> bool:
        """Return whether a tool with this group may be listed."""
        return group in self.groups and (read_only or not self.read_only)

    @property
    def unrestricted(self) -> bool:
        """True when every group but ``eval`` is on and writes are allowed."""
        return self.groups == _ALL_BUT_EVAL and not self.read_only


# Uses, or must run after, a definition above it, so it cannot move up.
_config: CapabilitiesConfig = CapabilitiesConfig()  # colint: ignore[STY-004]
_exposed: set[str] = set()  # colint: ignore[STY-004]


class _ToolServer(Protocol):
    def add_tool(
        self,
        fn: AnyCallable,
        name: str | None = None,
        *,
        annotations: ToolAnnotations | None = None,
    ) -> None: ...
    def remove_tool(self, name: str) -> None: ...


def _apply_tokens(base: frozenset[str], value: str) -> set[str]:
    """Apply a comma-separated capability list to the base groups."""
    tokens = [t.strip() for t in value.split(",") if t.strip()]
    relative = all(t[0] in "+-" for t in tokens)

    if not relative and any(t[0] in "+-" for t in tokens):
        raise CapabilitiesError("cannot mix plain group names with +name / -name in one list")

    groups = set(base) if relative else set(_ALWAYS_ON)

    for token in tokens:
        sign = token[0] if token[0] in "+-" else "+"
        name = token.lstrip("+-").lower()
        names = set(GROUPS) if name == "all" else {name}
        unknown = names - set(GROUPS)

        if unknown:
            raise CapabilitiesError(
                f"unknown group {name!r}; choose from: {', '.join(GROUPS)}, all"
            )

        if sign == "-":
            groups -= names - _ALWAYS_ON
        else:
            groups |= names

    return groups


def parse_capabilities(value: str | None, base: frozenset[str] = _DEFAULT_GROUPS) -> frozenset[str]:
    """Turn a ``--capabilities`` string into a set of group names (see the module docstring).

    ``base`` is the set that ``+name`` / ``-name`` change and that an empty value means.
    """
    # An empty string is a value of its own here, not the same as None.
    if value is None or not value.strip():  # colint: ignore[API-006]
        return base

    groups = _apply_tokens(base, value)

    return frozenset(groups | _ALWAYS_ON)


def _truthy(value: str | None) -> bool:
    return value is not None and value.strip().lower() in {"1", "true", "yes", "on"}


def _config_from_env(env: Mapping[str, str] | None = None) -> CapabilitiesConfig:
    source = os.environ if env is None else env

    return CapabilitiesConfig(
        groups=parse_capabilities(source.get(_ENV_CAPABILITIES)),
        read_only=_truthy(source.get(_ENV_READ_ONLY)),
    )


def _config_from_args(
    capabilities: str | None, read_only: bool, env: Mapping[str, str] | None = None
) -> CapabilitiesConfig:
    """CLI values beat the environment; ``None`` / ``False`` fall back to it."""
    base = _config_from_env(env)

    return CapabilitiesConfig(
        groups=parse_capabilities(capabilities) if capabilities else base.groups,
        read_only=read_only or base.read_only,
    )


def current_config() -> CapabilitiesConfig:
    """Return the capabilities in effect."""
    return _config


def _specs() -> Mapping[str, _ToolSpec]:
    """Every tool registered with :func:`qt_tool`, enabled or not."""
    return _SPECS


def _tool_group(name: str) -> str | None:
    spec = _SPECS.get(name)

    return spec.group if spec else None


def _sync_one(spec: _ToolSpec) -> None:
    if _server is None:
        return

    wanted = _config.allows(spec.group, read_only=spec.read_only)

    if wanted and spec.name not in _exposed:
        _server.add_tool(spec.fn, name=spec.name, annotations=spec.annotations)
        _exposed.add(spec.name)
    elif not wanted and spec.name in _exposed:
        _server.remove_tool(spec.name)
        _exposed.discard(spec.name)


def _tool_annotations(
    *, read_only: bool, destructive: bool = False, idempotent: bool = False
) -> ToolAnnotations:
    """The MCP behaviour hints for a tool, so a client can tell what a call may do.

    ``open_world`` is always false: every tool acts on a local Qt app the user started.
    The destructive and idempotent hints only mean something for tools that change state,
    so they are left out of read-only tools.
    """
    if read_only:
        return ToolAnnotations(read_only_hint=True, open_world_hint=False)

    return ToolAnnotations(
        read_only_hint=False,
        destructive_hint=destructive,
        idempotent_hint=idempotent,
        open_world_hint=False,
    )


def qt_tool(
    *,
    group: str,
    read_only: bool = False,
    mutates: bool = False,
    destructive: bool = False,
    idempotent: bool = False,
    needs_window: bool = False,
) -> Callable[[_F], _F]:
    """Register a tool under a capability group.

    ``read_only=True`` means the tool never changes the app (so ``--read-only`` keeps it).
    When unsure, leave it ``False``. The function is returned unchanged, so tests can
    still call it directly.

    ``mutates=True`` is for a tool that ``--read-only`` keeps but that can still change the
    app when the server is not read-only (``qt_batch`` checks every step itself). Its
    ``readOnlyHint`` is then false. ``destructive`` marks a call that can lose state (closing
    the app, running code); ``idempotent`` one that is safe to repeat with the same result.
    These three only shape the annotations sent to clients.

    ``needs_window=True`` marks a tool that only works on something shown in a window
    (rendering, hit-testing, input that waits for its target to be visible). Offscreen windows
    count; nothing needs a desktop except ``input_mode="os"``, which is detected from the
    function's signature. The window requirement is appended to the tool's description for
    agents and both facts are listed in ``docs/HEADLESS.md``.
    """
    if group not in GROUPS:
        raise CapabilitiesError(f"unknown group {group!r}; choose from: {', '.join(GROUPS)}")

    def decorator(fn: _F) -> _F:
        hints = _tool_annotations(
            read_only=read_only and not mutates, destructive=destructive, idempotent=idempotent
        )
        os_input = "input_mode" in inspect.signature(fn).parameters
        spec = _ToolSpec(fn.__name__, group, read_only, fn, hints, needs_window, os_input)
        _annotate_headless(fn, needs_window)

        if spec.name in _SPECS:
            raise CapabilitiesError(f"tool {spec.name!r} registered twice")

        _SPECS[spec.name] = spec
        _sync_one(spec)

        return fn

    return decorator


def _annotate_headless(fn: AnyCallable, needs_window: bool) -> None:
    """Append the window requirement to ``fn``'s docstring (it becomes the tool description).

    The ``input_mode="os"`` warning is *not* repeated per tool: it lives once in the server
    ``instructions`` (``mcp_server.py``), which an agent receives when it connects.
    """
    if not needs_window:
        return

    # In the summary paragraph, not at the end: the end is usually inside ``Args:``, where a
    # "Word: text" line reads as a parameter.
    doc = fn.__doc__ or ""
    summary, separator, rest = doc.partition("\n\n")
    fn.__doc__ = f"{summary.rstrip()} {_HEADLESS_WINDOW_NOTE}{separator}{rest}"


def _unregister(name: str) -> None:
    """Remove a tool again (for tests and plugins that add tools temporarily)."""
    spec = _SPECS.pop(name)

    if _server is not None and spec.name in _exposed:
        _server.remove_tool(spec.name)
        _exposed.discard(spec.name)


def bind(server: _ToolServer, config: CapabilitiesConfig | None = None) -> None:
    """Attach the MCP server; tools registered before or after are exposed per ``config``."""
    global _server, _exposed
    _server = server
    _exposed = set()
    apply(config if config is not None else _config_from_env())


def apply(config: CapabilitiesConfig) -> None:
    """Switch to ``config``: add newly allowed tools and remove disabled ones."""
    global _config
    _config = CapabilitiesConfig(groups=config.groups | _ALWAYS_ON, read_only=config.read_only)

    for spec in _SPECS.values():
        _sync_one(spec)


def batch_step_error(method: str) -> str | None:
    """Why ``method`` may not run in ``qt_batch`` under the current capabilities, or ``None``."""
    entry = _BATCH_METHODS.get(method)

    if entry is None:
        if _config.unrestricted:
            return None

        return f"method {method!r} is not allowed in qt_batch with restricted capabilities"

    group, read_only = entry

    if _config.allows(group, read_only=read_only):
        return None

    if group not in _config.groups:
        return f"method {method!r} needs the {group!r} capability group, which is disabled"

    return f"method {method!r} changes the app and the server is in read-only mode"
