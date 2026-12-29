"""qtpy-mcp probe: in-process instrumentation for Qt/PySide6 applications.

Usage::

    from qtpy_mcp.probe import install
    install()  # or install(port=<custom port>)
"""

from __future__ import annotations

import atexit
import collections
import itertools
import logging
import math
import os
import re
import sys
import time
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from qtpy_mcp import registry
from qtpy_mcp.constant import DRAG_TARGET_KEYS, REF_KEY, REF_PARAM_KEYS
from qtpy_mcp.json_types import (
    JSON,
    JsonList,
    JsonObject,
    as_json,
    call_with_params,
    json_int,
)
from qtpy_mcp.probe import _quick, dcc
from qtpy_mcp.probe._qt import (
    QT_BINDING,
    QtCore,
    active_window,
    scoped,
    top_level_widgets,
)

# Explicit re-exports: the in-process client (outside this package) needs them.
from qtpy_mcp.probe._qt import QtWidgets as QtWidgets
from qtpy_mcp.probe._qt import running_app as running_app
from qtpy_mcp.probe.accessibility import AccessibilityAuditor
from qtpy_mcp.probe.api_inspector import ApiInspector
from qtpy_mcp.probe.app_control import AppControl
from qtpy_mcp.probe.dialogs import DialogActions
from qtpy_mcp.probe.environment import EnvironmentSimulator
from qtpy_mcp.probe.evaluator import Evaluator
from qtpy_mcp.probe.evidence import VisualRegression
from qtpy_mcp.probe.expectations import AutoWaiter, Expectations, Waiter
from qtpy_mcp.probe.finder import SemanticFinder
from qtpy_mcp.probe.graphics_qml import GraphicsQmlActions
from qtpy_mcp.probe.highlight import Highlighter
from qtpy_mcp.probe.inputs import InputController
from qtpy_mcp.probe.interactor import Interactor
from qtpy_mcp.probe.introspector import Introspector
from qtpy_mcp.probe.itemviews import ItemViewActions
from qtpy_mcp.probe.layout_inspector import LayoutInspector
from qtpy_mcp.probe.locators import LocatorService
from qtpy_mcp.probe.recording import RecordingManager
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.rpc_server import JsonRpcServer
from qtpy_mcp.probe.scene_inspector import SceneInspector
from qtpy_mcp.probe.screenshotter import Screenshotter
from qtpy_mcp.probe.spatial import SpatialInspector
from qtpy_mcp.probe.thread_inspector import ThreadInspector
from qtpy_mcp.probe.timing import TimingProbe
from qtpy_mcp.probe.trace import TraceRecorder
from qtpy_mcp.probe.vtk_inspector import VtkInspector
from qtpy_mcp.probe.widget_actions import WidgetActions
from qtpy_mcp.probe.window_control import WindowControl
from qtpy_mcp.reply_types import (
    BatchReply,
    BatchResult,
    InstanceInfoReply,
    MessagesReply,
    QtMessage,
)

if TYPE_CHECKING:
    from qtpy_mcp.reply_types import InstanceDescription

QObject = QtCore.QObject
_QThread = QtCore.QThread
_QApplication = QtWidgets.QApplication

logger = logging.getLogger(__name__)

_DEFAULT_PORT = 0  # 0 = pick a free port; instances are found through the registry
_PROBE_OBJECT_NAME = "qtpy_mcp_probe"
_MESSAGE_BUFFER_MAX = 500
# Restarting a probe in the same host must not retarget previously issued refs.
_REF_SEQUENCE = itertools.count(1)

_MsgType = scoped(QtCore).QtMsgType

# Map QtMsgType enum values to string level names
_MSG_TYPE_MAP = {
    _MsgType.QtDebugMsg: "debug",
    _MsgType.QtInfoMsg: "info",
    _MsgType.QtWarningMsg: "warning",
    _MsgType.QtCriticalMsg: "critical",
    _MsgType.QtFatalMsg: "critical",
}

_LEVEL_SEVERITY = {"debug": 0, "info": 1, "warning": 2, "critical": 3}

_APP_CONTROL_METHODS = frozenset(
    {
        "app_quit",
        "emit_signal",
        "spy_start",
        "spy_read",
        "spy_stop",
        "settings_isolate",
        "settings_read",
        "settings_write",
        "clipboard",
        "animations",
        "stub_file_dialogs",
        "stub_network",
        "unstub",
        "stub_calls",
    }
)
# Wait policy: one rule, rejection, never silent clamping. A parameter that makes the GUI thread
# spin or sleep for the stated time may not exceed ``_MAX_WAIT_MS`` (two minutes; the MCP client
# gives up after 30 s by default, so nothing legitimate needs more). Anything larger, negative,
# NaN or infinite is refused up front with an error that names the parameter, because
# ``timeout_ms=10**9`` otherwise pins the host's UI for days. ``highlight``'s ``duration_ms`` is
# how long an overlay stays visible, not a wait, and has its own limit.
_MAX_WAIT_MS = 120_000
_DURATION_PARAMS = (
    "timeout_ms",
    "wait_timeout_ms",
    "delay_ms",
    "step_delay_ms",
    "hold_ms",
    "idle_ms",
    "wait_ms",
)


_DCC_METHODS = {
    "host_info": "_host_info",
    "host_run": "_run_command",
    "host_selection": "_read_selection",
    "host_open_panel": "_open_panel",
}


class Probe(QObject):
    """Central coordinator: JSON-RPC server dispatching to capability modules."""

    def __init__(self, parent: QObject, port: int = _DEFAULT_PORT, name: str | None = None) -> None:
        """Create the probe's services. ``start`` begins listening."""
        super().__init__(parent)
        self.setObjectName(_PROBE_OBJECT_NAME)
        self._token = registry.resolve_token()
        self._name = name
        self._info: registry.InstanceInfo | None = None

        self._registry = RefRegistry(_REF_SEQUENCE)
        self._introspector = Introspector(self._registry)
        self._interactor = Interactor(self._registry)
        self._screenshotter = Screenshotter(self._registry)
        self._scene_inspector = SceneInspector(self._registry)
        self._vtk_inspector = VtkInspector(self._registry)
        self._thread_inspector = ThreadInspector()
        self._layout_inspector = LayoutInspector(self._registry)
        self._api_inspector = ApiInspector(self._registry)
        self._finder = SemanticFinder(self._registry)
        self._recorder = RecordingManager(self._registry)
        self._spatial = SpatialInspector(self._registry, self._finder)
        self._input = InputController(self._registry)
        self._windows = WindowControl(self._registry, self._layout_inspector, self._screenshotter)
        self._environment = EnvironmentSimulator()
        self._widget_actions = WidgetActions(self._registry)
        self._item_views = ItemViewActions(self._registry)
        self._dialogs = DialogActions(self._registry)
        self._graphics_qml = GraphicsQmlActions(self._registry)
        self._expectations = Expectations(self._registry)
        self._waiter = Waiter(self._registry)
        self._auto_waiter = AutoWaiter(self._registry, self._screenshotter)
        self._app_control = AppControl(self._registry)
        self._visual_regression = VisualRegression(self._registry, self._screenshotter)
        self._trace_recorder = TraceRecorder(
            self._registry, self._screenshotter, self._introspector
        )
        self._highlighter = Highlighter(self._registry, self._screenshotter)
        self._accessibility_auditor = AccessibilityAuditor(self._registry)
        self._locators = LocatorService(self._registry)
        self._timing_probe = TimingProbe(self._registry)
        self._evaluator = Evaluator(self._registry)

        # Qt message capture ring buffer
        self._messages: collections.deque[QtMessage] = collections.deque(maxlen=_MESSAGE_BUFFER_MAX)
        self._previous_handler = QtCore.qInstallMessageHandler(self._message_handler)
        self._handler_installed = True
        self._down = False  # set by shutdown(); every Qt-delivered callback checks it first

        self._rpc = JsonRpcServer(self._dispatch_guarded, parent=self, token=self._token)
        self._port = port

    def _message_handler(
        self, msg_type: QtCore.QtMsgType, context: QtCore.QMessageLogContext, message: str
    ) -> None:
        """Callback for qInstallMessageHandler — captures Qt internal warnings."""
        if self._down:
            return

        level = _MSG_TYPE_MAP.get(msg_type, "warning")
        self._messages.append(
            {
                "level": level,
                "message": message,
                "timestamp": time.time(),
            }
        )

        # Chain to previous handler so messages still reach stderr
        if self._previous_handler is not None:
            self._previous_handler(msg_type, context, message)

    def _get_messages(self, level: str = "info") -> MessagesReply:
        """Return captured Qt messages at or above the given severity level, then clear."""
        min_severity = _LEVEL_SEVERITY.get(level, 1)
        filtered = [
            m for m in self._messages if _LEVEL_SEVERITY.get(str(m["level"]), 0) >= min_severity
        ]
        self._messages.clear()

        return {"messages": filtered, "count": len(filtered)}

    def start(self) -> bool:
        """Start the RPC server, returning False when the port cannot be bound."""
        if not self._rpc.start(self._port):
            return False

        self._port = self._rpc.port()
        self._register()

        return True

    def port(self) -> int:
        """Return the port the RPC server listens on."""
        return self._rpc.port()

    @property
    def instance_id(self) -> str:
        """Return the registry id of this probe, or "" before it is registered."""
        return self._info.id if self._info else ""

    def _register(self) -> None:
        """Publish this probe in the registry so MCP servers can find and route to it."""
        app = running_app()
        name = _resolve_name(self._name, app)
        pid = os.getpid()
        self._info = registry.InstanceInfo(
            id=f"{name}-{pid}",
            name=name,
            pid=pid,
            port=self._port,
            token=self._token,
            binding=QT_BINDING,
            qt_version=str(QtCore.qVersion()),
            python=sys.version.split()[0],
            exe=sys.executable,
        )

        # Hook the application's exit first: a host such as Nuke tears Python down right after
        # ``aboutToQuit`` (or without emitting it), so ``atexit`` is the backstop.
        if app is not None:
            app.aboutToQuit.connect(self.shutdown)

        atexit.register(self._shutdown_at_exit)

        try:
            registry.register(self._info)
        except OSError:
            logger.debug("could not register probe '%s'; use its port", self._info.id)

            return  # the probe still works when addressed by port

    def _shutdown_at_exit(self) -> None:
        if self._down:
            return

        try:
            self._shutdown(at_exit=True)
        except RuntimeError as exc:  # Qt already deleted the probe's C++ objects
            logger.debug("probe '%s' shutdown at exit: '%s'", self.instance_id, exc)

    @property
    def is_down(self) -> bool:
        """True once :meth:`shutdown` has run; a down probe never serves again."""
        return self._down

    def shutdown(self) -> None:
        """Leave the host cleanly before it exits; safe to call more than once.

        Qt keeps delivering events (socket data, single-shot timers, log messages, even from
        other threads) while the host tears down, and a Python callback that runs after the
        interpreter has begun to finalise dereferences a missing thread state and crashes the
        host (seen in Nuke 17.1, ``python311.dll`` null read). Set the ``_down`` flag first.
        Stop the RPC server, recordings, highlights and signal spies, then restore Qt's previous
        message handler and leave the registry.
        """
        self._shutdown(at_exit=False)

    def _shutdown(self, *, at_exit: bool) -> None:
        if self._down:
            return

        self._down = True

        if not at_exit:
            atexit.unregister(self._shutdown_at_exit)

        try:
            self._stop_services()
        finally:
            self._registry.clear()

            if self._info is not None:
                registry.unregister(self._info.id)

    def _stop_services(self) -> None:
        self._rpc.close()
        self._recorder.stop_all()
        self._input.mouse.cancel_quick_presses()
        self._highlighter.close()
        self._app_control.stop_spies()
        self._restore_message_handler()

    def _restore_message_handler(self) -> None:
        if self._handler_installed:
            self._handler_installed = False
            QtCore.qInstallMessageHandler(self._previous_handler)

    def _windows_info(self, app: QtWidgets.QApplication | None) -> InstanceDescription:
        """Return the instance info with the current window titles."""
        active = active_window(app) if app is not None else None
        windows = [
            w.windowTitle()
            for w in (top_level_widgets(app) if app is not None else [])
            if w.isVisible()
        ]
        windows += [w.title() for w in _quick.quick_windows() if w.isVisible()]
        info: InstanceInfoReply = self._info.public() if self._info else {}
        info["windows"] = [t for t in windows if t]
        info["active_window"] = active.windowTitle() if active is not None else None

        return info

    def _instance_info(self) -> InstanceInfoReply:
        app = running_app()

        return self._windows_info(app)

    def _dispatch(self, method: str, params: JsonObject) -> object:
        if method == "ping":
            return "pong"

        if method == "instance_info":
            return self._instance_info()

        if method == "snapshot":
            return call_with_params(self._introspector.snapshot, params)

        if method == "screenshot":
            return call_with_params(self._screenshotter.screenshot, params)

        if method == "widget_details":
            return call_with_params(self._introspector.widget_details, params)

        if method == "click":
            return call_with_params(self._interactor.click, params)

        if method == "type_text":
            return call_with_params(self._interactor.type_text, params)

        if method == "key_press":
            return call_with_params(self._interactor.key_press, params)

        if method == "set_property":
            return call_with_params(self._interactor.set_property, params)

        if method == "invoke_slot":
            return call_with_params(self._interactor.invoke_slot, params)

        if method == "wait_for":
            return call_with_params(self._interactor.wait_for, params)

        if method == "get_text":
            return call_with_params(self._interactor.get_text, params)

        if method == "trigger_action":
            return call_with_params(self._interactor.trigger_action, params)

        if method == "list_windows":
            return call_with_params(self._introspector.list_windows, params)

        if method == "object_tree":
            return call_with_params(self._introspector.object_tree, params)

        if method == "active_popup":
            return self._introspector.active_popup()

        if method == "menu_items":
            return call_with_params(self._introspector.menu_items, params)

        if method == "scene_snapshot":
            return call_with_params(self._scene_inspector.scene_snapshot, params)

        if method == "scene_item_details":
            return call_with_params(self._scene_inspector.scene_item_details, params)

        if method == "vtk_scene_info":
            return call_with_params(self._vtk_inspector.vtk_scene_info, params)

        if method == "vtk_screenshot":
            return call_with_params(self._vtk_inspector.vtk_screenshot, params)

        if method == "qt_messages":
            return call_with_params(self._get_messages, params)

        if method == "thread_check":
            return self._thread_inspector.thread_check()

        if method == "signals":
            return call_with_params(self._api_inspector.signals, params)

        if method == "layout_check":
            return self._layout_inspector.layout_check()

        if method == "find_widget":
            return call_with_params(self._introspector.find_widget, params)

        if method == "find_semantic":
            return call_with_params(self._finder.find, params)

        if method == "find_target":
            return call_with_params(self._finder.find_target, params)

        if method == "record_start":
            return call_with_params(self._recorder.record_start, params)

        if method == "record_stop":
            return call_with_params(self._recorder.record_stop, params)

        if method == "window_control":
            return call_with_params(self._windows.window, params)

        if method == "resize_sweep":
            return call_with_params(self._windows.resize_sweep, params)

        if method == "find_min_size":
            return call_with_params(self._windows.find_min_size, params)

        if method == "dock_control":
            return call_with_params(self._windows.dock, params)

        if method == "environment":
            return call_with_params(self._environment.set_environment, params)

        if method == "environment_state":
            return self._environment.state()

        if method == "batch":
            return call_with_params(self._batch, params)

        if method == "find_relative":
            return call_with_params(self._spatial.find_relative, params)

        if method == "neighbors":
            return call_with_params(self._spatial.neighbors, params)

        if method == "describe_layout":
            return call_with_params(self._spatial.describe_layout, params)

        if method == "occlusion":
            return call_with_params(self._spatial.occlusion, params)

        if method == "screenshot_annotated":
            return call_with_params(self._spatial.screenshot_annotated, params)

        if method in self._input.methods:
            return call_with_params(self._input.methods[method], params)

        if method == "set_value":
            return call_with_params(self._widget_actions.set_value, params)

        if method == "container":
            return call_with_params(self._widget_actions.container, params)

        if method == "menu_path":
            return call_with_params(self._widget_actions.menu_path, params)

        if method == "read_hint":
            return call_with_params(self._widget_actions.read_hint, params)

        if method == "item_view":
            return call_with_params(self._item_views.item_view, params)

        if method == "dialog":
            return call_with_params(self._dialogs.dialog, params)

        if method == "graphics":
            return call_with_params(self._graphics_qml.graphics, params)

        if method == "qml_items":
            return call_with_params(self._graphics_qml.qml_items, params)

        if method == "qml_property":
            return call_with_params(self._graphics_qml.qml_property, params)

        if method == "expect":
            return call_with_params(self._expectations.expect, params)

        if method == "wait_until":
            return call_with_params(self._waiter.wait_until, params)

        if method == "visual_diff":
            return call_with_params(self._visual_regression.visual_diff, params)

        if method == "trace_start":
            return call_with_params(self._trace_recorder.trace_start, params)

        if method == "trace_capture":
            return call_with_params(self._trace_recorder.trace_capture, params)

        if method == "trace_stop":
            return call_with_params(self._trace_recorder.trace_stop, params)

        if method == "highlight":
            return call_with_params(self._highlighter.highlight, params)

        if method == "highlight_stop":
            return call_with_params(self._highlighter.highlight_stop, params)

        if method == "generate_locator":
            return call_with_params(self._locators.generate_locator, params)

        if method == "resolve_locator":
            return call_with_params(self._locators.resolve_locator, params)

        if method == "accessibility_audit":
            return self._accessibility_auditor.audit()

        if method == "timing_event_loop_latency":
            return call_with_params(self._timing_probe.event_loop_latency, params)

        if method == "timing_paint_time":
            return call_with_params(self._timing_probe.paint_time, params)

        if method == "eval":
            return call_with_params(self._evaluator.run, params)

        if method in _APP_CONTROL_METHODS and hasattr(self._app_control, method):
            return call_with_params(getattr(self._app_control, method), params)

        if method in _DCC_METHODS and hasattr(dcc, _DCC_METHODS[method]):
            return call_with_params(getattr(dcc, _DCC_METHODS[method]), params)

        raise ValueError(f"Unknown method: {method}")

    def _dispatch_guarded(self, method: str, params: JsonObject) -> object:
        """Entry point for the RPC server and ``batch()``: auto-wait, then dispatch.

        Keeps the auto-wait wiring (visible/enabled/stable before an input/action method)
        in one place instead of duplicated per method.
        """
        _check_durations(params)
        self._require_live_refs(method, params)
        self._auto_waiter.ensure_ready(method, params)
        # The auto-wait pumps the event loop, so the target may have died meanwhile.
        self._require_live_refs(method, params)

        try:
            return self._dispatch(method, params)
        except (RuntimeError, TimeoutError) as exc:
            # A wait or input loop spins the event loop and a timer can destroy the target
            # mid-call; Qt then reports "C++ object already deleted" or a plain timeout.
            logger.debug(
                "'%s' failed ('%s'); checking whether its refs were destroyed", method, exc
            )
            self._require_live_refs(method, params, cause=exc)

            raise

    def _require_live_refs(
        self, method: str, params: JsonObject, cause: BaseException | None = None
    ) -> None:
        """Raise the stale-ref ``ValueError`` when a ref in ``params`` is missing or destroyed."""
        refs = _referenced_refs(method, params)

        for ref in refs:
            try:
                self._registry.resolve_or_raise(ref)
            except ValueError as stale:
                raise stale from cause

    def _batch(self, steps: JsonList) -> BatchReply:
        """Execute multiple RPC methods sequentially in one round trip."""
        results: list[BatchResult] = []

        for i, step in enumerate(steps):
            if not isinstance(step, Mapping):
                results.append({"ok": False, "error": "Each batch step must be an object"})

                return {"results": results, "completed": i, "failed_at": i}

            method = step.get("method")
            raw_params = step.get("params") or {}
            params = dict(raw_params) if isinstance(raw_params, Mapping) else {}
            wait_ms = step.get("wait_ms", 0)

            if not method or not isinstance(method, str):
                results.append({"ok": False, "error": "Missing 'method' in step"})

                return {"results": results, "completed": i, "failed_at": i}

            if method == "batch":
                results.append({"ok": False, "error": "Nested batch not allowed"})

                return {"results": results, "completed": i, "failed_at": i}

            try:
                _check_duration("wait_ms", wait_ms)

                if method == "wait":
                    _check_duration("ms", params.get("ms", 0))
                    ms = json_int(params.get("ms", 0))
                    _check_duration("ms", ms)
                    _process_events_for(ms)
                    results.append({"ok": True, "result": {"waited_ms": ms}})
                else:
                    outcome = self._dispatch_guarded(method, params)
                    results.append({"ok": True, "result": as_json(outcome)})
            except Exception as exc:
                results.append({"ok": False, "error": str(exc)})

                return {"results": results, "completed": i, "failed_at": i}

            if isinstance(wait_ms, (int, float)) and not isinstance(wait_ms, bool) and wait_ms > 0:
                _process_events_for(int(wait_ms))

        return {"results": results, "completed": len(steps), "failed_at": None}


def _check_duration(name: str, value: JSON) -> None:
    """Raise ``ValueError`` when a number ``value`` is not a usable wait (see ``_MAX_WAIT_MS``)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return

    if not math.isfinite(value) or not 0 <= value <= _MAX_WAIT_MS:
        raise ValueError(f"{name} must be between 0 and {_MAX_WAIT_MS} ms, got {value}")


def _check_durations(params: JsonObject) -> None:
    """Apply the wait policy to every wait or delay parameter of a call."""
    for name in _DURATION_PARAMS:
        _check_duration(name, params.get(name))


def _referenced_refs(method: str, params: JsonObject) -> list[str]:
    """Collect every widget ref that the parameters name."""
    refs: list[str] = []

    for key in REF_PARAM_KEYS:
        ref = params.get(key)

        if isinstance(ref, str) and ref:
            refs.append(ref)

    for key in DRAG_TARGET_KEYS if method in ("drag", "drop") else ():
        target = params.get(key)
        ref = target.get(REF_KEY) if isinstance(target, dict) else target

        if isinstance(ref, str) and ref:
            refs.append(ref)

    return refs


def _process_events_for(ms: int) -> None:
    """Process Qt events for the given number of milliseconds."""
    app = running_app()
    deadline = time.monotonic() + ms / 1000.0

    while time.monotonic() < deadline:
        if app:
            app.processEvents()

        remaining = deadline - time.monotonic()

        if remaining > 0:
            _QThread.msleep(min(50, max(1, int(remaining * 1000))))


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.]+", "-", text).strip("-").lower() or "qt-app"


def _resolve_name(explicit: str | None, app: object) -> str:
    """Human-friendly instance name: explicit > $QTPY_MCP_NAME > app name > executable."""
    candidate = explicit or os.environ.get("QTPY_MCP_NAME") or ""

    if not candidate and app is not None:
        candidate = str(QtCore.QCoreApplication.applicationName() or "")

        if not candidate:
            candidate = Path(str(QtCore.QCoreApplication.applicationFilePath())).stem

    return _slug(candidate)


def install(port: int | None = None, name: str | None = None) -> Probe | None:
    """Attach probe to the running QApplication.

    ``port`` defaults to ``$QTPY_MCP_PORT`` or a free port (several apps can each run a
    probe; the MCP server finds them through the registry). ``name`` labels this
    instance (default: ``$QTPY_MCP_NAME``, the application name, or the executable).

    Idempotent: returns existing probe if already installed.
    Returns None if no QApplication is running or if the server fails to start.
    """
    app = running_app()

    if app is None:
        return None

    # Zero is a valid value here, not the same as None.
    if port is None:  # colint: ignore[API-006]
        port = int(os.environ.get("QTPY_MCP_PORT", str(_DEFAULT_PORT)))

    for child in app.children():
        if isinstance(child, Probe):
            if not child.is_down:
                return child

            # A probe that was shut down (host exit, tests) is dead: its server is closed, so
            # hand back a fresh one instead of the corpse.
            child.setParent(None)
            child.deleteLater()

            continue

        if child.objectName() == _PROBE_OBJECT_NAME:
            # A probe whose wrapper was recreated by the binding is not an instance of ``Probe``.
            return child  # type: ignore[return-value]

    probe = Probe(app, port, name)

    if not probe.start():
        probe.setParent(None)
        probe.deleteLater()

        return None

    return probe


def _auto_hook() -> None:
    """If QTPY_MCP_PROBE=1, patch QApplication to auto-install probe on creation."""
    if os.environ.get("QTPY_MCP_PROBE") != "1":
        return

    hook_flag = "_qtpy_mcp_probe_hooked"

    if hasattr(_QApplication, hook_flag) and getattr(_QApplication, hook_flag):
        return

    setattr(_QApplication, hook_flag, True)

    _original_init = _QApplication.__init__

    def _patched_init(self: _QApplication, *args: object, **kwargs: object) -> None:
        _original_init(self, *args, **kwargs)  # type: ignore[call-overload]
        install()

    _QApplication.__init__ = _patched_init  # type: ignore[method-assign]

    if running_app() is not None:
        install()


# Uses, or must run after, a definition above it, so it cannot move up.
_auto_hook()  # colint: ignore[STY-004]
