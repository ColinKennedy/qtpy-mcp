"""MCP server that exposes Qt probe capabilities as MCP tools."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Literal, TypeVar

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.context import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, ImageContent, InputRequiredResult, TextContent
from mcp.types import Tool as MCPTool

from qtpy_mcp import registry
from qtpy_mcp.attach import AttachError, attach
from qtpy_mcp.client.codegen import emit_pytest_source
from qtpy_mcp.client.errors import QtClientError
from qtpy_mcp.client.launcher import terminate
from qtpy_mcp.json_types import JSON, JsonObject, as_json, as_json_object, as_shape
from qtpy_mcp.locator_types import LocatorResult
from qtpy_mcp.reply_types import (
    ActivePopupReply,
    AnnotatedScreenshotReply,
    BatchReply,
    DescribeLayoutReply,
    DockListing,
    DockStateReply,
    ExpectReply,
    FindRelativeReply,
    FindReply,
    FindTargetReply,
    GetTextReply,
    GraphicsReply,
    InputReply,
    InvokeResult,
    IssuesReply,
    LegendEntry,
    ListWindowsReply,
    MenuItemsReply,
    MessagesReply,
    MinSizeReply,
    NeighborsReply,
    ObjectTreeReply,
    OcclusionReply,
    QmlItemsReply,
    QmlPropertyReply,
    RecordStartReply,
    RecordStopReply,
    SceneSnapshotReply,
    ScreenshotReply,
    SetValueReply,
    SignalsReply,
    SnapshotReply,
    ThreadCheckReply,
    ToolbarInfo,
    TraceCaptureReply,
    TraceStartReply,
    TraceStopReply,
    TriggerActionReply,
    VtkScreenshotReply,
    WaitUntilReply,
    WidgetDetailsReply,
    WindowClosedReply,
    WindowInfo,
)
from qtpy_mcp.server import capabilities, config, lifecycle, os_input
from qtpy_mcp.server.capabilities import qt_tool
from qtpy_mcp.server.codegen_session import CodegenSession
from qtpy_mcp.server.gif import DEFAULT_MAX_WIDTH as GIF_MAX_WIDTH
from qtpy_mcp.server.gif import encode_gif
from qtpy_mcp.server.instances import InstanceManager
from qtpy_mcp.server.probe_client import ProbeClient, ProbeConnectionError
from qtpy_mcp.server.schema_docs import SHARED_PARAM_DOCS, split_args
from qtpy_mcp.untyped import Factory

if TYPE_CHECKING:
    from qtpy_mcp.reply_types import (
        BatchResult,
        DockInfo,
        InstanceDescription,
        MenuEntry,
        ScoredWidget,
    )
    from qtpy_mcp.server.gif import EncodedGif
    from qtpy_mcp.untyped import ProbeResult

_log = logging.getLogger(__name__)

_DEFAULT_SNAPSHOT_DEPTH = 10
_DEFAULT_SCREENSHOT_FORMAT = "png"
_DEFAULT_JPEG_QUALITY = 80
_MAX_TEXT_PREVIEW_CHARS = 5000
_DEFAULT_EVAL_TIMEOUT_MS = 10_000
_DEFAULT_EVAL_OUTPUT_CHARS = 20_000

#: One JSON argument for qt_invoke_slot: a scalar, or a list or map of scalars.
_SlotScalar = str | int | float | bool | None
_SlotArg = _SlotScalar | list[_SlotScalar] | dict[str, _SlotScalar]

#: Allowed values of the string parameters below. ``tests/test_tool_enums.py`` checks them
#: against the probe so the two cannot drift apart.
_InputMode = Literal["qt", "os"]
_MouseButton = Literal["left", "right", "middle"]
_MouseAction = Literal[
    "click",
    "double_click",
    "triple_click",
    "press",
    "release",
    "move",
    "hover",
    "context_menu",
]
_ScrollTarget = Literal["top", "bottom", "left", "right", "start", "end"]
_DragKind = Literal["drag", "rubber_band", "splitter"]
_DragMode = Literal["auto", "mouse", "mime"]
_DropAction = Literal["copy", "move", "link"]
_DropPosition = Literal["on", "before", "after"]
_KeyAction = Literal["press", "down", "up"]
_TextMethod = Literal["keys", "paste", "ime"]
_FocusAction = Literal["get", "set", "next", "prev"]
_RecordAction = Literal["gif", "start", "stop"]
_WindowAction = Literal[
    "get", "resize", "move", "maximize", "minimize", "restore", "fullscreen", "close"
]
_DockAction = Literal[
    "list", "float", "dock", "tab", "move", "resize", "save_state", "restore_state"
]
_DockArea = Literal["left", "right", "top", "bottom"]
_PaletteName = Literal["light", "dark"]
_TextDirection = Literal["ltr", "rtl"]
_ExpandMode = Literal["auto", "self", "parent", "buddy", "window"]
_ConsoleLevel = Literal["debug", "info", "warning", "critical"]
_LaunchMode = Literal["engine", "view"]
_ItemViewAction = Literal[
    "count", "read", "find", "select", "selected", "expand", "collapse", "edit", "sort"
]
_SelectMode = Literal["replace", "add", "toggle"]
_SortOrder = Literal["asc", "desc"]
_MenuAction = Literal["trigger", "list", "check"]
_HintKind = Literal["status", "tooltip"]
_ContainerAction = Literal["info", "select", "toggle", "scroll"]
_DialogAction = Literal["detect", "fill", "accept", "reject", "open"]
_GraphicsAction = Literal["click", "drag"]
_GraphicsButton = Literal["left", "right"]
_QmlPropertyAction = Literal["get", "set", "list", "signals", "methods", "call"]
_ExpectKind = Literal[
    "text",
    "enabled",
    "checked",
    "visible",
    "focused",
    "count",
    "geometry",
    "property",
    "model_data",
    "actionable",
]
_ExpectMode = Literal["equals", "contains"]
_WaitForCondition = Literal["widget_visible", "window_count_changed", "property_equals"]
_WaitUntilCondition = Literal[
    "window_appears",
    "window_closes",
    "dialog_appears",
    "dialog_closes",
    "busy_cursor_ends",
    "animation_finished",
    "event_loop_idle",
    "signal_emitted",
]
_TraceAction = Literal["start", "capture", "stop"]
_TracePhase = Literal["before", "after", "manual"]
_TimingKind = Literal["event_loop", "paint"]
_SignalSpyAction = Literal["start", "read", "stop"]
_SettingsAction = Literal["read", "write", "isolate"]
_AnimationAction = Literal["list", "advance", "finish"]
_StubAction = Literal["file_dialogs", "network", "calls", "off"]
_HostAction = Literal["info", "run", "selection", "open_panel"]
_CodegenAction = Literal["start", "status", "stop"]

# The tool return annotation also becomes the MCP output schema; ``list[object]`` keeps it a plain
# array, as ``list[Any]`` did, instead of a schema of the content classes.
_ContentBlocks = list[object]

# The MCP tools are registered by ``@qt_tool`` and addressed by function name, so they are the
# module's public surface.
__all__ = [
    "instance_manager",
    "mcp",
    "qt_accessibility_audit",
    "qt_active_popup",
    "qt_animations",
    "qt_attach",
    "qt_batch",
    "qt_check_visible",
    "qt_click",
    "qt_clipboard",
    "qt_close",
    "qt_codegen",
    "qt_container",
    "qt_describe_layout",
    "qt_dialog",
    "qt_dock",
    "qt_drag",
    "qt_drop",
    "qt_emit_signal",
    "qt_environment",
    "qt_eval",
    "qt_expect",
    "qt_find_anywhere",
    "qt_find_min_size",
    "qt_find_widget",
    "qt_focus",
    "qt_generate_locator",
    "qt_get_text",
    "qt_graphics",
    "qt_highlight",
    "qt_host",
    "qt_invoke_slot",
    "qt_item_view",
    "qt_keys",
    "qt_launch",
    "qt_layout_check",
    "qt_list_instances",
    "qt_list_windows",
    "qt_menu",
    "qt_menu_items",
    "qt_messages",
    "qt_mouse",
    "qt_neighbors",
    "qt_object_tree",
    "qt_qml",
    "qt_qml_property",
    "qt_read_hint",
    "qt_record",
    "qt_resize_sweep",
    "qt_scene_snapshot",
    "qt_screenshot",
    "qt_scroll",
    "qt_select_instance",
    "qt_set_property",
    "qt_set_value",
    "qt_settings",
    "qt_signal_spy",
    "qt_signals",
    "qt_snapshot",
    "qt_stub",
    "qt_thread_check",
    "qt_timing",
    "qt_trace",
    "qt_trigger_action",
    "qt_type",
    "qt_visual_diff",
    "qt_vtk_scene_info",
    "qt_vtk_screenshot",
    "qt_wait_for",
    "qt_wait_until",
    "qt_widget_details",
    "qt_window",
]

logger = logging.getLogger("qtpy_mcp.server")


_INSTRUCTIONS = (
    "Qt (PySide2/6, PyQt5/6 via Qt.py) desktop application inspection and interaction.\n"
    "- qt_find_widget: search for widgets by class/name/text — prefer this over qt_snapshot "
    "when you know what you're looking for. Returns refs immediately usable with other tools.\n"
    "- qt_snapshot: full widget tree when you need to understand overall structure or discover "
    "unknown widget hierarchies.\n"
    "- qt_batch: chain multiple operations (click, type, key_press, wait, snapshot, "
    "find_widget...) in a single round trip — use this instead of separate tool calls.\n"
    "- qt_screenshot: ONLY for visual content verification (rendered plots, images, custom "
    "drawing). Never use it to check widget state — qt_snapshot and qt_get_text are faster "
    "and cheaper for that.\n"
    '- INPUT: input tools send synthetic Qt events<os> (input_mode="qt", the default)</os>. '
    "These work on background and offscreen windows and never move the user's mouse, "
    'press their keys or take their window focus.<os> Do NOT pass input_mode="os" unless '
    "the user asked for it or a qt-mode call demonstrably cannot do the job (a native QDrag, "
    "an OS-wide shortcut): it drives the user's REAL cursor and keyboard, can bring the "
    "window to the front and steals focus, so it disrupts whatever they are doing, and it "
    "fails on offscreen/headless apps.</os> "
    'A tool whose description says "Needs a shown window" needs the '
    "window shown, not focused; offscreen is fine.\n"
    "- qt_type with use_clipboard=True for multi-line text (prevents newlines from submitting "
    "each line as a command in console widgets).\n"
    "- Several Qt apps (Houdini, Blender, Maya, ...) can run at once. qt_list_instances shows "
    "them. Address any of them in the SAME conversation by passing `instance` to a tool: a pid "
    '(1252151), an id (houdini-1252151), or words from a window title ("PIPE-1234"). '
    "Switch between apps freely call to call. With exactly one app running no choice is "
    "needed; with several, an ambiguous reference is an error that lists the candidates. "
    "Refs (w1, w2 ...) belong to the instance that issued them."
)


#: Added to a reply whose scan stopped at its time budget (``truncated: true``).
_SCAN_CUT_NOTE = (
    "Stopped at the time budget: the scene is very large and only part of it was searched."
)


_codegen: CodegenSession | None = None


class _CompactServer(MCPServer[object]):
    """MCPServer whose ``tools/list`` omits schema titles (about 15% of the tool list).

    It moves each tool's ``Args:`` docstring block into the per-parameter schema
    descriptions (see :mod:`qtpy_mcp.server.schema_docs`).

    It also scrubs configured secrets and redaction matches from every tool result and
    error message, so a value typed from ``${secret:NAME}`` is never echoed back.
    """

    async def call_tool(
        self, name: str, arguments: JsonObject, context: Context[object, object] | None = None
    ) -> CallToolResult | InputRequiredResult:
        settings = config.current()

        if not settings.secrets and not settings.redact:
            return await super().call_tool(name, arguments, context)

        try:
            result = await super().call_tool(name, arguments, context)
        except ToolError as exc:
            raise ToolError(settings.scrub(str(exc))) from exc

        return _scrub_result(result) if isinstance(result, CallToolResult) else result

    def set_instructions(self, text: str) -> None:
        """Replace the instructions sent to clients that connect from now on."""
        self._lowlevel_server.instructions = text

    async def list_tools(self) -> list[MCPTool]:
        tools = await super().list_tools()
        compact: list[MCPTool] = []

        for tool in tools:
            schema = _strip_titles(tool.input_schema)

            if not isinstance(schema, dict):
                raise TypeError("expected isinstance(schema, dict)")

            os_input.hide_parameter(tool.name, schema)
            description, documented = split_args(
                os_input.render_for_tool(tool.name, tool.description or "")
            )
            _describe_properties(schema, {**SHARED_PARAM_DOCS, **documented})
            compact.append(
                tool.model_copy(update={"input_schema": schema, "description": description})
            )

        return compact


def _strip_titles(schema: object, *, in_properties: bool = False) -> object:
    """Drop the redundant auto-generated ``"title": "Max Depth"`` keys from a JSON schema.

    A property *named* ``title`` (a key of a ``properties`` object) is kept.
    """
    if isinstance(schema, dict):
        return {
            key: _strip_titles(value, in_properties=key == "properties" and not in_properties)
            for key, value in schema.items()
            if in_properties or key != "title" or not isinstance(value, str)
        }

    if isinstance(schema, list):
        return [_strip_titles(item) for item in schema]

    return schema


def _scrub_json(value: object) -> object:
    """Apply the configured secret and redaction scrubbing to every string in ``value``."""
    if isinstance(value, str):
        return config.current().scrub(value)

    if isinstance(value, list):
        return [_scrub_json(item) for item in value]

    if isinstance(value, dict):
        return {key: _scrub_json(item) for key, item in value.items()}

    return value


def _scrub_result(result: CallToolResult) -> CallToolResult:
    content = [
        item.model_copy(update={"text": config.current().scrub(item.text)})
        if isinstance(item, TextContent)
        else item
        for item in result.content
    ]
    structured = _scrub_json(result.structured_content)

    return result.model_copy(
        update={
            "content": content,
            "structured_content": structured if isinstance(structured, dict) else None,
        }
    )


def _describe_properties(schema: dict[str, object], described: dict[str, str]) -> None:
    """Give each property of ``schema`` its description from ``described`` (in place)."""
    properties = schema.get("properties")

    if not isinstance(properties, dict):
        return

    for name, prop in properties.items():
        if isinstance(prop, dict) and "description" not in prop and name in described:
            prop["description"] = described[name]


# Uses, or must run after, a definition above it, so it cannot move up.
mcp = _CompactServer(  # colint: ignore[STY-004]
    "qtpy-mcp",
    instructions=os_input.render_global(_INSTRUCTIONS),
)


def _refresh_instructions() -> None:
    """Re-render the ``<os>...</os>`` spans of the instructions for the active policy."""
    mcp.set_instructions(os_input.render_global(_INSTRUCTIONS))


# Uses, or must run after, a definition above it, so it cannot move up.
os_input.on_change(_refresh_instructions)  # colint: ignore[STY-004]

# Uses, or must run after, a definition above it, so it cannot move up.
instance_manager = InstanceManager()  # colint: ignore[STY-004]
capabilities.bind(  # colint: ignore[STY-004]
    mcp
)  # tools below are exposed according to QTPY_MCP_CAPABILITIES / QTPY_MCP_READ_ONLY


# Uses, or must run after, a definition above it, so it cannot move up.
_R = TypeVar("_R")  # colint: ignore[STY-004]


async def _ensure_connected(instance: str | int | None = None) -> ProbeClient:
    """Connected client for the target app (see qt_list_instances / qt_select_instance)."""
    return await instance_manager.client(instance)


async def _target(instance: str | int | None) -> tuple[str, ProbeClient]:
    """``(instance_id, client)`` for the app a call is addressed to."""
    info = await instance_manager.resolve(instance)

    return info.id, await instance_manager.client(info.id)


def _selector_params(
    describe: str,
    window_title: str,
    class_name: str,
    object_name: str,
    search_fields: list[str] | None,
    min_score: float,
    visible_only: bool = True,
) -> JsonObject:
    params: JsonObject = {
        "describe": describe,
        "window_title": window_title,
        "class_name": class_name,
        "object_name": object_name,
        "min_score": min_score,
        "visible_only": visible_only,
    }

    if search_fields:
        params["search_fields"] = search_fields

    return params


async def _call_typed(
    client: ProbeClient,
    shape: Factory[_R],
    method: str,
    params: JsonObject | None = None,
    *,
    timeout: float | None = None,
) -> _R:
    """Call a probe method and type the reply as the ``TypedDict`` ``shape`` (keys checked)."""
    return as_shape(shape, await client.call(method, params, timeout), method)


def _format_widgets(result: FindReply | FindRelativeReply, *, header: str = "") -> str:
    text = _format_widget_lines(result, header=header)

    return f"{text}\n{_SCAN_CUT_NOTE}" if result.get("truncated") else text


def _flag_suffix(w: ScoredWidget) -> str:
    """Format the hidden and disabled flags of a widget."""
    flags = []

    if not w.get("visible", True):
        flags.append("hidden")

    if not w.get("enabled", True):
        flags.append("disabled")

    return f" [{', '.join(flags)}]" if flags else ""


def _widget_lines(
    header: str, result: FindReply | FindRelativeReply, widgets: list[ScoredWidget]
) -> list[str]:
    """Format one line for each widget."""
    lines = [header or f"Found {result.get('count', len(widgets))} widget(s):"]

    for w in widgets:
        g = w.get("geometry", {})
        size = f"{g.get('width', 0)}x{g.get('height', 0)}"
        name = f' "{w["objectName"]}"' if w.get("objectName") else ""
        text_val = f' text="{w["text"]}"' if w.get("text") else ""
        flag_str = _flag_suffix(w)
        why = ""

        if w.get("matched_field"):
            why = f" (score {w.get('score')}, {w['matched_field']}: {w.get('matched_value', '')!r})"

        near = ""

        if "gap" in w:
            near = f" gap={w['gap']}px" + ("" if w.get("aligned", True) else " (offset)")

        lines.append(
            f"  - {w['class']}{name} [ref={w['ref']}] {size}{text_val}{flag_str}{why}{near}"
        )

    return lines


def _format_widget_lines(result: FindReply | FindRelativeReply, *, header: str) -> str:
    widgets = result.get("widgets", [])

    if not widgets:
        return "No widgets found matching criteria."

    lines = _widget_lines(header, result, widgets)

    return "\n".join(lines)


def _format_legend(legend: list[LegendEntry]) -> str:
    lines = ["Numbered boxes:"]

    for e in legend:
        name = f' "{e["objectName"]}"' if e.get("objectName") else ""
        text = f" text={e['text']!r}" if e.get("text") else ""
        lines.append(f"  {e['n']}: {e['class']}{name}{text} [ref={e['ref']}]")

    return "\n".join(lines)


# --- Instances (several Qt apps at once) ---


def _expand_secrets(text: str) -> str:
    try:
        return config.current().expand_secrets(text)
    except config.ConfigError as exc:
        raise ToolError(str(exc)) from exc


def _save_output(kind: str, data: bytes, extension: str) -> str | None:
    """Write ``data`` into the configured output directory; returns the path to report.

    Returns ``None`` when no ``--output-dir`` is configured (results stay inline only).
    """
    settings = config.current()

    if settings.output_dir is None:
        return None

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    path = settings.output_dir / f"{kind}-{stamp}-{uuid.uuid4().hex[:6]}.{extension}"

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    except OSError as exc:
        logger.error("cannot write '%s' to '%s': '%s'", kind, path, exc)

        raise ToolError(f"Could not save the {kind} to {path}: {exc}") from exc

    return settings.display_path(path)


@qt_tool(group="attach")
async def qt_attach(pid: int, name: str = "", timeout: float = 10.0) -> str:
    """Inject the probe into a running Qt app (CPython only) so the other tools can drive it.

    Use it for an app that was not started with qt_launch and does not load the probe itself;
    prefer qt_launch when you can start the app. Needs `qtpy-mcp[frida]` installed and
    permission to attach to the process, and fails with the reason otherwise. Local processes
    only. The probe registers within `timeout` seconds; confirm with qt_list_instances.

    Args:
        pid: Process id of a running local CPython app that uses Qt.
        name: Instance label (default: derived from the process).
        timeout: Seconds to wait for the probe to register.
    """
    try:
        result = await asyncio.to_thread(attach, pid, name=name or None, timeout=timeout)
    except AttachError as exc:
        raise ToolError(str(exc)) from exc

    return f"Attached to pid {result.pid}: {result.message}. Use qt_list_instances to confirm it."


def _instance_lines(items: list[InstanceDescription]) -> list[str]:
    """Format the list of running instances."""
    lines = [f"{len(items)} instance(s):"]

    for it in items:
        mark = " [selected]" if it.get("selected") else ""
        head = (
            f"  - {it['id']}{mark}: pid {it.get('pid')}, "
            f"{it.get('binding', '?')} {it.get('qt_version', '')}"
        )
        lines.append(head.rstrip())

        if it.get("error"):
            lines.append(f"      unreachable: {it['error']}")

            continue

        if it.get("active_window"):
            lines.append(f"      active window: {it['active_window']}")

        windows = it.get("windows")

        if isinstance(windows, list) and windows:
            lines.append("      windows: " + "; ".join(str(w) for w in windows[:8]))

    return lines


@qt_tool(group="core", read_only=True)
async def qt_list_instances() -> str:
    """List running Qt apps that have the qtpy-mcp probe (Houdini, Blender, Maya, ...).

    Shows each instance id, process, binding and visible window titles. Use the id with
    the `instance` argument of any tool, or with qt_select_instance.
    """
    items = await instance_manager.describe_all()

    if not items:
        return (
            "No running Qt app with the qtpy-mcp probe was found. Start the app with "
            "QTPY_MCP_PROBE=1 or call `qtpy_mcp.probe.install()` inside it."
        )

    lines = _instance_lines(items)

    return "\n".join(lines)


@qt_tool(group="lifecycle")
async def qt_launch(
    command: list[str] | str | None = None,
    args: list[str] | None = None,
    name: str | None = None,
    cwd: str | None = None,
    env: dict[str, str] | None = None,
    startup_timeout: float = 30.0,
    binding: str | None = None,
    offscreen: bool = False,
    keep_alive: bool = False,
    qml: str | None = None,
    mode: _LaunchMode = "engine",
    initial: str | dict[str, object] | None = None,
    style: str | None = None,
    context: list[str] | None = None,
) -> str:
    """Start a Qt app with the probe enabled, wait until it registers, return its id and pid.

    A Python Qt app needs no code change if qtpy-mcp is installed in its Python; a non-Python
    app must load the probe itself. Use the returned id or pid as `instance` on any other
    tool. Fails with the app's output if it exits early or never registers. Closed when this
    server exits unless keep_alive=True; stop earlier with qt_close.

    Give exactly one of `command` and `qml`. `qml` runs a bare .qml file with no Python
    wrapper (needs QtQuick for the Qt binding); a QML load error fails the call and the error
    carries the QML messages.

    Args:
        command: Argv list (preferred) or a command string (split like a shell would).
        args: Extra arguments appended to command (not allowed with qml).
        qml: Path to a .qml file (relative to cwd). Instead of command.
        mode: With qml. "engine" (QQmlApplicationEngine: root is a Window or
            ApplicationWindow) or "view" (QQuickView: root is an Item).
        initial: With qml. JSON object (or dict) of initial properties for the root.
        style: With qml. Quick Controls style, e.g. "Basic" or "Material".
        context: With qml. "Name=file.qml" entries (path relative to the qml file) exposed
            as context properties. Name must not match a .qml file in the same folder.
        name: Instance label (default: random). Becomes QTPY_MCP_NAME.
        cwd: Working directory.
        env: Extra environment variables.
        startup_timeout: Seconds to wait for the probe to register.
        binding: PySide2, PySide6, PyQt5 or PyQt6 (sets QT_PREFERRED_BINDING).
        offscreen: Run headless: set QT_QPA_PLATFORM=offscreen (no visible windows, no desktop
            focus or real input<os>; input_mode='os' is unavailable</os>). The env var
            QTPY_MCP_HEADLESS=1 makes this the default.
        keep_alive: Leave the app running when this server exits.
    """
    # An empty string is a value of its own here, not the same as None.
    if (command is None) == (qml is None):  # colint: ignore[API-006]
        raise ToolError("Give exactly one of `command` and `qml`.")

    try:
        # An empty string is a value of its own here, not the same as None.
        if qml is not None:  # colint: ignore[API-006]
            if args:
                raise ToolError("`args` is only for `command`, not `qml`.")

            app = await asyncio.to_thread(
                lifecycle.launch_qml,
                qml,
                mode=mode,
                initial=initial,
                style=style,
                context=context,
                name=name,
                cwd=cwd,
                env=env,
                timeout=startup_timeout,
                binding=binding,
                offscreen=offscreen,
                keep_alive=keep_alive,
            )
        else:
            # An empty string is a value of its own here, not the same as None.
            if command is None:  # colint: ignore[API-006]
                raise RuntimeError("expected command is not None")

            # An empty string is a value of its own here, not the same as None.
            if (
                mode != "engine"
                or initial is not None  # colint: ignore[API-006]
                or style
                or context  # colint: ignore[API-006]
            ):
                raise ToolError("`mode`, `initial`, `style` and `context` need `qml`.")

            app = await asyncio.to_thread(
                lifecycle.launch,
                command,
                args=args,
                name=name,
                cwd=cwd,
                env=env,
                timeout=startup_timeout,
                binding=binding,
                offscreen=offscreen,
                keep_alive=keep_alive,
            )
    except QtClientError as exc:
        raise ToolError(str(exc)) from exc

    info = app.instance

    return (
        f"Started {info.id} (pid {info.pid}, {info.binding or '?'} {info.qt_version}). "
        f"Use instance={info.id!r} with other tools; close it with qt_close."
    )


@qt_tool(group="lifecycle", destructive=True)
async def qt_close(
    instance: str | int | None = None, force: bool = False, timeout: float = 5.0
) -> str:
    """Close a Qt app: ask it to quit (close all windows, QApplication.quit), then wait.

    With force=True, an app that has not exited after `timeout` seconds is terminated (only
    for apps started by qt_launch). Without force a stuck app is left running and an error
    says so. Returns the app's last output lines when it was started by qt_launch.

    Args:
        force: Terminate an app that has not exited after `timeout` (only for apps started by
            qt_launch).
        timeout: Seconds to wait for the app to exit.
        instance: Target app: id, pid, name or window-title words.
    """
    info = await instance_manager.resolve(instance)
    app = lifecycle.launched(info.id)

    if force and app is None:
        raise ToolError(
            f"{info.id} was not started by qt_launch, so force is not allowed; "
            "close it normally or stop the process yourself."
        )

    client = await instance_manager.client(info.id)

    try:
        await client.call("app_quit")
    except ProbeConnectionError:
        # NOTE: the app went away while answering: that is what we asked for.
        pass

    exited = await asyncio.to_thread(_wait_gone, info, app, timeout)
    how = "quit"

    if not exited:
        if app is None or not force:
            raise ToolError(
                f"{info.id} did not exit within {timeout}s (a window may be showing a "
                "prompt). Retry, or use force=True for an app started by qt_launch."
            )

        await asyncio.to_thread(terminate, app.process, 5.0)
        how = "terminated"

    registry.unregister(info.id)
    await instance_manager.drop(info.id)
    lifecycle.forget(info.id)
    text = f"Closed {info.id} ({how})."

    if app is not None:
        tail = await asyncio.to_thread(app.output.tail, 10)

        if tail:
            text += f"\nLast output:\n{tail}"

    return text


def _wait_gone(
    info: registry.InstanceInfo, app: lifecycle.LaunchedApp | None, timeout: float
) -> bool:
    """Wait until the app's process (or, if not ours, its pid) is gone."""
    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        if app:
            if app.process.poll() is not None and not registry.pid_alive(info.pid):
                return True
        elif not registry.pid_alive(info.pid):
            return True

        time.sleep(0.1)

    return False


@qt_tool(group="core", read_only=True)
async def qt_select_instance(instance: str | int) -> str:
    """Make one running Qt app the default target for later tool calls.

    Use qt_list_instances first to see what is running. Only the default changes: no app is
    started or stopped, and any tool can still target one app with its own `instance` argument.

    Args:
        instance: Instance id, pid, name, or words from a window title, e.g. "PIPE-1234".
    """
    info = await instance_manager.resolve(instance)
    instance_manager.select(info)

    return f"Selected {info.id} (pid {info.pid})."


# --- Snapshot & Navigation ---


@qt_tool(group="core", read_only=True)
async def qt_snapshot(
    max_depth: int = _DEFAULT_SNAPSHOT_DEPTH,
    root_ref: str | None = None,
    skip_hidden: bool = False,
    instance: str | int | None = None,
) -> str:
    """Capture the widget tree as text, with a ref (w1, w2, ...) for each widget.

    Each entry has its class, objectName, text, geometry and state.

    Start here to discover refs, or use qt_find_widget when you know what you are looking for.
    Hidden widgets are included unless skip_hidden=true; big UIs give long output, so limit it
    with max_depth or root_ref. Related: qt_object_tree (every QObject, not only widgets),
    qt_qml (Qt Quick items), qt_describe_layout (a spatial map).

    Args:
        max_depth: How many levels of children to include.
        root_ref: Start at this widget instead of every window.
        skip_hidden: Leave out hidden widgets.
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    params: JsonObject = {"max_depth": max_depth}

    if root_ref:
        params["root_ref"] = root_ref

    if skip_hidden:
        params["skip_hidden"] = skip_hidden

    result = await _call_typed(client, SnapshotReply, "snapshot", params)
    tree = result.get("tree", "")
    count = result.get("widget_count", 0)
    gen = result.get("generation", 0)

    return f"Widgets: {count} (generation {gen})\n\n{tree}"


@qt_tool(group="core", read_only=True)
async def qt_find_widget(
    pattern: str = "",
    class_name: str = "",
    object_name: str = "",
    text: str = "",
    root_ref: str | None = None,
    visible_only: bool = True,
    max_results: int = 20,
    describe: str = "",
    window_title: str = "",
    search_fields: list[str] | None = None,
    min_score: float = 0.5,
    instance: str | int | None = None,
    relation: str = "",
    to: str = "",
) -> str:
    """Search the widget tree; refs work with every other tool. Prefer over qt_snapshot.

    `describe` / `window_title` give a fuzzy, ranked search over all text-like fields;
    each hit says why it matched. Otherwise the substring filters apply. Give at
    least one of pattern, class_name, object_name, text, describe, window_title.

    Args:
        pattern: Substring of class name, objectName or text (any).
        class_name: Exact class name, case-insensitive.
        object_name: Case-insensitive SUBSTRING of objectName (plain text, no wildcards; the
            object_name of qt_screenshot and the other selector tools is a * and ? glob over the
            whole name).
        text: Substring of the widget text.
        root_ref: Search only this widget's subtree.
        describe: Free text, e.g. 'Name goes here:' or 'save the profile'.
        window_title: Fuzzy match on the top-level window title.
        search_fields: Limit `describe` to some fields (text, title, placeholder, tooltip,
            whats_this, status_tip, accessible_name, accessible_description, object_name,
            window_title, tab_text, properties, class_name, style_sheet).
        min_score: Minimum fuzzy score 0-1.
        relation: Spatial search: above, below, left_of, right_of, inside, contains, overlaps or
            nearest; needs `to`. Nearest first, with pixel `gap`. The other filters then narrow
            the candidates.
        to: Reference for `relation`: a ref or a description.
        visible_only: Only visible widgets.
        max_results: Most hits to return.
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)

    if relation:
        spatial = _selector_params(
            describe, window_title, class_name, object_name, search_fields, min_score, visible_only
        )
        spatial.update(relation=relation, to=to, max_results=max_results)

        if root_ref:
            spatial["root_ref"] = root_ref

        found = await _call_typed(client, FindRelativeReply, "find_relative", spatial)
        ref_w = found["reference"]

        return _format_widgets(
            found,
            header=f"{found['count']} widget(s) {relation} {ref_w['class']} [ref={ref_w['ref']}]:",
        )

    if describe or window_title or search_fields:
        sem = _selector_params(
            describe, window_title, class_name, object_name, search_fields, min_score, visible_only
        )
        sem["max_results"] = max_results

        if root_ref:
            sem["root_ref"] = root_ref

        return _format_widgets(await _call_typed(client, FindReply, "find_semantic", sem))

    params: JsonObject = {
        "pattern": pattern,
        "class_name": class_name,
        "object_name": object_name,
        "text": text,
        "visible_only": visible_only,
        "max_results": max_results,
    }

    if root_ref:
        params["root_ref"] = root_ref

    return _format_widgets(await _call_typed(client, FindReply, "find_widget", params))


@qt_tool(group="core", read_only=True, needs_window=True)
async def qt_screenshot(
    ref: str | None = None,
    full_window: bool = False,
    max_width: int | None = None,
    max_height: int | None = None,
    format: str = _DEFAULT_SCREENSHOT_FORMAT,
    quality: int = _DEFAULT_JPEG_QUALITY,
    describe: str = "",
    window_title: str = "",
    class_name: str = "",
    object_name: str = "",
    search_fields: list[str] | None = None,
    expand: _ExpandMode = "auto",
    index: int = 0,
    min_score: float = 0.5,
    instance: str | int | None = None,
    annotate: bool = False,
) -> _ContentBlocks:
    """Screenshot a window or widget, by ref or by description (same filters as qt_find_widget).

    e.g. describe="Name goes here:" (captures the field that label belongs to) or
    window_title="PIPE-1234" with class_name="QDockWidget". No target captures the active
    window. Returns an image plus a note saying what was captured.

    Args:
        ref: Widget ref.
        full_window: Capture the first visible top-level window.
        max_width: Downscale above this width (never above the server's configured cap).
        max_height: Downscale above this height (never above the configured cap).
        format: png or jpeg.
        quality: JPEG quality 1-100.
        describe: as in qt_find_widget.
        window_title: as in qt_find_widget.
        search_fields: as in qt_find_widget.
        min_score: as in qt_find_widget.
        class_name: Qt class; subclasses match.
        object_name: objectName as a * and ? glob over the whole name (qt_find_widget
            matches a plain substring instead).
        expand: auto captures the field a matched label belongs to; the others pick the widget
            itself, its parent, its buddy or its window.
        index: Which ranked match to use (0 = best).
        annotate: Draw a numbered box on every widget; the note maps number to ref.
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    notes: list[str] = []

    if not ref and (describe or window_title or class_name or object_name):
        sel = _selector_params(
            describe, window_title, class_name, object_name, search_fields, min_score
        )
        found = await _call_typed(
            client, FindTargetReply, "find_target", {**sel, "expand": expand, "index": index}
        )
        ref = found["ref"]
        t = found["target"]
        label = t.get("objectName") or t.get("text") or ""
        notes.append(f"Captured {t['class']}{f' {label!r}' if label else ''} [ref={ref}].")

        if found.get("note"):
            notes.append(found["note"])

        alts = found.get("alternatives") or []

        if alts:
            notes.append(
                "Other matches: "
                + "; ".join(f"{a['class']} [ref={a['ref']}] score {a['score']}" for a in alts)
            )

    settings = config.current()
    params: JsonObject = {
        "max_width": min(max_width or settings.screenshot_max_width, settings.screenshot_max_width),
        "max_height": min(
            max_height or settings.screenshot_max_height, settings.screenshot_max_height
        ),
        "format": format,
        "quality": quality,
    }

    if ref:
        params["ref"] = ref

    if full_window:
        params["full_window"] = full_window

    result: ScreenshotReply

    if annotate:
        annotated = await _call_typed(
            client,
            AnnotatedScreenshotReply,
            "screenshot_annotated",
            params,
            timeout=settings.screenshot_timeout,
        )
        notes.append(_format_legend(annotated.get("legend", [])))

        if annotated.get("truncated"):
            notes.append(_SCAN_CUT_NOTE)

        result = annotated
    else:
        result = await _call_typed(
            client, ScreenshotReply, "screenshot", params, timeout=settings.screenshot_timeout
        )

    fmt = result.get("format", "png")
    mime = "image/jpeg" if fmt == "jpeg" else "image/png"
    notes.insert(0, f"Size: {result['width']}x{result['height']}")

    if result.get("capture_method") == "screen":
        notes.append(
            "Capture: screen pixels (the Qt render was entirely black); overlapping windows "
            "may appear."
        )

    saved = _save_output(
        "screenshot", base64.b64decode(result["image"]), "jpg" if fmt == "jpeg" else "png"
    )

    if saved:
        notes.append(f"Saved: {saved}")

    return [
        ImageContent(type="image", data=result["image"], mime_type=mime),
        TextContent(type="text", text="\n".join(notes)),
    ]


# --- GIF recording ---


def _recorded_frames(rec: RecordStopReply) -> list[tuple[bytes, float]]:
    """Decode a recording's frames, rejecting an empty one."""
    frames = [(base64.b64decode(f["png"]), float(f["t"])) for f in rec["frames"]]

    if not frames:
        raise ToolError("The recording captured no frames.")

    return frames


def _gif_notes(encoded: EncodedGif, frame_count: int, rec: RecordStopReply, note: str) -> list[str]:
    """Describe the encoded GIF and anything that went wrong while recording."""
    notes = [
        f"GIF: {encoded.width}x{encoded.height}, {frame_count} frame(s), {encoded.duration_s:.1f}s"
    ]

    if note:
        notes.append(note)

    if rec.get("truncated"):
        notes.append("Stopped early: frame size cap reached (lower max_width or fps).")

    if rec.get("error"):
        notes.append(str(rec["error"]))

    return notes


def _encode_recording(note: str, rec: RecordStopReply) -> tuple[EncodedGif, list[str]]:
    """Encode a recording as a GIF and describe it."""
    frames = _recorded_frames(rec)

    fps = float(rec.get("fps") or 10.0)
    encoded = encode_gif(frames, last_frame_ms=int(1000 / fps), max_width=GIF_MAX_WIDTH)
    notes = _gif_notes(encoded, len(frames), rec, note)

    saved = _save_output("recording", encoded.data, "gif")

    if saved:
        notes.append(f"Saved: {saved}")

    return encoded, notes


def _gif_result(rec: RecordStopReply, note: str = "") -> _ContentBlocks:
    encoded, notes = _encode_recording(note, rec)

    return [
        ImageContent(
            type="image", data=base64.b64encode(encoded.data).decode(), mime_type="image/gif"
        ),
        TextContent(type="text", text="\n".join(notes)),
    ]


async def _start_recording(
    instance: str | int | None,
    ref: str | None,
    fps: float,
    max_seconds: float,
    max_width: int,
    sel: JsonObject,
    expand: str,
    index: int,
) -> tuple[str, ProbeClient, RecordStartReply, str]:
    instance_id, client = await _target(instance)
    note = ""

    if not ref and (
        sel["describe"] or sel["window_title"] or sel["class_name"] or sel["object_name"]
    ):
        found = await _call_typed(
            client, FindTargetReply, "find_target", {**sel, "expand": expand, "index": index}
        )
        ref = found["ref"]
        note = found.get("note", "")

    started = await _call_typed(
        client,
        RecordStartReply,
        "record_start",
        {"ref": ref, "fps": fps, "max_seconds": max_seconds, "max_width": max_width}
        if ref
        else {"fps": fps, "max_seconds": max_seconds, "max_width": max_width},
    )

    return instance_id, client, started, note


async def _record_gif(
    duration: float = 3.0,
    fps: float = 10.0,
    ref: str | None = None,
    describe: str = "",
    window_title: str = "",
    class_name: str = "",
    object_name: str = "",
    search_fields: list[str] | None = None,
    expand: _ExpandMode = "auto",
    index: int = 0,
    min_score: float = 0.5,
    max_width: int = GIF_MAX_WIDTH,
    instance: str | int | None = None,
) -> _ContentBlocks:
    """Record for `duration` seconds and return the GIF (see qt_record)."""
    if not 0 < duration <= 30:
        raise ToolError("duration must be between 0 and 30 seconds (use action='start' for more)")

    sel = _selector_params(
        describe, window_title, class_name, object_name, search_fields, min_score
    )
    _, client, started, note = await _start_recording(
        instance, ref, fps, duration + 2.0, max_width, sel, expand, index
    )
    rid = started["recording_id"]

    try:
        await asyncio.sleep(duration)
    finally:
        # Always stop the probe-side timer, even if this call was cancelled.
        rec = await asyncio.shield(
            _call_typed(client, RecordStopReply, "record_stop", {"recording_id": rid})
        )

    return _gif_result(rec, note)


async def _record_start(
    fps: float = 10.0,
    max_seconds: float = 30.0,
    ref: str | None = None,
    describe: str = "",
    window_title: str = "",
    class_name: str = "",
    object_name: str = "",
    search_fields: list[str] | None = None,
    expand: _ExpandMode = "auto",
    index: int = 0,
    min_score: float = 0.5,
    max_width: int = GIF_MAX_WIDTH,
    instance: str | int | None = None,
) -> str:
    """Start a background recording and return its id (see qt_record)."""
    sel = _selector_params(
        describe, window_title, class_name, object_name, search_fields, min_score
    )
    instance_id, _, started, note = await _start_recording(
        instance, ref, fps, max_seconds, max_width, sel, expand, index
    )
    rid = f"{instance_id}:{started['recording_id']}"

    return f"recording_id={rid}" + (f"\n{note}" if note else "")


async def _record_stop(recording_id: str) -> _ContentBlocks:
    """Stop a recording by id and return the GIF (see qt_record)."""
    instance_id, sep, probe_rid = recording_id.rpartition(":")

    if not sep or not instance_id or not probe_rid:
        raise ToolError(
            "recording_id must look like '<instance>:<id>' as returned by qt_record(action='start')"
        )

    client = await _ensure_connected(instance_id)

    return _gif_result(
        await _call_typed(client, RecordStopReply, "record_stop", {"recording_id": probe_rid})
    )


@qt_tool(group="evidence", read_only=True, needs_window=True)
async def qt_record(
    action: _RecordAction = "gif",
    duration: float = 3.0,
    fps: float = 10.0,
    max_seconds: float = 30.0,
    recording_id: str | None = None,
    ref: str | None = None,
    describe: str = "",
    window_title: str = "",
    class_name: str = "",
    object_name: str = "",
    search_fields: list[str] | None = None,
    expand: _ExpandMode = "auto",
    index: int = 0,
    min_score: float = 0.5,
    max_width: int = GIF_MAX_WIDTH,
    instance: str | int | None = None,
) -> _ContentBlocks:
    """Record an animated GIF of a window or widget while you drive the app.

    gif records for `duration` seconds (at most 30) and returns the GIF; the app keeps
    running, so interact with it from a parallel call or use start/stop for that. start
    begins a background recording and returns a recording_id, which names the app; stop takes
    that id and returns the GIF. A started recording stops by itself after `max_seconds`.
    Pick the target like qt_screenshot: by ref, by description, or leave it out for the
    active window. Use qt_screenshot for a single frame, qt_trace to save stills on disk.

    Args:
        action: gif (record for `duration`, then return), start (record in the background) or
            stop (end a recording and return it).
        duration: Seconds to record (action=gif; at most 30).
        fps: Frames per second (gif, start).
        max_seconds: A started recording stops by itself after this many seconds (start).
        recording_id: Id returned by start (stop). It includes the app, so `instance` is not
            needed.
        ref: Widget ref to capture.
        describe: Pick the target by description, as in qt_find_widget.
        window_title: Fuzzy match on the top-level window title.
        class_name: Qt class of the target; subclasses match.
        object_name: objectName of the target; * and ? wildcards.
        search_fields: Limit `describe` to these fields (as in qt_find_widget).
        expand: auto captures the field a matched label belongs to; the others pick the widget
            itself, its parent, its buddy or its window.
        index: Which ranked match to use (0 = best).
        min_score: Minimum fuzzy score 0-1.
        max_width: Downscale frames wider than this.
        instance: Target app: id, pid, name or window-title words.
    """
    if action == "stop":
        if not recording_id:
            raise ToolError("recording_id is required for action='stop'")

        return await _record_stop(recording_id)

    if action == "start":
        text = await _record_start(
            fps, max_seconds, ref, describe, window_title, class_name, object_name,
            search_fields, expand, index, min_score, max_width, instance,
        )  # fmt: skip

        return [TextContent(type="text", text=text)]

    return await _record_gif(
        duration, fps, ref, describe, window_title, class_name, object_name,
        search_fields, expand, index, min_score, max_width, instance,
    )  # fmt: skip


# --- Search across every running app ---


@qt_tool(group="core", read_only=True)
async def qt_find_anywhere(
    describe: str = "",
    window_title: str = "",
    class_name: str = "",
    object_name: str = "",
    search_fields: list[str] | None = None,
    min_score: float = 0.5,
    visible_only: bool = True,
    max_results: int = 10,
) -> str:
    """Find a widget by description across every running Qt app at once.

    Use it when you do not know which app has the widget. Each hit names its instance; pass that
    as `instance`, with the ref, to qt_screenshot, qt_mouse and the other tools. It searches
    like qt_find_widget (fuzzy `describe` and `window_title`, or class and object name) but
    takes no `instance` because it covers all apps. Use qt_find_widget when the app is known: it
    also supports spatial relations (`relation`, `to`).

    Args:
        describe: Pick the target by description, as in qt_find_widget.
        window_title: Fuzzy match on the top-level window title.
        class_name: Qt class of the target; subclasses match.
        object_name: objectName of the target; * and ? wildcards.
        search_fields: Limit `describe` to these fields (as in qt_find_widget).
        min_score: Minimum fuzzy score 0-1.
        visible_only: Only visible widgets.
        max_results: Most hits to return across all apps.
    """
    live = await instance_manager.live()

    if not live:
        raise ToolError("No running Qt app with the qtpy-mcp probe was found.")

    sel = _selector_params(
        describe, window_title, class_name, object_name, search_fields, min_score, visible_only
    )
    sel["max_results"] = max_results

    async def one(info_id: str) -> tuple[str, FindReply | str]:
        try:
            client = await instance_manager.client(info_id)

            return info_id, await asyncio.wait_for(
                _call_typed(client, FindReply, "find_semantic", sel), timeout=15
            )
        except (ToolError, TimeoutError) as exc:
            return info_id, str(exc)

    results = await asyncio.gather(*(one(i.id) for i in live))
    blocks = []
    total = 0

    for info_id, res in results:
        if isinstance(res, str):
            blocks.append(f"{info_id}: unreachable ({res})")

            continue

        total += int(res.get("count", 0))

        if res.get("widgets"):
            blocks.append(_format_widgets(res, header=f"{info_id}: {res['count']} match(es)"))

    if not blocks or total == 0:
        return f"No widgets matched in any of {len(live)} running app(s)."

    return "\n".join(blocks)


def _widget_detail_lines(result: WidgetDetailsReply) -> list[str]:
    """Format widget details as text lines."""
    lines = [f"Class: {result.get('class', '?')}"]

    if result.get("objectName"):
        lines.append(f"Name: {result['objectName']}")

    if "geometry" in result:
        g = result["geometry"]
        lines.append(f"Geometry: {g['x']},{g['y']} {g['width']}x{g['height']}")

    lines.append(f"Visible: {result.get('visible', '?')}")
    lines.append(f"Enabled: {result.get('enabled', '?')}")

    if "size_hint" in result:
        lines.append(f"Size hint: {result['size_hint'][0]}x{result['size_hint'][1]}")

    if "min_size_hint" in result:
        lines.append(f"Min size hint: {result['min_size_hint'][0]}x{result['min_size_hint'][1]}")

    if "size_policy" in result:
        lines.append(f"Size policy: {result['size_policy']}")

    if "layout" in result:
        lines.append(f"Layout: {result['layout']}")

    if "margins" in result:
        m = result["margins"]
        lines.append(f"Margins: left={m[0]} top={m[1]} right={m[2]} bottom={m[3]}")

    return lines


@qt_tool(group="core", read_only=True)
async def qt_widget_details(ref: str, instance: str | int | None = None) -> str:
    """Get the full detail of one widget: Qt properties, geometry, size hints, layout, parent chain.

    Read-only. For a whole tree use qt_object_tree or qt_snapshot, for neighbours and layout use
    qt_neighbors or qt_describe_layout, and for only the text use qt_get_text.

    Args:
        ref: Widget ref from qt_snapshot (e.g., 'w5').
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    result = await _call_typed(client, WidgetDetailsReply, "widget_details", {"ref": ref})
    lines = _widget_detail_lines(result)

    if result.get("parent_chain"):
        lines.append(f"Parent chain: {' > '.join(result['parent_chain'])}")

    if result.get("properties"):
        lines.append("\nProperties:")

        for k, v in result["properties"].items():
            lines.append(f"  {k}: {v}")

    if result.get("items"):
        lines.append(f"\nTree items ({len(result['items'])}):")

        for item in result["items"]:
            indent = "  " * (item.get("depth", 0) + 1)
            lines.append(f"{indent}{item['text']} [ref={item['ref']}]")

    return "\n".join(lines)


# --- Interaction ---


@qt_tool(group="input", needs_window=True)
async def qt_click(
    ref: str,
    button: _MouseButton = "left",
    modifiers: list[str] | None = None,
    position: list[int] | None = None,
    instance: str | int | None = None,
) -> str:
    """Click a widget or Qt Quick item once with a synthesized Qt mouse press and release.

    This is the plain form of qt_mouse; use qt_mouse for anything more: double or triple clicks,
    hover, press and release in separate calls, context menus, item-view rows, tabs<os>, or real OS
    input (input_mode='os')</os>. The call first waits (up to the server's wait timeout) until the
    target is visible, enabled and still, and a timeout error includes a screenshot. Fails when
    the ref is unknown or not clickable. Returns "Clicked." once the events were delivered, not
    whether the app reacted: check with qt_expect or qt_get_text.

    Args:
        ref: Widget ref from qt_snapshot.
        button: Mouse button.
        modifiers: Keyboard modifiers - 'shift', 'ctrl', 'alt', 'meta'.
        position: [x, y] relative to widget top-left. Default: center.
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    params: JsonObject = {"ref": ref, "button": button}

    if modifiers:
        params["modifiers"] = modifiers

    if position:
        params["position"] = position

    await client.call("click", params)

    return "Clicked."


@qt_tool(group="input", needs_window=True)
async def qt_type(
    ref: str,
    text: str,
    clear_first: bool = False,
    use_clipboard: bool = False,
    instance: str | int | None = None,
) -> str:
    """Type text into a widget, key by key or by pasting.

    The simple text entry: use qt_keys for chords, key sequences, holding keys, Unicode through
    the input method or real OS key events. ${secret:NAME} in `text` is replaced from the
    server's --secrets file and never shown in results. The call waits (up to the server's wait
    timeout) for the target to be visible and enabled. Typing sends key events, so shortcuts and
    input filters fire; multi-line text into consoles should use use_clipboard. Returns "Typed."
    without checking the result: read it back with qt_get_text.

    Args:
        ref: Widget ref.
        text: Text to type. ${secret:NAME} is replaced by a secret from the server's --secrets
            file; the value is never shown in results.
        clear_first: Select all and delete first.
        use_clipboard: Paste with Ctrl+V instead of key events. Use for multi-line text in
            consoles, where a typed newline would submit the line.
        instance: Target app: id, pid, name or window-title words.
    """
    typed = _expand_secrets(text)
    client = await _ensure_connected(instance)
    await client.call(
        "type_text",
        {"ref": ref, "text": typed, "clear_first": clear_first, "use_clipboard": use_clipboard},
    )

    return "Typed."


@qt_tool(group="input", idempotent=True)
async def qt_set_property(
    ref: str, property_name: str, value: str | int | float | bool, instance: str | int | None = None
) -> str:
    """Set a Qt property (text, enabled, checked, value, ...) on a widget by name.

    The property is changed directly, with no mouse or key events, so the app only reacts
    through its property-change signals. The value type must match the property. To act like a
    user use qt_mouse or qt_keys; for combo boxes, spin boxes and sliders, qt_set_value. List a
    widget's properties with qt_widget_details.

    Args:
        ref: Widget ref from qt_snapshot.
        property_name: Qt property name.
        value: New value for the property.
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    result = await client.call(
        "set_property", {"ref": ref, "property_name": property_name, "value": value}
    )
    old_value = result.get("old_value", "?")

    if not result.get("ok", True):
        return (
            f"Set {property_name} as a dynamic property: the object declares no property of that "
            f"name (a typo changes nothing visible; see qt_widget_details). Old value: {old_value}"
        )

    return f"Set {property_name}. Old value: {old_value}"


@qt_tool(group="input")
async def qt_invoke_slot(
    ref: str,
    method_name: str,
    args: list[_SlotArg] | None = None,
    instance: str | int | None = None,
) -> str:
    """Call a slot, signal or Q_INVOKABLE method on a QObject, optionally with arguments.

    Use it for logic that has no UI control. It runs app code on the GUI thread and can change
    state. Returns the method's return value as JSON when it has one. To set a property use
    qt_set_property; to emit a signal for connected slots, qt_emit_signal (opt-in group: app);
    for QML members, qt_qml_property.

    Args:
        ref: Object ref from qt_snapshot.
        method_name: Name from the Qt meta-object, not a Python attribute.
        args: JSON values; supported types are int, double, bool, QString, QStringList,
            QVariantList, QVariantMap, QVariant. A wrong type is an error.
        instance: Target app: id, pid, name or window-title words.

    Returns the method's return value as JSON when it has one.
    """
    client = await _ensure_connected(instance)
    params: JsonObject = {"ref": ref, "method_name": method_name}

    if args:
        params["args"] = args

    result = await _call_typed(client, InvokeResult, "invoke_slot", params)

    if not result.get("ok", False):
        return f"Invoked {method_name}: failed"

    if result.get("result_type", "void") == "void":
        return f"Invoked {method_name}: success"

    note = " (not exact JSON: this is a repr)" if result.get("lossy") else ""

    return (
        f"Invoked {method_name}: success. Returned {result.get('result_type')}{note}: "
        f"{json.dumps(result.get('result'))}"
    )


# --- Code evaluation: equivalent to code execution. Group "eval", off by default. ---


@qt_tool(group="eval", destructive=True)
async def qt_eval(
    code: str,
    ref: str | None = None,
    timeout_ms: int = _DEFAULT_EVAL_TIMEOUT_MS,
    max_output_chars: int = _DEFAULT_EVAL_OUTPUT_CHARS,
    instance: str | int | None = None,
) -> str:
    """Last resort: run Python inside the app on its GUI thread.

    It is for things no other tool can do (private attributes, app-specific objects). THIS IS
    ARBITRARY CODE EXECUTION.

    Needs `--capabilities +eval` on the server and `QTPY_MCP_ALLOW_EVAL=1` in the app.
    In scope: `widget` (the object `ref` names, else None), `app`, `Qt`, `QtCore`, `QtGui`,
    `QtWidgets`. An expression returns its value; statements return the variable `result`.
    Prefer a dedicated tool (qt_get_text, qt_set_property, qt_invoke_slot) when one fits.

    Args:
        code: An expression, or statements that set `result`. print() output is returned.
        ref: Object ref to expose as `widget`.
        timeout_ms: The code is interrupted after this long (blocking C/Qt calls excepted).
        max_output_chars: Cut printed output, the value and tracebacks to this size.
        instance: Target app: id, pid, name or window-title words.
    """
    if not capabilities.current_config().allows("eval", read_only=False):
        raise ToolError(
            "qt_eval is disabled: enable the 'eval' capability group (--capabilities +eval) and "
            "set QTPY_MCP_ALLOW_EVAL=1 in the app"
        )

    client = await _ensure_connected(instance)
    params: JsonObject = {
        "code": code,
        "timeout_ms": timeout_ms,
        "max_output_chars": max_output_chars,
    }

    if ref:
        params["ref"] = ref

    result = await client.call("eval", params)
    lines: list[str] = []

    if result.get("output"):
        lines.append(f"Output:\n{result['output']}")

    if result.get("error"):
        lines.append(str(result["error"]))

        raise ToolError("\n".join(lines))

    lines.append(f"Value: {result.get('value_repr', '')}")

    if result.get("truncated"):
        lines.append("(truncated to max_output_chars)")

    return "\n".join(lines)


@qt_tool(group="core", read_only=True)
async def qt_get_text(ref: str, instance: str | int | None = None) -> str:
    """Read the text of one widget: its length, line count and read-only flag, plus the text.

    Works with QPlainTextEdit, QTextEdit, QLineEdit, QLabel, QComboBox, Qt Quick text items and
    any widget with a text() or toPlainText() method. Read-only. To assert a text, use qt_expect;
    for every property of the widget use qt_widget_details.

    Args:
        ref: Widget ref from qt_snapshot (e.g., 'w5').
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    result = await _call_typed(client, GetTextReply, "get_text", {"ref": ref})
    text = result["text"]
    length = result["length"]
    line_count = result.get("line_count", "?")
    read_only = result.get("read_only")

    header = f"Text ({length} chars, {line_count} lines)"

    if read_only:
        header += " [read-only]"

    if length > _MAX_TEXT_PREVIEW_CHARS:
        display_text = (
            text[:_MAX_TEXT_PREVIEW_CHARS]
            + f"\n\n... ({length - _MAX_TEXT_PREVIEW_CHARS} more chars)"
        )
    else:
        display_text = text

    return f"{header}\n\n{display_text}"


@qt_tool(group="input", needs_window=True)
async def qt_trigger_action(
    ref: str,
    action_text: str | None = None,
    action_index: int | None = None,
    instance: str | int | None = None,
) -> str:
    """Trigger one action, by text or index, of any widget that has actions.

    That includes a QMenu, QMenuBar or QToolBar.

    Give exactly one of action_text and action_index; the index counts in the order
    qt_menu_items shows. This runs the action's handler directly, without mouse events, and can
    open dialogs or change state (see qt_active_popup, qt_dialog). For a menu path such as 'File
    > Export > PNG' use qt_menu, which walks the menu bar; for a context menu use
    qt_mouse(action='context_menu', choose=...). Returns the text of the action it triggered.

    Args:
        ref: A QMenu, QMenuBar, QToolBar or any widget with actions.
        action_text: Display text; ampersands ignored.
        action_index: 0-based, in qt_menu_items order.
        instance: Target app: id, pid, name or window-title words.
    """
    # Zero, False and empty values differ from None here.
    if (action_text is None) == (action_index is None):  # colint: ignore[API-006]
        raise ToolError("Provide exactly one of action_text or action_index")

    client = await _ensure_connected(instance)
    params: JsonObject = {"ref": ref}

    # An empty string is a value of its own here, not the same as None.
    if action_text is not None:  # colint: ignore[API-006]
        params["action_text"] = action_text

    # Zero is a valid value here, not the same as None.
    if action_index is not None:  # colint: ignore[API-006]
        params["action_index"] = action_index

    result = await _call_typed(client, TriggerActionReply, "trigger_action", params)

    return f"Triggered: {result.get('action_text', '?')}"


@qt_tool(group="core", read_only=True)
async def qt_wait_for(
    condition: _WaitForCondition,
    timeout_ms: int | None = None,
    object_name: str | None = None,
    ref: str | None = None,
    property_name: str | None = None,
    value: str | int | float | bool | None = None,
    instance: str | int | None = None,
) -> str:
    """Block until a widget is visible, a property has a value, or a window opens or closes.

    Polls the app's event loop until the condition holds, then returns "Condition met after Nms."
    On timeout it fails with an error (it does not return a negative result). For dialogs,
    animations, signals or an idle event loop use qt_wait_until; for a one-shot check without
    waiting use qt_expect.

    Args:
        condition: widget_visible needs object_name; property_equals needs ref, property_name
            and value; window_count_changed waits for a window to open or close.
        timeout_ms: Maximum wait (default: the server's configured wait timeout).
        object_name: objectName to wait for (condition=widget_visible).
        ref: Widget, property and expected value
            (condition=property_equals).
        property_name: Widget, property and expected value
            (condition=property_equals).
        value: Widget, property and expected value
            (condition=property_equals).
        instance: Target app: id, pid, name or window-title words.
    """
    settings = config.current()
    wait_ms = settings.wait_timeout_ms if timeout_ms is None else timeout_ms
    client = await _ensure_connected(instance)
    params: JsonObject = {"condition": condition, "timeout_ms": wait_ms}

    if object_name:
        params["object_name"] = object_name

    if ref:
        params["ref"] = ref

    if property_name:
        params["property_name"] = property_name

    # An empty string is a value of its own here, not the same as None.
    if value is not None:  # colint: ignore[API-006]
        params["value"] = value

    result = await client.call(
        "wait_for", params, timeout=max(settings.action_timeout, wait_ms / 1000 + 5)
    )
    elapsed = result.get("elapsed_ms", 0)

    return f"Condition met after {elapsed}ms."


def _expand_step(step: JsonObject) -> JsonObject:
    """Resolve ``${secret:NAME}`` in the text of a ``type_text`` step."""
    params = step.get("params")

    if step.get("method") != "type_text" or not isinstance(params, dict):
        return step

    text = params.get("text")

    if not isinstance(text, str):
        return step

    return {**step, "params": {**params, "text": _expand_secrets(text)}}


def _check_batch_steps(steps: list[dict[str, object]]) -> None:
    """Reject batch steps that the server's settings do not allow."""
    for i, step in enumerate(steps):
        refusal = capabilities.batch_step_error(str(step.get("method", "")))

        if refusal:
            raise ToolError(f"step {i}: {refusal}")

        params = step.get("params")

        if isinstance(params, dict):
            os_refusal = os_input.check_batch_step(str(step.get("method", "")), params)

            if os_refusal:
                raise os_input.OsInputDisabledError(f"step {i}: {os_refusal}")


def _batch_result_lines(
    header: str, results: list[BatchResult], steps: list[dict[str, object]]
) -> list[str]:
    """Format the result of each batch step."""
    lines = [header]

    for i, r in enumerate(results):
        method = steps[i].get("method", "?") if i < len(steps) else "?"

        if not r.get("ok"):
            lines.append(f"  [{i}] {method}: ERROR — {r.get('error', '?')}")

            continue

        res = r.get("result", {})

        if not isinstance(res, dict):
            lines.append(f"  [{i}] {method}: OK")

            continue

        # Format result compactly, inlining useful content
        if "tree" in res:
            tree_lines = res["tree"].splitlines()
            lines.append(
                f"  [{i}] {method}: {res.get('widget_count', '?')} widgets "
                f"(gen {res.get('generation', '?')})"
            )

            for tl in tree_lines[:40]:  # cap inline tree at 40 lines
                lines.append(f"    {tl}")

            if len(tree_lines) > 40:
                lines.append(f"    ... ({len(tree_lines) - 40} more lines)")
        elif "widgets" in res:
            lines.append(f"  [{i}] {method}: {res.get('count', 0)} widget(s) found")

            for w in res.get("widgets", []):
                name = f' "{w["objectName"]}"' if w.get("objectName") else ""
                lines.append(f"    - {w['class']}{name} [ref={w['ref']}]")
        elif "text" in res:
            preview = res["text"][:200].replace("\n", "\\n")
            lines.append(
                f"  [{i}] {method}: {res.get('length', '?')} chars — {preview}"
                + ("..." if res.get("length", 0) > 200 else "")
            )
        elif "width" in res and "height" in res and "image" in res:
            # Screenshot: return size only, not the base64 blob
            lines.append(f"  [{i}] {method}: screenshot {res['width']}x{res['height']}")
        elif "waited_ms" in res:
            lines.append(f"  [{i}] {method}: waited {res['waited_ms']}ms")
        elif "ok" in res:
            lines.append(f"  [{i}] {method}: {'OK' if res['ok'] else 'FAIL'}")
        else:
            summary = ", ".join(f"{k}={v!r}" for k, v in list(res.items())[:4])
            lines.append(f"  [{i}] {method}: {summary}")

    return lines


@qt_tool(group="core", read_only=True, mutates=True)
async def qt_batch(steps: list[dict[str, object]], instance: str | int | None = None) -> str:
    """Run several operations in one round trip. Stops at the first error.

    Each step: {"method": str, "params": dict (optional), "wait_ms": int (optional)}.
    Methods: click, type_text, key_press, set_property, invoke_slot, get_text,
    trigger_action, wait_for, snapshot, find_widget, screenshot (size only), and "wait"
    with {"ms": N}. Refs must already be known: steps cannot use earlier results.
    Steps whose capability group is disabled are refused.

    Example: [{"method": "click", "params": {"ref": "w5"}},
              {"method": "get_text", "params": {"ref": "w12"}}]

    Args:
        steps: Operations to run in order, each {"method", "params", "wait_ms"}.
        instance: Target app: id, pid, name or window-title words.
    """
    _check_batch_steps(steps)

    expanded = [_expand_step(as_json_object(step)) for step in steps]
    client = await _ensure_connected(instance)
    result = await _call_typed(client, BatchReply, "batch", {"steps": expanded})

    results = result.get("results", [])
    completed = result.get("completed", 0)
    failed_at = result.get("failed_at")
    total = len(steps)

    header = f"Batch: {completed}/{total} steps completed"

    if failed_at is not None:
        header += f", failed at step {failed_at}"

    lines = _batch_result_lines(header, results, steps)

    return "\n".join(lines)


# --- Application State ---


@qt_tool(group="core", read_only=True)
async def qt_list_windows(skip_hidden: bool = True, instance: str | int | None = None) -> str:
    """List the app's top-level windows with class, title, ref and size.

    Hidden windows are left out unless skip_hidden=false, and then they are marked [hidden]. Use
    it to find a window ref for qt_screenshot, qt_describe_layout or qt_window (opt-in group:
    window). To list the
    running apps use qt_list_instances; for every widget, qt_snapshot.

    Args:
        skip_hidden: Leave out hidden windows (default); false lists them too.
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    params: JsonObject = {}

    if skip_hidden:
        params["skip_hidden"] = skip_hidden

    result = await _call_typed(client, ListWindowsReply, "list_windows", params)
    lines = []

    for w in result.get("windows", []):
        vis = "" if w.get("visible") else " [hidden]"
        label = w.get("title") or w.get("objectName", "")
        ref = f" [ref={w['ref']}]" if w.get("ref") else ""
        lines.append(f'- {w["class"]} "{label}"{ref} {w["size"]}{vis}')

    return "\n".join(lines) or "(no windows)"


@qt_tool(group="core", read_only=True)
async def qt_object_tree(
    root_ref: str | None = None,
    max_depth: int = _DEFAULT_SNAPSHOT_DEPTH,
    instance: str | int | None = None,
) -> str:
    """Get the QObject parent/child tree, including objects that are not widgets.

    Those are the ones qt_snapshot leaves out (timers, models, layouts, actions).

    Use it to debug ownership and lifetime, or to find a QObject by its place in the hierarchy.
    For the visible widget tree with interaction refs use qt_snapshot; for Qt Quick items,
    qt_qml.

    Args:
        root_ref: Starting ref. Defaults to QApplication root.
        max_depth: Maximum traversal depth.
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    params: JsonObject = {"max_depth": max_depth}

    if root_ref:
        params["root_ref"] = root_ref

    result = await _call_typed(client, ObjectTreeReply, "object_tree", params)
    count = result.get("count", 0)
    tree = result.get("tree", "")

    return f"Objects: {count}\n\n{tree}"


@qt_tool(group="core", read_only=True)
async def qt_active_popup(instance: str | int | None = None) -> str:
    """Report whether a popup (an open menu, combo list) or a modal dialog is open.

    The reply gives its class, name and size.

    Check it after a click that may open a menu or dialog, or when input seems ignored because a
    modal window holds focus. Returns "No active popup or modal." when there is none. To work
    with a dialog use qt_dialog; with an open menu, qt_menu or qt_mouse(action='context_menu',
    choose=...); to wait for one to appear, qt_wait_until.
    """
    client = await _ensure_connected(instance)
    result = await _call_typed(client, ActivePopupReply, "active_popup")
    parts = []
    p = result.get("popup")

    if p:
        parts.append(f'Popup: {p["class"]} "{p.get("objectName", "")}" {p["size"]}')

    m = result.get("modal")

    if m:
        parts.append(f'Modal: {m["class"]} "{m.get("objectName", "")}" {m["size"]}')

    return "\n".join(parts) or "No active popup or modal."


def _action_suffix(a: MenuEntry) -> str:
    """Format the disabled and checked flags of a menu action."""
    flags = []

    if not a.get("enabled", True):
        flags.append("disabled")

    if a.get("checked"):
        flags.append("checked")

    return f" [{', '.join(flags)}]" if flags else ""


@qt_tool(group="core", read_only=True)
async def qt_menu_items(ref: str, instance: str | int | None = None) -> str:
    """List the actions of a QMenu you hold a ref for.

    It reports text, separators, and whether each is disabled or checked.

    Use it to get the indexes and texts that qt_trigger_action takes. For a menu bar path such
    as 'File > Export' use qt_menu (list or trigger) instead, which needs no menu ref. Returns
    "(empty menu)" when there are no actions. Nothing is triggered or opened.

    Args:
        ref: Ref to a QMenu widget.
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    result = await _call_typed(client, MenuItemsReply, "menu_items", {"ref": ref})
    actions = result.get("actions", [])

    if not actions:
        return "(empty menu)"

    lines = [f"Menu actions ({len(actions)}):"]

    for a in actions:
        if a.get("separator"):
            lines.append("  ---")

            continue

        suffix = _action_suffix(a)
        lines.append(f"  - {a['text']}{suffix}")

    return "\n".join(lines)


# --- Diagnostics ---


@qt_tool(group="core", read_only=True)
async def qt_messages(
    level: _ConsoleLevel = "info",
    instance: str | int | None = None,
) -> str:
    """Return the Qt log messages the app printed recently, filtered by minimum level.

    These are qDebug, warnings, critical errors and QML errors.

    Use it after an action to see problems the UI does not show, such as failed connections or
    QML binding errors. The probe keeps a bounded buffer, so old messages drop out.
    level='debug' returns everything, 'info' (default) leaves out debug, 'warning' returns
    warnings and critical, 'critical' only critical.

    Args:
        level: Level of the console messages to return. Each level includes the messages of more
            severe levels. Defaults to "info".
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    result = await _call_typed(client, MessagesReply, "qt_messages", {"level": level})
    messages = result.get("messages", [])

    if not messages:
        return "(no Qt messages captured)"

    lines = [f"Qt messages ({len(messages)}):"]

    for m in messages:
        lines.append(f"  [{m['level'].upper()}] {m['message']}")

    return "\n".join(lines)


def _thread_summary_lines(result: ThreadCheckReply) -> list[str]:
    """Start the report with the GUI thread and each thread."""
    lines = [f"GUI thread: {result['gui_thread']}"]
    lines.append(f"\nThreads ({len(result['threads'])}):")

    for t in result["threads"]:
        lines.append(
            f"  - {t['name']} (id={t['id']}): "
            f"{t['object_count']} objects, {t['widget_count']} widgets"
        )

    return lines


def _thread_lines(result: ThreadCheckReply) -> list[str]:
    """Format the thread report as text lines."""
    lines = _thread_summary_lines(result)

    if result.get("warnings"):
        lines.append(f"\nWARNINGS ({len(result['warnings'])}):")

        for w in result["warnings"]:
            lines.append(f'  - {w["class"]} "{w["object_name"]}" on thread {w["thread_name"]}')
    else:
        lines.append("\nNo threading issues detected.")

    return lines


@qt_tool(group="core", read_only=True)
async def qt_thread_check(instance: str | int | None = None) -> str:
    """Check thread affinity of all QObjects to detect threading issues.

    Reports which threads own QObjects, flags QWidget subclasses on non-GUI
    threads (the #1 cause of GUI freezes), and lists QThread instances. Read-only. For Qt
    warnings and errors from the app use qt_messages; for a single object's signals,
    qt_signals.
    """
    client = await _ensure_connected(instance)
    result = await _call_typed(client, ThreadCheckReply, "thread_check", {})
    lines = _thread_lines(result)

    if result.get("qthreads"):
        lines.append(f"\nQThread instances ({len(result['qthreads'])}):")

        for q in result["qthreads"]:
            status = "running" if q["running"] else ("finished" if q["finished"] else "not started")
            lines.append(f"  - {q['object_name'] or '(unnamed)'}: {status}")

    return "\n".join(lines)


@qt_tool(group="core", read_only=True)
async def qt_signals(ref: str, instance: str | int | None = None) -> str:
    """Inspect signal connections on a QObject.

    For a given widget/object, enumerates all signals and reports which are
    connected and how many receivers each has. Useful for debugging "nothing
    happens when I click" problems. Read-only: it lists connections but does not record
    emissions (use qt_signal_spy for that, opt-in group: app).

    Args:
        ref: Widget ref from qt_snapshot (e.g., 'w5').
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    result = await _call_typed(client, SignalsReply, "signals", {"ref": ref})
    signals = result.get("signals", [])

    if not signals:
        return f"No signals found on {result.get('class', '?')}"

    lines = [f"Signals on {result.get('class', '?')} ({len(signals)}):"]

    for s in signals:
        known = s["connected"]
        connected = "unknown" if known is None else "connected" if known else "not connected"
        count = "?" if s["receiver_count"] is None else s["receiver_count"]
        lines.append(f"  - {s['signature']}: {connected} ({count} receivers)")

    return "\n".join(lines)


@qt_tool(group="core", read_only=True)
async def qt_layout_check(instance: str | int | None = None) -> str:
    """Detect layout problems in the visible widget tree at the window's current size.

    Scans every visible widget and reports, with refs and severity:
    - zero_size: visible widget with 0x0 geometry (collapsed)
    - no_layout: container with visible children but no layout manager
    - smaller_than_hint: widget smaller than its sizeHint (content likely clipped)
    - text_truncated: text wider than the widget
    - overlapping_siblings: sibling widgets with intersecting geometries

    Nothing is resized: use qt_resize_sweep (opt-in group: window) to check other window sizes.
    """
    client = await _ensure_connected(instance)
    result = await _call_typed(client, IssuesReply, "layout_check", {})
    issues = result.get("issues", [])
    scanned = result.get("scanned", 0)
    cut = (
        f"\nStopped early ({scanned} scanned): more issues or a larger scene than is listed here."
        if result.get("truncated")
        else ""
    )

    if not issues:
        return f"No layout issues detected ({scanned} widgets scanned).{cut}"

    lines = [f"Layout issues ({len(issues)}, {scanned} widgets scanned):"]

    for issue in issues:
        severity = issue["severity"].upper()
        lines.append(
            f"  [{severity}] {issue['type']}: {issue['widget_class']} "
            f'"{issue.get("object_name", "")}" [ref={issue["ref"]}] — {issue["detail"]}'
        )

    return "\n".join(lines) + cut


# --- QGraphicsScene ---


@qt_tool(group="core", read_only=True)
async def qt_scene_snapshot(ref: str, instance: str | int | None = None) -> str:
    """List every item of a QGraphicsScene.

    Each has its index, class, text, position, size, z value and visibility.

    Takes the ref of the QGraphicsView. Use the indexes with qt_graphics, which clicks or drags
    scene items. Returns "(empty scene)" when there are none. For ordinary widgets use
    qt_snapshot; for Qt Quick, qt_qml.

    Args:
        ref: Ref to a QGraphicsView widget.
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    result = await _call_typed(client, SceneSnapshotReply, "scene_snapshot", {"ref": ref})
    items = result.get("items", [])

    if not items:
        return "(empty scene)"

    lines = [f"Scene items ({len(items)}):"]

    for i, item in enumerate(items):
        pos = item.get("pos", [0, 0])
        bounds = item.get("bounds", [0, 0])
        vis = "" if item.get("visible", True) else " [hidden]"
        text = f' "{item["text"]}"' if "text" in item else ""
        lines.append(
            f"  [{i}] {item['class']}{text} pos=({pos[0]:.0f},{pos[1]:.0f}) "
            f"size=({bounds[0]:.0f}x{bounds[1]:.0f}) z={item.get('z', 0)}{vis}"
        )

    return "\n".join(lines)


# --- VTK/3D ---


@qt_tool(group="vtk", read_only=True)
async def qt_vtk_scene_info(ref: str, instance: str | int | None = None) -> str:
    """Describe the scene in a PyVista or VTK render widget.

    It reports camera position, focal point and view-up, background, window size, and each actor
    with its visibility, bounds, point and cell counts.

    Use it to check what is rendered without comparing pixels; use qt_vtk_screenshot to see it.
    Needs the optional `qtpy-mcp[vtk]` support; the ref must be a widget that wraps a VTK render
    window, and Qt Quick items are rejected. Experimental.

    Args:
        ref: Ref to a widget containing a VTK render window.
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    result = await client.call("vtk_scene_info", {"ref": ref})

    lines = []

    if result.get("camera"):
        cam = result["camera"]
        lines.append(f"Camera position: {cam.get('position')}")
        lines.append(f"Camera focal point: {cam.get('focal_point')}")
        lines.append(f"Camera view up: {cam.get('view_up')}")

    lines.append(f"Background: {result.get('background')}")
    lines.append(f"Window size: {result.get('size')}")

    actors = result.get("actors", [])
    lines.append(f"\nActors ({len(actors)}):")

    for a in actors:
        vis = "visible" if a.get("visibility") else "hidden"
        lines.append(f"  - {a.get('class', '?')} [{vis}] bounds={a.get('bounds')}")

        if "points" in a:
            lines.append(f"    data: {a['points']} points, {a['cells']} cells")

    return "\n".join(lines)


@qt_tool(group="vtk", read_only=True, needs_window=True)
async def qt_vtk_screenshot(ref: str, instance: str | int | None = None) -> _ContentBlocks:
    """Capture a PyVista or VTK render window to a PNG.

    Grabs the widget and, when that gives nothing, renders the VTK window itself, which is why
    it is more reliable than qt_screenshot for OpenGL render widgets; use qt_screenshot for
    ordinary widgets and Qt Quick items. The ref must be a widget that wraps a VTK render
    window. Returns the image and its size. Experimental.

    Args:
        ref: Ref to a widget containing a VTK render window.
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    result = await _call_typed(client, VtkScreenshotReply, "vtk_screenshot", {"ref": ref})

    return [
        ImageContent(type="image", data=result["image"], mime_type="image/png"),
        TextContent(type="text", text=f"Size: {result['width']}x{result['height']}"),
    ]


# --- Spatial understanding ---


@qt_tool(group="core", read_only=True)
async def qt_neighbors(
    ref: str, include_containers: bool = False, instance: str | int | None = None
) -> str:
    """Closest widget above, below, left and right of `ref`, with the gap in pixels.

    Prefers widgets that line up with `ref` (marked "(offset)" when they do not). Panels and
    other plain containers are skipped unless include_containers=True. Read-only. To filter
    by position across the whole window use qt_find_widget(relation=..., to=...); for the full
    layout qt_describe_layout.

    Args:
        ref: Widget ref.
        include_containers: Also report plain container panels as neighbours.
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    result = await _call_typed(
        client, NeighborsReply, "neighbors", {"ref": ref, "include_containers": include_containers}
    )
    ref_w = result["reference"]
    lines = [f"Neighbors of {ref_w['class']} [ref={ref_w['ref']}]:"]
    sides = {
        "above": result["above"],
        "below": result["below"],
        "left_of": result["left_of"],
        "right_of": result["right_of"],
    }

    for direction, w in sides.items():
        if w is None:
            lines.append(f"  {direction}: none")

            continue

        name = f' "{w["objectName"]}"' if w.get("objectName") else ""
        text = f' text="{w["text"]}"' if w.get("text") else ""
        offset = "" if w.get("aligned", True) else " (offset)"
        lines.append(
            f"  {direction}: {w['class']}{name}{text} [ref={w['ref']}] gap={w['gap']}px{offset}"
        )

    if result.get("truncated"):
        lines.append(_SCAN_CUT_NOTE)

    return "\n".join(lines)


@qt_tool(group="core", read_only=True)
async def qt_describe_layout(
    ref: str | None = None, window_title: str = "", instance: str | int | None = None
) -> str:
    """Text map of a window: widgets by row (top to bottom), columns, tab order, label buddies.

    Read the UI structure without a screenshot. Coordinates are relative to the window.
    `ref` is any widget in the window; otherwise `window_title` (substring) or the active
    window is used.

    Args:
        ref: Any widget in the window to map.
        window_title: Substring of the window title, used when no ref is given.
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    params: JsonObject = {"window_title": window_title}

    if ref:
        params["ref"] = ref

    result = await _call_typed(client, DescribeLayoutReply, "describe_layout", params)

    return str(result["text"])


@qt_tool(group="core", read_only=True)
async def qt_check_visible(ref: str, instance: str | int | None = None) -> str:
    """Is the widget really visible: not hidden, not clipped by a parent, not covered?

    Samples a grid of points and reports the visible, covered and clipped fractions plus
    the widgets on top of it (z_index is the sibling stacking position; higher is on top).
    Read-only. For geometry and the parent chain use qt_widget_details; for a picture,
    qt_screenshot; for overlap and clipping across a whole window, qt_layout_check.

    Args:
        ref: Widget ref.
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    r = await _call_typed(client, OcclusionReply, "occlusion", {"ref": ref})

    if not r.get("visible"):
        why = r.get("reason", "fully covered or clipped")

        return f"{r['class']} [ref={ref}] is NOT visible: {why}."

    state = "fully visible" if r.get("fully_visible") else "partly visible"
    lines = [
        f"{r['class']} [ref={ref}] is {state}: {r['visible_fraction']:.0%} visible, "
        f"{r['covered_fraction']:.0%} covered, {r['clipped_fraction']:.0%} clipped "
        f"(z_index {r['z_index']})."
    ]

    for o in r.get("occluders", []):
        lines.append(f"  covered by {o['class']} [ref={o['ref']}]")

    return "\n".join(lines)


# ------------------------------------------------------------------ input: mouse, drag, keys
def _input_summary(label: str, result: InputReply) -> str:
    """One readable line for an input tool result (details the agent may need, no noise)."""
    parts = [label]
    target = result.get("target")

    if isinstance(target, dict):
        name = target.get("object_name") or target.get("class", "?")
        parts.append(f"on {name} ({target.get('ref', '?')}) at {target.get('point')}")

    for key in ("method", "chose", "sizes", "keys", "typed", "scrolled", "value_after", "accepted"):
        if key in result:
            parts.append(f"{key}={result[key]}")

    if result.get("after") is not None:
        parts.append(f"scroll={result['after']}")

    if result.get("items"):
        parts.append(f"items={result['items']}")

    if result.get("pending"):
        parts.append(str(result.get("note", "pending")))

    if result.get("input_mode") == "os":
        parts.append("(real OS input)")

    return " ".join(parts)


def _optional(params: JsonObject, **values: JSON) -> JsonObject:
    """Add the given values to ``params`` unless they are None."""
    params.update({k: v for k, v in values.items() if v is not None})

    return params


@qt_tool(group="input", needs_window=True)
async def qt_mouse(
    ref: str,
    action: _MouseAction = "click",
    button: _MouseButton = "left",
    modifiers: list[str] | None = None,
    position: list[int] | None = None,
    row: int | None = None,
    text: str | None = None,
    tab: int | str | None = None,
    choose: str | None = None,
    input_mode: _InputMode = "qt",
    force: bool = False,
    instance: str | int | None = None,
) -> str:
    """Mouse action on a widget or QML item, item-view/ListView row, tab or point.

    QML refs: the event goes to the item's window at its scene position. The item must be
    actionable (visible, enabled, opaque, on screen, uncovered) or the call fails naming
    why; force=true skips the check.
    row/text target ListView/GridView/TableView delegates; tab targets a TabBar button.

    Args:
        ref: Widget or item ref.
        action: What to do. press and release can be split across calls (hold, then release).
        button: Mouse button.
        modifiers: shift, ctrl, alt, meta held during the action.
        position: [x, y] inside the widget. Default: center.
        row: Item-view row (top level) to target, scrolled into view first.
        text: Target the first item-view item containing this text, scrolled into view first.
        tab: Tab index or title to target (QTabBar / QTabWidget).
        choose: With action=context_menu, pick an entry by path, e.g. "Export > PNG". Without it
            the menu is left open (see qt_active_popup).
        input_mode: qt (default) sends synthesized Qt events; os moves the real cursor and
            clicks with real OS input (needs a real desktop, not offscreen).
        force: Skip the QML actionability check (visible, enabled, opaque, on screen,
            uncovered).
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    params = _optional(
        {"ref": ref, "action": action, "button": button},
        force=True if force else None,
        modifiers=modifiers,
        position=position,
        row=row,
        text=text,
        tab=tab,
        choose=choose,
        input_mode=os_input.resolve("qt_mouse", input_mode),
    )

    return _input_summary(action, await _call_typed(client, InputReply, "mouse", params))


@qt_tool(group="input", needs_window=True)
async def qt_scroll(
    ref: str,
    dy: int = 0,
    dx: int = 0,
    to: _ScrollTarget | None = None,
    into_view: bool = False,
    row: int | None = None,
    text: str | None = None,
    position: list[int] | None = None,
    modifiers: list[str] | None = None,
    input_mode: _InputMode = "qt",
    instance: str | int | None = None,
) -> str:
    """Scroll with the mouse wheel, jump to an end, or scroll something into view.

    Use it to move a scroll area or bring a child into view. To act on a list, table or tree
    row use qt_item_view; to set a slider or spin box value use qt_set_value.

    Args:
        ref: A scrollable widget (list, tree, text, scroll area) or a widget inside one. In QML
            also a PathView, SwipeView, Tumbler or ScrollBar: notches step its current index (or
            ScrollBar position), to= jumps to the first/last, row= to an index.
        dy: Wheel notches vertically; positive scrolls down, negative up.
        dx: Wheel notches horizontally; positive scrolls right.
        to: Jump to an end instead of using the wheel.
        into_view: Scroll the ref widget (inside a QScrollArea), or the row/text item of an item
            view, into the visible area.
        row: Item-view row or text to scroll to or wheel over.
        text: Item-view row or text to scroll to or wheel over.
        input_mode: "qt" (default) or "os" (real wheel events).
        position: [x, y] inside the widget where the wheel events go. Default: center.
        modifiers: Keys held during the scroll: shift, ctrl, alt, meta.
        instance: Target app: id, pid, name or window-title words.

    Returns the scroll position before and after (QML steppers: value_before/value_after), so
    you can tell whether it moved.
    """
    client = await _ensure_connected(instance)
    params = _optional(
        {"ref": ref, "dx": dx, "dy": dy, "into_view": into_view},
        to=to,
        row=row,
        text=text,
        position=position,
        modifiers=modifiers,
        input_mode=os_input.resolve("qt_scroll", input_mode),
    )

    return _input_summary("scrolled", await _call_typed(client, InputReply, "scroll", params))


@qt_tool(group="input", needs_window=True)
async def qt_drag(
    source: str | dict[str, object],
    target: str | dict[str, object] | None = None,
    delta: list[int] | None = None,
    kind: _DragKind = "drag",
    handle: int | None = None,
    steps: int = 10,
    mode: _DragMode = "auto",
    mime: dict[str, str] | None = None,
    drop_position: _DropPosition = "on",
    button: _MouseButton = "left",
    modifiers: list[str] | None = None,
    hold_ms: int = 0,
    input_mode: _InputMode = "qt",
    force: bool = False,
    instance: str | int | None = None,
) -> str:
    """Drag between points: drop, reorder, rubber band, splitter, dock.

    Use it for a pointer drag between two widgets or points. For a QGraphicsView item use
    qt_graphics; to drop data from outside the app (a file, text) onto a widget, qt_drop; for
    a single click or a context menu, qt_mouse.

    QML: a source that is a QQuickItem is dragged with real pointer events (Flickable flick,
    Slider handle, MouseArea/DragHandler); force=true skips the actionability check.

    Args:
        source: Widget ref, or {"ref", plus one of "position":[x,y] | "row":n | "text":"..." |
            "tab":n_or_title}. Use the item-view or tab form to grab one item.
        target: Same form as source (where to release). Or give delta instead.
        delta: [dx, dy] pixels from the source point (drag a handle or dock separator: use a
            source point on the separator and a delta).
        kind: drag drops or reorders lists, trees and tabs; rubber_band selects by dragging a
            box on a view; splitter pulls a QSplitter handle (source = the splitter, `handle` =
            which one, `delta` = how far).
        steps: Intermediate mouse moves, so drop targets highlight on the way.
        mode: auto uses mouse events and falls back to synthetic drag events carrying the
            source's MIME data; mouse never falls back; mime only drops, using `mime` as
            payload.
        drop_position: For row targets: before or after inserts between rows; on drops onto the
            row.
        hold_ms: Pause before releasing (to look at hover feedback).
        input_mode: "qt" (default) or "os": the real cursor performs the drag, so native QDrag
            works.
        handle: Which splitter handle to pull (kind=splitter); 1 is between the first two panes.
        mime: Payload as {mime type: text} (mode=mime).
        button: Mouse button held during the drag.
        modifiers: Keys held during the drag: shift, ctrl, alt, meta.
        force: Skip the QML actionability check.
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    params = _optional(
        {
            "source": as_json(source),
            "kind": kind,
            "steps": steps,
            "mode": mode,
            "drop_position": drop_position,
            "button": button,
            "hold_ms": hold_ms,
        },
        target=as_json(target),
        delta=delta,
        handle=handle,
        mime=mime,
        modifiers=modifiers,
        input_mode=os_input.resolve("qt_drag", input_mode),
        force=True if force else None,
    )

    return _input_summary(
        f"dragged ({kind})", await _call_typed(client, InputReply, "drag", params)
    )


@qt_tool(group="input", needs_window=True)
async def qt_drop(
    target: str | dict[str, object],
    files: list[str] | None = None,
    text: str | None = None,
    html: str | None = None,
    mime: dict[str, str] | None = None,
    action: _DropAction = "copy",
    drop_position: _DropPosition = "on",
    modifiers: list[str] | None = None,
    instance: str | int | None = None,
) -> str:
    """Drop data from outside the app onto a widget or Qt Quick item, like dragging a file in.

    Use qt_drag to move something that is already inside the app. Here there is no source
    widget: the app receives real drag-enter, drag-move and drop events carrying the payload.
    The widget under the point, or the nearest ancestor that accepts drops, handles them; a
    Qt Quick item is reached through its window's DropArea items.

    Args:
        target: Widget or item ref, or {"ref", plus one of "position":[x,y] | "row":n |
            "text":"..." | "tab":n_or_title} to drop on a row or tab.
        files: Local file paths to drop (must exist); delivered as file URLs.
        text: Plain text to drop.
        html: HTML to drop.
        mime: Extra payload as {mime type: text}, for example {"application/x-thing": "id=3"}.
        action: Drop action offered to the app.
        drop_position: For row targets: before or after inserts between rows; on drops onto the
            row.
        modifiers: Keys held during the drop: "ctrl", "shift", "alt".
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    params = _optional(
        {"target": as_json(target), "action": action, "drop_position": drop_position},
        files=files,
        text=text,
        html=html,
        mime=mime,
        modifiers=modifiers,
    )
    result = await _call_typed(client, InputReply, "drop", params)
    verdict = "accepted" if result.get("accepted") else "not accepted"
    note = f" ({result['note']})" if result.get("note") else ""

    return f"drop {verdict} by {result['target'].get('class', '?')}{note}: " + _json_text(result)


@qt_tool(group="input", needs_window=True)
async def qt_keys(
    keys: str | list[str] | None = None,
    ref: str | None = None,
    action: _KeyAction = "press",
    text: str | None = None,
    method: _TextMethod = "keys",
    clear_first: bool = False,
    delay_ms: int = 0,
    input_mode: _InputMode = "qt",
    instance: str | int | None = None,
) -> str:
    """Keyboard input: chords, key sequences, key down and up, Unicode text, clipboard paste.

    The general keyboard tool. A single key press is keys="Return"; typing is text="..."
    (qt_type is the simple form). Shortcuts and mnemonics fire for chords like "Ctrl+Shift+P".
    <os>input_mode='os' sends real OS key events to the focused window, which needs a real desktop
    and activates the target window first.</os> The call waits (up to the server's wait timeout) for
    the target to be visible and enabled. Returns a summary including the widget that has focus
    afterwards.

    Args:
        keys: One chord ("Ctrl+Shift+P", "Alt+F", "Return", "a") or a list sent in order (a key
            sequence: ["Ctrl+K", "Ctrl+C"]). Shortcuts and mnemonics fire.
        ref: Widget to focus and send to. Default: the focused widget.
        action: press is down then up; down holds (modifiers stay held); up releases.
        text: Text to enter; any Unicode ("héllo 日本語"). Combine with clear_first.
        method: keys sends per-character events; paste goes through the clipboard (restored
            afterwards; best for multi-line text); ime commits through the input method.
        clear_first: Select all and delete before typing.
        delay_ms: Pause between chords of a sequence.
        input_mode: "qt" (default) or "os" (real OS key events to the focused window).
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    params = _optional(
        {"action": action, "method": method, "clear_first": clear_first, "delay_ms": delay_ms},
        keys=keys,
        ref=ref,
        text=text,
        input_mode=os_input.resolve("qt_keys", input_mode),
    )
    result = await _call_typed(client, InputReply, "keys", params)
    focus = result.get("focus")
    suffix = f" focus={focus.get('class')}:{focus.get('object_name')}" if focus else ""

    return _input_summary("keys", result) + suffix


@qt_tool(group="input", needs_window=True)
async def qt_focus(
    action: _FocusAction = "get",
    ref: str | None = None,
    steps: int = 1,
    instance: str | int | None = None,
) -> str:
    """Read or move keyboard focus.

    get reports the focused widget; set focuses `ref`; next and prev press Tab or Shift+Tab
    `steps` times and list every widget reached, which shows the real tab order. Focus really
    moves, so a later qt_keys without a ref goes to the new widget. For tab-order problems see
    also qt_accessibility_audit (opt-in group: evidence).

    Args:
        action: get reports the focused widget; set focuses `ref`; next and prev press Tab or
            Shift+Tab `steps` times and list each widget reached.
        ref: Widget for action=set (or the start for next/prev when nothing is focused).
        steps: How many Tab presses for next/prev.
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    result = await _call_typed(
        client, InputReply, "focus", _optional({"action": action, "steps": steps}, ref=ref)
    )
    focus = result.get("focus")
    lines = [
        f"Focus: {focus['class']} name={focus['object_name']!r} ref={focus['ref']}"
        if focus
        else "Focus: none"
    ]

    for hop in result.get("path", []):
        lines.append(f"  -> {hop['class']} name={hop['object_name']!r} ref={hop['ref']}")

    if result.get("active_window"):
        lines.append(f"Active window: {result['active_window']}")

    host_window = result.get("host_window")

    if host_window:
        lines.append(f"Host window: {host_window['title']!r} handle={host_window['handle']}")

    if result.get("render_surface"):
        lines.append(f"Render surface: {result['render_surface']}")

    requested = result.get("requested")

    if requested and not focus:
        lines.append(
            f"Requested focus on {requested['class']} ref={requested['ref']}, but the host "
            "window is not active so Qt Quick has not confirmed it."
        )

    return "\n".join(lines)


# --- Windows and responsive layout ---


def _format_window(info: WindowInfo) -> str:
    return (
        f'Window "{info["title"]}" [ref={info["ref"]}] {info["width"]}x{info["height"]} '
        f"at ({info['x']}, {info['y']}), state: {', '.join(info['state'])}"
    )


@qt_tool(group="window", destructive=True)
async def qt_window(
    action: _WindowAction,
    ref: str | None = None,
    width: int | None = None,
    height: int | None = None,
    x: int | None = None,
    y: int | None = None,
    instance: str | int | None = None,
) -> str:
    """Read or change a top-level window's size, position or state, or close it.

    get reports title, ref, size, position and state. resize and move set them; maximize,
    minimize, restore and fullscreen change the window state. close asks the window to close
    like its close button and reports whether it did: a window can refuse (an unsaved-changes
    prompt, see qt_dialog) and then stays open. Use qt_resize_sweep to try several sizes,
    qt_dock for docks and toolbars, and qt_close to quit the whole app.

    Args:
        action: get reads geometry and state; close asks the window to close and reports whether
            it did.
        ref: The window, or any widget in it (default: the active window).
        width: New size in pixels (action=resize).
        height: New size in pixels (action=resize).
        x: New top-left position on screen (action=move).
        y: New top-left position on screen (action=move).
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    given = {"width": width, "height": height, "x": x, "y": y}
    params: JsonObject = {"action": action, "ref": ref}
    params.update({k: v for k, v in given.items() if v is not None})

    if action == "close":
        closed = await _call_typed(client, WindowClosedReply, "window_control", params)
        outcome = "closed" if closed["closed"] else "did not close (close was refused)"

        return f'Window "{closed["title"]}" {outcome}.'

    return _format_window(await _call_typed(client, WindowInfo, "window_control", params))


def _sweep_heading(point: ProbeResult) -> str:
    """Name the size, noting a forced minimum."""
    req, act = point["requested"], point["actual"]
    head = f"{req[0]}x{req[1]}"

    if point["constrained"]:
        head += f" (window minimum forced {act[0]}x{act[1]})"

    return head


def _sweep_heading_lines(point: ProbeResult) -> list[str]:
    """Format the heading for one window size."""
    head = _sweep_heading(point)

    return [f"{head}: {point['clipping']} clipping issue(s), {len(point['issues'])} total"]


def _sweep_point_lines(point: ProbeResult) -> list[str]:
    """Format the result for one window size."""
    lines = _sweep_heading_lines(point)

    for issue in point["issues"]:
        if issue["type"] == "overlapping_siblings":
            continue

        lines.append(
            f"  [{issue['severity'].upper()}] {issue['type']}: {issue['widget_class']} "
            f'"{issue.get("object_name", "")}" [ref={issue["ref"]}] - {issue["detail"]}'
        )

    return lines


@qt_tool(group="window", needs_window=True)
async def qt_resize_sweep(
    sizes: list[list[int]],
    ref: str | None = None,
    screenshots: bool = True,
    instance: str | int | None = None,
) -> _ContentBlocks:
    """Resize a window through a list of sizes and report layout problems at each one.

    Each size gets a line with its clipping issues (collapsed widgets, truncated text, widgets
    smaller than their size hint) and, by default, a screenshot. A size below the window's
    minimum is clamped and the report says so. The original size is restored afterwards when the
    window was in the normal state. At most 20 sizes. Use qt_find_min_size to search for the
    smallest clean size, and qt_layout_check to check the current size only.

    Args:
        sizes: [[width, height], ...] to try, at most 20.
        ref: Any widget in the window (default: the active window).
        screenshots: Attach a screenshot at each size.
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    result = await client.call(
        "resize_sweep", {"sizes": sizes, "ref": ref, "screenshot": screenshots}
    )
    content: _ContentBlocks = []

    for point in result["points"]:
        lines = _sweep_point_lines(point)

        content.append(TextContent(type="text", text="\n".join(lines)))
        shot = point.get("screenshot")

        if shot:
            content.append(ImageContent(type="image", data=shot["image"], mime_type="image/png"))

    return content


@qt_tool(group="window", needs_window=True)
async def qt_find_min_size(
    ref: str | None = None,
    start_width: int | None = None,
    start_height: int | None = None,
    instance: str | int | None = None,
) -> str:
    """Find the smallest window size at which the layout shows no new clipping.

    It shrinks the window from a start size.

    The window is resized while searching and put back afterwards (when it was in the normal
    state). Problems already present at the start size are ignored. Returns the minimum width
    and height, the start size and whether the result was verified; it cannot be when the window
    enforces a minimum size. To see the problems at sizes you choose, use qt_resize_sweep.

    Args:
        ref: Any widget in the window (default: the active window).
        start_width: Size to start shrinking from (default: the current size, at
            least 800x600).
        start_height: Size to start shrinking from (default: the current size, at
            least 800x600).
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    params: JsonObject = {"ref": ref}

    # Zero is a valid value here, not the same as None.
    if start_width is not None:  # colint: ignore[API-006]
        params["start_width"] = start_width

    # Zero is a valid value here, not the same as None.
    if start_height is not None:  # colint: ignore[API-006]
        params["start_height"] = start_height

    result = await _call_typed(client, MinSizeReply, "find_min_size", params)
    note = (
        "" if result["verified"] else " (could not be verified; the window may enforce a minimum)"
    )

    return (
        f"Smallest clean size: {result['min_width']}x{result['min_height']}{note}. "
        f"Started from {result['start'][0]}x{result['start'][1]}, "
        f"ignored {result['preexisting_issues']} pre-existing issue(s)."
    )


def _dock_item_lines(items: list[DockInfo | ToolbarInfo]) -> list[str]:
    """Format one line for each dock or toolbar."""
    lines = []

    for item in items:
        flags = "floating" if item["floating"] else item["area"]
        tabbed = item.get("tabbed_with")  # only docks have it
        tabs = f", tabbed with {tabbed}" if isinstance(tabbed, list) and tabbed else ""
        lines.append(
            f'{item["kind"]} "{item["title"] or item["object_name"]}" '
            f"[ref={item['ref']}]: {flags}{tabs}"
        )

    return lines


def _dock_lines(raw: JsonObject) -> list[str]:
    """Format the docks and toolbars in a dock reply."""
    if "items" in raw:
        items = as_shape(DockListing, raw, "dock_control")["items"]
    else:  # float, dock, tabify ...: the one dock or toolbar that changed
        items = [as_shape(ToolbarInfo, raw, "dock_control")]  # the keys docks and toolbars share

    return _dock_item_lines(items)


@qt_tool(group="window")
async def qt_dock(
    action: _DockAction,
    ref: str,
    area: _DockArea | None = None,
    other_ref: str | None = None,
    x: int | None = None,
    y: int | None = None,
    width: int | None = None,
    height: int | None = None,
    name: str = "default",
    state: str | None = None,
    instance: str | int | None = None,
) -> str:
    """List and rearrange the dock widgets and toolbars of a QMainWindow.

    Start with action=list to get their refs. float, dock, tab, move and resize change the
    layout like dragging would; save_state returns the whole dock layout as text and
    restore_state brings it back later (pass that text as `state`, or reuse `name` within the
    session). Returns the affected docks and toolbars with their area, floating state and tabbed
    neighbours. Not for top-level windows (qt_window) or tab and stacked containers
    (qt_container). Qt Quick has no QMainWindow docks, so QML refs are rejected.

    Args:
        action: list shows every dock and toolbar; tab stacks with `other_ref`; move needs a
            floating dock; save_state and restore_state keep the main window's dock layout under
            `name`.
        ref: Ref of the QDockWidget or QToolBar to act on.
        area: Dock area for action=dock, also for a toolbar.
        other_ref: The dock to share tabs with (action=tab).
        x: Screen position for action=move. The dock must be floating.
        y: Screen position for action=move. The dock must be floating.
        width: New size for action=resize; give one or both.
        height: New size for action=resize; give one or both.
        name: Name a layout is saved or restored under (save_state, restore_state).
        state: Layout text returned by save_state, to restore it later (restore_state).
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    given = {
        "area": area,
        "other_ref": other_ref,
        "x": x,
        "y": y,
        "width": width,
        "height": height,
        "state": state,
    }
    params: JsonObject = {"action": action, "ref": ref, "name": name}
    params.update({k: v for k, v in given.items() if v is not None})
    raw = as_json_object(await client.call("dock_control", params))

    if "state" in raw:
        saved = as_shape(DockStateReply, raw, "dock_control")

        return f'Saved layout "{saved["name"]}" ({saved["bytes"]} bytes). state={saved["state"]}'

    lines = _dock_lines(raw)

    return "\n".join(lines) or "No docks or toolbars."


@qt_tool(group="window")
async def qt_environment(
    font_family: str | None = None,
    font_size: float | None = None,
    palette: _PaletteName | None = None,
    direction: _TextDirection | None = None,
    locale: str | None = None,
    scale: float | None = None,
    reset: bool = False,
    instance: str | int | None = None,
) -> str:
    """Simulate a different user environment for the whole application.

    You can change the font, palette, layout direction, locale or use a larger font.

    Use it to see how the UI looks or lays out under a right-to-left language, another locale, a
    dark palette or bigger text. The change applies to every widget at once and stays until
    reset=True, which restores what the app had before the first change. Give any combination of
    settings. Returns the environment now in effect. Not a real DPI change: Qt reads
    QT_SCALE_FACTOR only at startup, so `scale` multiplies the font size.

    Args:
        font_family: Font family for the whole application.
        font_size: Font size in points.
        palette: light or dark.
        direction: ltr or rtl layout direction.
        locale: Locale name, e.g. de_DE, ar_SA, ja_JP.
        scale: Multiplies the font size (0.25 to 8). DPI is simulated this way because Qt reads
            QT_SCALE_FACTOR only at startup.
        reset: Restore the original font, palette, direction and locale; the other settings are
            ignored.
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    given = {
        "font_family": font_family,
        "font_size": font_size,
        "palette": palette,
        "direction": direction,
        "locale": locale,
        "scale": scale,
    }
    params: JsonObject = {key: value for key, value in given.items() if value is not None}
    method = "environment"

    if not params and not reset:
        method = "environment_state"
    else:
        params["reset"] = reset

    result = await client.call(method, params)
    modified = " (modified)" if result["modified"] else ""

    return (
        f"Environment: font {result['font_family']} {result['font_point_size']}pt, "
        f"direction {result['direction']}, locale {result['locale']}, "
        f"window lightness {result['window_lightness']}, "
        f"device pixel ratio {result['device_pixel_ratio']}{modified}"
    )


# --- Widget-specific actions ---


def _present(pairs: tuple[tuple[str, JSON], ...]) -> JsonObject:
    return {k: v for k, v in pairs if v is not None}


def _json_text(data: object) -> str:

    return json.dumps(data, indent=2, default=str)


@qt_tool(group="widgets", needs_window=True)
async def qt_set_value(
    ref: str,
    value: str | int | float | bool | list[int | float | None] | None = None,
    step: int | None = None,
    instance: str | int | None = None,
) -> str:
    """Set or step the value of a combo box, spin box, slider, dial, date/time edit or check box.

    Use it for the standard value widgets. For any other property use qt_set_property; to type
    text into an editor, qt_type; to read the value back, qt_expect or qt_get_text.

    Args:
        ref: Ref to the widget.
        value: Combo box: item text or index. Spin box/slider/dial: a number. Date/time
            edits: ISO text ('2024-05-01', '13:45:00', '2024-05-01T13:45:00'). Check box: bool.
            Qt Quick RangeSlider: [first, second] (null keeps that handle). Text field: the
            text; the reply's ok is false if a validator or limit changed it.
        step: Move relative to the current value by this many steps (negative = down)
            instead of setting an absolute value.
        instance: Target app: id, pid, name or window-title words.
    """
    # Zero, False and empty values differ from None here.
    if value is None and step is None:  # colint: ignore[API-006]
        raise ToolError("Provide value or step")

    client = await _ensure_connected(instance)
    params: JsonObject = {"ref": ref}

    # An empty string is a value of its own here, not the same as None.
    if value is not None:  # colint: ignore[API-006]
        params["value"] = value

    # Zero is a valid value here, not the same as None.
    if step is not None:  # colint: ignore[API-006]
        params["step"] = step

    r = await _call_typed(client, SetValueReply, "set_value", params)

    if "class" not in r:  # a Quick control reports its own fields (ok, value/current/checked)
        return _json_text(r)

    return f"{r['class']}: {r['old']!r} -> {r['new']!r}"


@qt_tool(group="widgets", needs_window=True)
async def qt_item_view(
    ref: str,
    action: _ItemViewAction = "read",
    text: str | None = None,
    texts: list[str] | None = None,
    row: int | None = None,
    path: list[int] | None = None,
    column: int | None = None,
    exact: bool = False,
    value: str | int | float | bool | None = None,
    mode: _SelectMode = "replace",
    order: _SortOrder = "asc",
    limit: int = 100,
    all: bool = False,
    instance: str | int | None = None,
) -> str:
    """Read, find, select, edit, sort, expand or collapse rows of a list, table or tree view.

    Works through the view's model, so rows that are scrolled out of sight are reachable. select,
    edit, sort, expand and collapse change the view (select with mode=replace drops the current
    selection); read and find do not. For a plain widget's text use qt_get_text; to click a row
    with the mouse use qt_mouse.

    Args:
        ref: Ref to a QListView/QTableView/QTreeView (or the *Widget variants).
        action: Operation to run on the view.
        text: Row text to find, select or expand (contains; exact=True for equals).
        texts: Several row texts (select them all).
        row: Top-level row number.
        path: Row numbers from the root, e.g. [1, 0]. `find` and `read` return each row's path.
        column: Restrict text matching to a column; the cell for edit; the column for sort.
        exact: Match `text` exactly instead of as a substring.
        value: New cell value for action=edit.
        mode: How a selection combines with the current one (action=select).
        order: asc | desc (action=sort).
        limit: Most rows returned by read and find.
        all: expand/collapse every row.
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    params: JsonObject = {"ref": ref, "action": action, "exact": exact}
    params.update(mode=mode, order=order, limit=limit, all=all)
    params.update(
        _present(
            (
                ("text", text),
                ("texts", texts),
                ("row", row),
                ("path", path),
                ("column", column),
                ("value", value),
            )
        )
    )

    return _json_text(await client.call("item_view", params))


@qt_tool(group="widgets", needs_window=True)
async def qt_menu(
    path: str = "",
    ref: str | None = None,
    action: _MenuAction = "trigger",
    instance: str | int | None = None,
) -> str:
    """Trigger or inspect menu items by path, e.g. 'File > Export > PNG'.

    trigger finds the item by its path and activates it, which runs the app's handler and may
    open a dialog (see qt_active_popup and qt_dialog). list shows the items at a path (an empty
    path is the top level). check reads an item's state without activating it. Ampersands and
    case are ignored. To list or trigger the actions of a QMenu or QToolBar you already have a
    ref for, use qt_menu_items and qt_trigger_action; for context menus,
    qt_mouse(action='context_menu', choose=...).

    Args:
        path: Items separated by '>' (ampersands and case ignored). Empty lists the root.
        ref: A QMainWindow, QMenuBar, QMenu or QToolButton with a menu. Default: the active main
            window's menu bar.
        action: trigger clicks the item; list shows the items at `path`; check reads an item's
            checked state.
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    params: JsonObject = {"path": path, "action": action}

    if ref:
        params["ref"] = ref

    return _json_text(await client.call("menu_path", params))


@qt_tool(group="widgets", read_only=True)
async def qt_read_hint(
    kind: _HintKind = "status",
    ref: str | None = None,
    instance: str | int | None = None,
) -> str:
    """Read the help text a user would see: the status bar message or a widget's tooltip.

    kind=status needs any widget in the window (default: the active window); kind=tooltip needs
    `ref`. The tooltip is read by sending the widget a tooltip event, so dynamic tooltips work
    without hovering. Returns the text, or an empty one when there is none. Read-only. For a
    widget's text content use qt_get_text; to find widgets by tooltip use qt_find_widget.

    Args:
        kind: status | tooltip.
        ref: Required for tooltip. For status, any widget in the window (default: active one).
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    params: JsonObject = {"kind": kind}

    if ref:
        params["ref"] = ref

    return _json_text(await client.call("read_hint", params))


@qt_tool(group="widgets", needs_window=True)
async def qt_container(
    ref: str,
    action: _ContainerAction = "info",
    target: str | int | None = None,
    checked: bool | None = None,
    x: int | None = None,
    y: int | None = None,
    child_ref: str | None = None,
    instance: str | int | None = None,
) -> str:
    """Work with tab widgets, stacked pages, tool boxes, group boxes and scroll areas.

    List pages, switch page, toggle a group box, or scroll.

    info lists the pages and the current one; select shows page `target`; toggle sets or flips a
    group box's checkbox; scroll moves the scroll bars or brings `child_ref` into view. It sets
    the state directly, without mouse events: to click a tab like a user, use qt_mouse(tab=...).
    For list, table and tree views use qt_item_view; for windows, qt_window (opt-in group: window).

    Args:
        ref: Ref to a QTabWidget/QTabBar/QStackedWidget/QToolBox/QGroupBox/scroll area.
        action: info lists pages; select opens one (`target`); toggle flips a group box
            (`checked`); scroll sets scroll bars (`x`, `y`) or reveals `child_ref`.
        target: Page to select: tab/page text, index, or (stacked) page objectName.
        checked: Group box state for toggle (omit to flip).
        x: Scroll bar positions (scroll).
        y: Scroll bar positions (scroll).
        child_ref: Scroll so this widget is visible (QScrollArea).
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    params: JsonObject = {"ref": ref, "action": action}
    params.update(
        _present(
            (
                ("target", target),
                ("checked", checked),
                ("x", x),
                ("y", y),
                ("child_ref", child_ref),
            )
        )
    )

    return _json_text(await client.call("container", params))


@qt_tool(group="widgets", needs_window=True)
async def qt_dialog(
    action: _DialogAction = "detect",
    ref: str | None = None,
    button: str | None = None,
    path: str | list[str] | None = None,
    color: str | None = None,
    font_family: str | None = None,
    font_size: float | None = None,
    value: str | int | float | None = None,
    instance: str | int | None = None,
) -> str:
    """Detect, fill, accept or reject standard dialogs (message, file, colour, font, input).

    Changes the app: accepting or rejecting closes the dialog. To only see whether a dialog or
    menu is open use qt_active_popup; to wait for one to appear, qt_wait_until.

    Args:
        action: detect describes the dialog; fill enters values; accept confirms (and applies
            any fill fields); reject cancels; open shows a QML dialog.
        ref: Dialog ref (default: the active modal / top-most open dialog).
        button: Message box button text to click on accept ('Yes', 'Discard').
        path: File (or files) for a file dialog.
        color: '#rrggbb' for a colour dialog.
        font_family: For a font dialog.
        font_size: For a font dialog.
        value: Text/number for an input dialog.
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    params: JsonObject = {"action": action}
    params.update(
        _present(
            (
                ("ref", ref),
                ("button", button),
                ("path", path),
                ("color", color),
                ("font_family", font_family),
                ("font_size", font_size),
                ("value", value),
            )
        )
    )

    return _json_text(await client.call("dialog", params))


@qt_tool(group="widgets", needs_window=True)
async def qt_graphics(
    ref: str,
    action: _GraphicsAction = "click",
    item: int | None = None,
    text: str | None = None,
    to: list[float] | None = None,
    to_item: int | None = None,
    button: _GraphicsButton = "left",
    double: bool = False,
    instance: str | int | None = None,
) -> str:
    """Click or drag items in a QGraphicsView (real mouse events on the viewport).

    Use it for items inside a scene. To list what the scene contains use qt_scene_snapshot; for
    ordinary widgets use qt_mouse or qt_drag.

    Args:
        ref: Ref to the QGraphicsView.
        action: click | drag.
        item: Item index from qt_scene_snapshot.
        text: Alternatively, the text of a text item.
        to: Drag end point in scene coordinates [x, y].
        to_item: Or drag onto another item (index).
        button: left | right.
        double: Double-click.
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    params: JsonObject = {"ref": ref, "action": action, "button": button, "double": double}
    params.update(_present((("item", item), ("text", text), ("to", to), ("to_item", to_item))))

    return _json_text(await _call_typed(client, GraphicsReply, "graphics", params))


@qt_tool(group="widgets", read_only=True)
async def qt_qml(
    ref: str | None = None,
    max_depth: int = 8,
    instance: str | int | None = None,
) -> str:
    """Inspect the Qt Quick (QML) item tree.

    Each QQuickItem has its class, objectName, geometry, text and other basics.

    Use it for QML windows, QQuickWidget and QQuickView content; qt_snapshot covers the widget
    side. Refs in this tree work with the other tools (qt_mouse, qt_get_text, qt_screenshot).
    For one item's properties and methods use qt_qml_property.

    Args:
        ref: A QQuickWidget/QQuickView/QQuickWindow (default: search every open Quick window).
        max_depth: How deep to descend.
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    params: JsonObject = {"max_depth": max_depth}

    if ref:
        params["ref"] = ref

    return _json_text(await _call_typed(client, QmlItemsReply, "qml_items", params))


@qt_tool(group="widgets")
async def qt_qml_property(
    ref: str,
    action: _QmlPropertyAction = "get",
    name: str = "",
    value: object = None,
    args: list[object] | None = None,
    instance: str | int | None = None,
) -> str:
    """Read, write and call members of a QML item, a window or any other object.

    Read or write properties, list signals and methods, or call methods.

    get and set work on one property by `name`; list shows every property with its value;
    signals and methods list those members; call runs a QML function or Q_INVOKABLE with `args`.
    set and call run app code and can change state. For Python/C++ slots use qt_invoke_slot, and
    for widget properties qt_set_property.

    Args:
        ref: A QML item/window ref (q...) or any other ref (a Popup, a QQuickWidget's root).
        action: get/set one property; list shows all properties; signals and methods list those
            members; call runs a method.
        name: Property (get/set) or method (call) name.
        value: New value for ``set``.
        args: Arguments for ``call`` (QML functions take plain values).
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    params: JsonObject = {"ref": ref, "action": action, "name": name}

    if value is not None:
        params["value"] = as_json(value)

    if args:
        params["args"] = as_json(args)

    return _json_text(await _call_typed(client, QmlPropertyReply, "qml_property", params))


# --- Reliability and assertions ---


@qt_tool(group="assert", read_only=True)
async def qt_expect(
    ref: str,
    kind: _ExpectKind,
    expected: str | int | float | bool | dict[str, int] | None = None,
    mode: _ExpectMode = "equals",
    property_name: str | None = None,
    row: int | None = None,
    column: int = 0,
    tolerance: int = 0,
    timeout_ms: int = 0,
    negate: bool = False,
    instance: str | int | None = None,
) -> str:
    """Assert a widget's state. Raises with a readable diff on mismatch.

    Input tools already auto-wait for their target; use this to assert the result.

    Args:
        ref: Widget ref from qt_snapshot/qt_find_widget.
        kind: What to assert. actionable (QML items) means visible, enabled, opaque, on screen
            and uncovered.
        expected: Value to compare. Booleans default to True; geometry takes {x,y,width,height}
            (any subset); count takes an int.
        mode: "equals" or "contains" (kind="text"/"model_data" only).
        property_name: Qt property name (kind="property").
        row: Model cell to read (kind="model_data"; row is required).
        column: Model cell to read (kind="model_data"; row is required).
        tolerance: Pixel tolerance for kind="geometry".
        timeout_ms: Re-check until this elapses instead of failing at once.
        negate: Assert the opposite (expected does NOT match).
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    params: JsonObject = {
        "ref": ref,
        "kind": kind,
        "mode": mode,
        "column": column,
        "tolerance": tolerance,
        "timeout_ms": timeout_ms,
        "negate": negate,
    }

    # An empty string is a value of its own here, not the same as None.
    if expected is not None:  # colint: ignore[API-006]
        params["expected"] = expected

    # An empty string is a value of its own here, not the same as None.
    if property_name is not None:  # colint: ignore[API-006]
        params["property_name"] = property_name

    # Zero is a valid value here, not the same as None.
    if row is not None:  # colint: ignore[API-006]
        params["row"] = row

    result = await _call_typed(client, ExpectReply, "expect", params)

    return f"OK: {kind} on {ref} matches (actual={result.get('actual')!r})"


@qt_tool(group="assert", read_only=True)
async def qt_wait_until(
    condition: _WaitUntilCondition,
    timeout_ms: int = 5000,
    window_title: str = "",
    class_name: str = "",
    ref: str | None = None,
    signal_name: str | None = None,
    idle_ms: int = 100,
    instance: str | int | None = None,
) -> str:
    """Wait for a UI event (window, dialog, busy cursor, animation, idle, signal).

    For widget visibility or property values, use qt_wait_for instead. Blocks until the event
    happens and returns a JSON result; if timeout_ms elapses first it fails with an error rather
    than returning a negative result.

    Args:
        condition: UI event to wait for.
        timeout_ms: Max time to wait in milliseconds.
        window_title: Narrow which window/dialog to match (window_appears/closes,
            dialog_appears/closes); substring/exact-class match.
        class_name: Narrow which window/dialog to match (window_appears/closes,
            dialog_appears/closes); substring/exact-class match.
        ref: Widget/animation/object ref (animation_finished, signal_emitted).
        signal_name: Signal to wait for, e.g. 'clicked' (signal_emitted).
        idle_ms: How long nothing may happen before the loop counts as idle (event_loop_idle).
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    params: JsonObject = {"condition": condition, "timeout_ms": timeout_ms, "idle_ms": idle_ms}

    if window_title:
        params["window_title"] = window_title

    if class_name:
        params["class_name"] = class_name

    # An empty string is a value of its own here, not the same as None.
    if ref is not None:  # colint: ignore[API-006]
        params["ref"] = ref

    # An empty string is a value of its own here, not the same as None.
    if signal_name is not None:  # colint: ignore[API-006]
        params["signal_name"] = signal_name

    result = await _call_typed(client, WaitUntilReply, "wait_until", params)

    return json.dumps(result, indent=2, default=str)


@qt_tool(group="evidence", needs_window=True)
async def qt_visual_diff(
    name: str,
    ref: str | None = None,
    full_window: bool = False,
    tolerance: float = 0.01,
    pixel_threshold: int = 30,
    ignore_regions: list[list[int]] | None = None,
    update_baseline: bool = False,
    instance: str | int | None = None,
) -> _ContentBlocks:
    """Compare a screenshot of a widget or window with a stored baseline image.

    The reply says whether they match.

    The first call under a `name` saves the screenshot as the baseline and reports a match;
    later calls diff against it, and update_baseline=true replaces it. Differences within
    `tolerance` still match; a different image size never does. Returns "Match: True/False" and,
    when a diff image exists, the image with differing pixels in red. Baselines live in the
    evidence directory (QTPY_MCP_EVIDENCE_DIR, default a temp folder). To just look at the UI
    use qt_screenshot; to assert a value, qt_expect.

    Args:
        name: Baseline name. The first call under a name saves the baseline and reports a match.
        ref: Widget to capture (default: the active window).
        full_window: Capture the whole window.
        tolerance: Largest fraction (0-1) of differing pixels that still counts as a match.
        pixel_threshold: Summed red+green+blue difference (0-765) above which a pixel counts as
            different.
        ignore_regions: [[x, y, width, height], ...] left out of the comparison.
        update_baseline: Replace the stored baseline with the current screenshot.
        instance: Target app: id, pid, name or window-title words.
    """
    params: JsonObject = {
        "name": name,
        "full_window": full_window,
        "tolerance": tolerance,
        "pixel_threshold": pixel_threshold,
        "update_baseline": update_baseline,
    }

    if ref:
        params["ref"] = ref

    if ignore_regions:
        params["ignore_regions"] = ignore_regions

    result = await (await _ensure_connected(instance)).call("visual_diff", params)
    text = f"Match: {result['match']}"

    if result.get("diff_image"):
        saved = _save_output("diff", base64.b64decode(result["diff_image"]), "png")

        if saved:
            text += f"\nSaved: {saved}"

    return (
        [
            ImageContent(type="image", data=result["diff_image"], mime_type="image/png"),
            TextContent(type="text", text=text),
        ]
        if result.get("diff_image")
        else [TextContent(type="text", text=text)]
    )


@qt_tool(group="evidence")
async def qt_trace(
    action: _TraceAction,
    trace_id: str | None = None,
    name: str | None = None,
    label: str | None = None,
    phase: _TracePhase = "manual",
    ref: str | None = None,
    full_window: bool = False,
    include_tree: bool = True,
    instance: str | int | None = None,
) -> str:
    """Save numbered screenshots (and widget trees) to a folder, as evidence of a test run.

    start creates a timestamped trace folder and returns the trace_id (to pass to later calls)
    and its path. capture adds a PNG named from `label` and `phase` (before, after or manual),
    plus the widget tree when include_tree is true. stop writes manifest.json and ends the
    trace. Files go to the evidence directory (QTPY_MCP_EVIDENCE_DIR, default a temp folder) and
    nothing is deleted. The images are saved, not returned: use qt_screenshot to look at the
    screen, and qt_visual_diff to compare with a baseline.

    Args:
        action: start creates the trace folder; capture adds a screenshot; stop ends it.
        trace_id: Id returned by start (capture and stop).
        name: Trace folder name (start).
        label: What this capture shows; becomes part of the file name (capture, required).
        phase: Where the capture falls around an action.
        ref: Widget to capture (default: the active window).
        full_window: Capture the whole window.
        include_tree: Also save the widget tree next to the image.
        instance: Target app: id, pid, name or window-title words.
    """
    if action == "start":
        instance_id, client = await _target(instance)
        result = await _call_typed(
            client, TraceStartReply, "trace_start", {"name": name} if name else {}
        )

        return (
            f"trace_id={instance_id}:{result['trace_id']}\n"
            f"dir={config.current().display_path(result['dir'])}"
        )

    if action not in ("capture", "stop"):
        raise ToolError(f"Unknown action {action!r}")

    if not trace_id:
        raise ToolError("trace_id is required for action='capture' and action='stop'")

    instance_id, separator, probe_trace_id = trace_id.rpartition(":")

    if not separator or not instance_id or not probe_trace_id:
        raise ToolError("trace_id must be returned by qt_trace(action='start')")

    client = await _ensure_connected(instance_id)

    if action == "stop":
        stopped = await _call_typed(
            client, TraceStopReply, "trace_stop", {"trace_id": probe_trace_id}
        )
        shown = config.current().display_path(stopped["dir"])

        return f"Trace saved: {stopped['entries']} entrie(s) in {shown}"

    if not label:
        raise ToolError("label is required for action='capture'")

    params: JsonObject = {
        "trace_id": probe_trace_id,
        "label": label,
        "phase": phase,
        "full_window": full_window,
        "include_tree": include_tree,
    }

    if ref:
        params["ref"] = ref

    captured = await _call_typed(client, TraceCaptureReply, "trace_capture", params)
    image = config.current().display_path(captured["image"])

    return f"[{captured['seq']:03d}] {captured['label']} ({captured['phase']}) -> {image}"


@qt_tool(group="evidence", needs_window=True)
async def qt_highlight(
    ref: str,
    color: str = "#ff3b30",
    line_width: int = 3,
    duration_ms: int = 1500,
    capture: bool = True,
    instance: str | int | None = None,
) -> _ContentBlocks:
    """Draw a temporary coloured box over a widget or QML item on the real screen.

    It can also return a screenshot with the box.

    Use it to show the user which element you mean, or to confirm what a ref points at. The box
    closes by itself after duration_ms and does not take input. Returns the annotated screenshot
    (when capture is true) and a one-line note. For numbered boxes on every widget use
    qt_screenshot(annotate=true); to keep evidence over time, qt_trace.

    Args:
        ref: Widget or QML item ref.
        color: Box color, e.g. '#ff3b30'.
        line_width: Box line width in pixels (at least 1).
        duration_ms: How long the on-screen box stays before it closes.
        capture: Also return an annotated screenshot.
        instance: Target app: id, pid, name or window-title words.
    """
    result = await (await _ensure_connected(instance)).call(
        "highlight",
        {
            "ref": ref,
            "color": color,
            "line_width": line_width,
            "duration_ms": duration_ms,
            "capture": capture,
        },
    )

    return (
        [
            ImageContent(type="image", data=result["image"], mime_type="image/png"),
            TextContent(type="text", text=f"Highlighted {ref}."),
        ]
        if capture and "image" in result
        else [TextContent(type="text", text=f"Highlighted {ref}.")]
    )


@qt_tool(group="evidence", read_only=True)
async def qt_accessibility_audit(instance: str | int | None = None) -> str:
    """Scan the visible windows for accessibility problems.

    It looks for missing accessible names, a broken tab order and low text contrast.

    Returns JSON {"issues": [...], "scanned": n}; each issue has type, ref, widget_class,
    object_name, severity and detail. Covers widgets and Qt Quick items. The app is not changed.
    For layout problems use qt_layout_check; to walk the tab order yourself, qt_focus.
    """
    result = await (await _ensure_connected(instance)).call("accessibility_audit", {})

    return json.dumps(result, indent=2)


@qt_tool(group="evidence", needs_window=True)
async def qt_timing(
    kind: _TimingKind,
    ref: str | None = None,
    iterations: int = 5,
    repaints: int = 3,
    timeout_ms: int = 1000,
    instance: str | int | None = None,
) -> str:
    """Measure best-effort UI responsiveness.

    That is how late the event loop answers, or how long a widget takes to repaint.

    event_loop posts timed callbacks to the GUI thread and reports the average delay; paint
    repaints `ref` and reports the average time. The numbers are indicative, not benchmarks:
    they depend on machine load and on offscreen rendering. Use them to spot a blocked GUI
    thread or an expensive custom paint; for threading mistakes see qt_thread_check.

    Args:
        kind: event_loop (how late the Qt event loop answers) or paint (how long a widget takes
            to repaint).
        ref: Widget to repaint (kind=paint, required).
        iterations: Samples to average (kind=event_loop).
        repaints: Repaints to average (kind=paint).
        timeout_ms: Give up after this long.
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)

    if kind == "event_loop":
        result = await client.call(
            "timing_event_loop_latency", {"iterations": iterations, "timeout_ms": timeout_ms}
        )

        return f"Event-loop latency: avg={result['avg_ms']}ms"

    if kind == "paint":
        if not ref:
            raise ToolError("ref is required for kind='paint'")

        result = await client.call(
            "timing_paint_time", {"ref": ref, "repaints": repaints, "timeout_ms": timeout_ms}
        )

        return str(result.get("note") or f"Paint time: avg={result['avg_ms']}ms")

    raise ToolError(f"Unknown kind {kind!r}; use 'event_loop' or 'paint'")


# --- Application control ---


async def _call_json(method: str, params: JsonObject, instance: str | int | None) -> str:
    client = await _ensure_connected(instance)
    result = await client.call(method, params)

    return json.dumps(result, indent=2, default=str)


@qt_tool(group="app")
async def qt_emit_signal(
    ref: str, signal: str, args: list[object] | None = None, instance: str | int | None = None
) -> str:
    """Emit a signal on a QObject or QML item, as if the app had emitted it.

    Use it to trigger behaviour that has no UI control. Every slot connected to the signal runs,
    so it can change app state. Arguments are JSON values. Fails when the object has no such
    signal. To call a method instead use qt_invoke_slot; to observe what an object emits,
    qt_signal_spy.

    Args:
        ref: Ref of the QObject or QML item that owns the signal.
        signal: Signal name, with or without parentheses, e.g. 'clicked'.
        args: JSON values passed to the signal.
        instance: Target app: id, pid, name or window-title words.
    """
    return await _call_json(
        "emit_signal", {"ref": ref, "signal": signal, "args": as_json(args)}, instance
    )


@qt_tool(group="app")
async def qt_signal_spy(
    action: _SignalSpyAction,
    ref: str | None = None,
    signal: str | None = None,
    spy_id: str | None = None,
    clear: bool = False,
    instance: str | int | None = None,
) -> str:
    """Record signal emissions: start a spy, do something in the app, then read what was emitted.

    Emissions are kept in memory until the spy is stopped, so start it before the action that
    should emit. Returns a spy id from start, and the recorded emissions with their arguments
    from read. To emit a signal yourself use qt_emit_signal; to wait for one,
    qt_wait_until(condition='signal_emitted').

    Args:
        action: start needs ref and signal and returns a spy id; read and stop need spy_id.
        ref: QObject whose signal to watch (action=start).
        signal: Signal name, e.g. 'clicked' (action=start).
        spy_id: Id returned by start (read, stop).
        clear: Forget the emissions already recorded after reading them.
        instance: Target app: id, pid, name or window-title words.
    """
    if action == "start":
        params: JsonObject = {"ref": ref, "signal": signal}
    elif action == "read":
        params = {"spy_id": spy_id, "clear": clear}
    elif action == "stop":
        params = {"spy_id": spy_id}
    else:
        raise ToolError("action must be start, read or stop")

    return await _call_json(f"spy_{action}", params, instance)


@qt_tool(group="app", destructive=True)
async def qt_settings(
    action: _SettingsAction,
    key: str | None = None,
    value: object = None,
    file: str | None = None,
    directory: str | None = None,
    instance: str | int | None = None,
) -> str:
    """Read, write or redirect QSettings values.

    Redirecting to a scratch folder lets a test leave the user's real settings alone.

    read returns one key, or every key without `key`. write sets a key and saves it: that
    changes what the app stores, so call isolate first in tests. isolate points QSettings
    objects created afterwards at a scratch directory; objects the app already holds keep the
    real location. `file` uses a specific INI file instead of the app's own settings. Returns
    JSON.

    Args:
        action: read returns one key, or all keys without `key`; write sets `key` to `value`;
            isolate redirects QSettings created afterwards to a scratch folder.
        key: Settings key, e.g. 'window/geometry'.
        value: Value to store (action=write).
        file: INI file to use instead of the application's own settings.
        directory: Scratch folder for action=isolate (default: a new temporary one).
        instance: Target app: id, pid, name or window-title words.
    """
    if action == "read":
        return await _call_json("settings_read", {"key": key, "file": file}, instance)

    if action == "write":
        # An empty string is a value of its own here, not the same as None.
        if key is None:  # colint: ignore[API-006]
            raise ToolError("write needs a key")

        return await _call_json(
            "settings_write", {"key": key, "value": as_json(value), "file": file}, instance
        )

    if action == "isolate":
        return await _call_json("settings_isolate", {"directory": directory}, instance)

    raise ToolError("action must be read, write or isolate")


@qt_tool(group="app")
async def qt_clipboard(text: str | None = None, instance: str | int | None = None) -> str:
    """Read the application clipboard text, or replace it when `text` is given.

    Always returns the clipboard text after the call. Replacing it overwrites what the user
    copied. To paste into a widget use qt_keys(method='paste'), which restores the clipboard
    afterwards.

    Args:
        text: Text to put on the clipboard. Omit to only read it.
        instance: Target app: id, pid, name or window-title words.
    """
    return await _call_json("clipboard", {"text": text}, instance)


@qt_tool(group="app")
async def qt_animations(
    action: _AnimationAction = "list", ms: int = 0, instance: str | int | None = None
) -> str:
    """Control QAbstractAnimation objects without waiting in real time.

    List them, advance them by some milliseconds, or finish them.

    Best effort, not a global clock: QTimer and anything that is not an animation is unaffected.
    Use it to make a test deterministic instead of sleeping. To wait for animations to end by
    themselves use qt_wait_until(condition='animation_finished').

    Args:
        action: list shows running animations; advance moves them forward by `ms`; finish jumps
            them to their end.
        ms: Milliseconds to advance by (action=advance).
        instance: Target app: id, pid, name or window-title words.
    """
    return await _call_json("animations", {"action": action, "ms": ms}, instance)


@qt_tool(group="app")
async def qt_stub(
    action: _StubAction,
    open_files: list[str] | None = None,
    save_file: str | None = None,
    directory: str | None = None,
    cancel: bool = False,
    network_rules: list[dict[str, object]] | None = None,
    clear: bool = False,
    instance: str | int | None = None,
) -> str:
    """Stub QFileDialog statics and QNetworkAccessManager with canned results.

    Args:
        action: file_dialogs answers file dialogs; network answers requests with canned replies;
            calls lists what the app asked for; off restores real behaviour.
        open_files: Paths the open-file dialogs return (action=file_dialogs).
        save_file: Path the save-file dialog returns (action=file_dialogs).
        directory: Folder the directory dialog returns (action=file_dialogs).
        cancel: Make the dialogs return as if the user cancelled (action=file_dialogs).
        network_rules: [{url_contains, status, body}, ...]: first matching rule answers a
            request (action=network).
        clear: Forget the recorded calls after listing them (action=calls).
        instance: Target app: id, pid, name or window-title words.
    """
    if action == "file_dialogs":
        params: JsonObject = {
            "open": open_files,
            "save": save_file,
            "directory": directory,
            "cancel": cancel,
        }

        return await _call_json("stub_file_dialogs", params, instance)

    if action == "network":
        return await _call_json("stub_network", {"rules": as_json(network_rules)}, instance)

    if action == "calls":
        return await _call_json("stub_calls", {"clear": clear}, instance)

    if action == "off":
        return await _call_json("unstub", {}, instance)

    raise ToolError("action must be file_dialogs, network, calls or off")


@qt_tool(group="app", destructive=True)
async def qt_host(
    action: _HostAction,
    command: str | None = None,
    name: str | None = None,
    host: str | None = None,
    kwargs: dict[str, object] | None = None,
    instance: str | int | None = None,
) -> str:
    """Run host-application commands inside a DCC (Houdini, Blender, Maya or Nuke).

    Identify the host, run a command, read the selection or open a panel.

    info says which host the app runs in (none for a plain Qt app). run executes in the host
    process and can change the open scene or file: hscript, Tcl or MEL text, or a Blender
    operator name with `kwargs`. The other actions fail with "No supported host found" outside a
    DCC. Houdini, Maya and Nuke support is unverified (see docs/VERIFIED.md). Returns the host's
    reply as JSON.

    Args:
        action: info says which host; run executes `command`; selection reads the selection;
            open_panel shows panel `name`.
        command: For run: hscript, Tcl or MEL text, or a bpy.ops name such as
            mesh.primitive_cube_add for Blender.
        name: Panel to open (action=open_panel).
        host: houdini, blender, maya or nuke. Default: the host the app runs in.
        kwargs: Keyword arguments for a Blender operator (action=run).
        instance: Target app: id, pid, name or window-title words.
    """
    if action == "info":
        return await _call_json("host_info", {}, instance)

    if action == "run":
        if not command:
            raise ToolError("run needs a command")

        return await _call_json(
            "host_run", {"command": command, "host": host, "kwargs": as_json(kwargs)}, instance
        )

    if action == "selection":
        return await _call_json("host_selection", {"host": host}, instance)

    if action == "open_panel":
        if not name:
            raise ToolError("open_panel needs a name")

        return await _call_json("host_open_panel", {"name": name, "host": host}, instance)

    raise ToolError("action must be info, run, selection or open_panel")


# --- Locators and code generation ---


@qt_tool(group="core", read_only=True)
async def qt_generate_locator(ref: str, instance: str | int | None = None) -> str:
    """Most stable way to find this widget again without a ref (refs die with the session).

    Returns the first locator that matches only this widget right now, with its stability
    (high, medium, low) and why it was chosen. The locator is JSON you can keep or put in a
    test; `qtpy_mcp.client.codegen.locate(qt, locator)` turns it back into a ref. QML items
    are not supported yet. Read-only. Use it after qt_find_widget when a test must find the widget
    again in a later session; for a one-off call, the ref is enough.

    Args:
        ref: Widget ref to build a locator for.
        instance: Target app: id, pid, name or window-title words.
    """
    client = await _ensure_connected(instance)
    result: LocatorResult = await client.call("generate_locator", {"ref": ref})
    lines = [result["explanation"], "", "Locator:", json.dumps(result["locator"], indent=2), ""]
    lines.append("Other strategies:")

    for attempt in result["tried"]:
        state = "unique" if attempt["usable"] else "not usable"
        detail = f" ({attempt['note']})" if attempt["note"] else ""
        lines.append(f"  - {attempt['strategy']}: {state}, {attempt['matches']} match(es){detail}")

    return "\n".join(lines)


@qt_tool(group="evidence")
async def qt_codegen(
    action: _CodegenAction,
    path: str = "",
    app_command: list[str] | str | None = None,
    test_name: str = "test_recorded",
    instance: str | int | None = None,
    app_commands: dict[str, list[str] | str] | None = None,
) -> str:
    """Record the actions you take and write them as a pytest script.

    Actions are clicks, typing, key presses, set value and slot calls. Anyone can run the script,
    with no agent needed.

    Args:
        action: stop returns the script and saves it to `path` if given.
        path: File to save the script to (action=stop).
        app_command: Argv list or command string that launches the app, e.g. ["python",
            "app.py"], so the script can start it.
        test_name: Name of the generated test function.
        app_commands: With several apps: {instance name: launch command}.
        instance: Target app: id, pid, name or window-title words.
    """
    global _codegen

    if action == "start":
        if _codegen is not None:
            raise ToolError("Already recording. Call qt_codegen(action='stop') first.")

        info = await instance_manager.resolve(instance) if instance is not None else None
        _codegen = CodegenSession(
            port=info.port if info is not None else None,
            describe_port=instance_manager.id_for_port,
        )
        _codegen.install()

        return "Recording started."

    if _codegen is None:
        raise ToolError("Not recording. Call qt_codegen(action='start') first.")

    if action == "status":
        apps = f" across {len(_codegen.apps)} apps" if len(_codegen.apps) > 1 else ""

        return f"Recording: {len(_codegen.recorder.calls)} step(s) so far{apps}."

    if action != "stop":
        raise ToolError("action must be start, status or stop")

    session, _codegen = _codegen, None
    session.uninstall()
    commands: dict[str, list[str] | str] = dict(app_commands or {})

    # An empty string is a value of its own here, not the same as None.
    if app_command is not None and len(session.apps) <= 1:  # colint: ignore[API-006]
        commands.update(dict.fromkeys(session.apps, app_command))

    source = emit_pytest_source(
        session.recorder,
        app_command=app_command if len(session.apps) <= 1 else None,
        app_commands=commands,
        test_name=test_name,
    )
    lines = [f"Recorded {len(session.recorder.calls)} step(s)."]

    if len(session.apps) > 1:
        lines.append(
            "Apps: " + ", ".join(f"{name} = {what}" for name, what in session.apps.items())
        )

    missing = [name for name in session.apps if name not in commands]

    if len(session.apps) > 1 and missing:
        lines.append(
            f"No command given for {', '.join(missing)} (pass `app_commands`): replace the "
            "placeholder(s) before running the file."
        )
    elif len(session.apps) <= 1 and app_command is None and not commands:  # colint: ignore[API-006]
        lines.append("No app_command given: replace the placeholder before running the file.")

    lines.extend(f"Warning: {w}" for w in session.warnings)

    if path:
        Path(path).write_text(source, encoding="utf-8")
        lines.append(f"Wrote {path}")

    return "\n".join([*lines, "", source])
