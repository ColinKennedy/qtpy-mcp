"""Async, direct-TCP client for a probe's JSON-RPC server — no MCP protocol involved.

Speaks the same newline-delimited JSON-RPC wire protocol as
``qtpy_mcp.server.probe_client.ProbeClient`` (reused directly here) and the raw sockets in
``tests/test_multiprocess.py``. Instance discovery and matching reuse
``qtpy_mcp.server.instances.InstanceManager`` so a test can address an app the same way an
agent would — by pid, id, name or words from a window title — without any of this going
through an MCP server or the MCP protocol itself.
"""

from __future__ import annotations

import base64
from collections.abc import Callable
from typing import TypeVar

from qtpy_mcp.client.errors import QtClientError
from qtpy_mcp.json_types import JSON, JsonList, JsonObject, as_json, as_shape
from qtpy_mcp.reply_types import (
    ActivePopupReply,
    FindWidgetReply,
    GetTextReply,
    InstanceInfoReply,
    InvokeResult,
    IssuesReply,
    ListWindowsReply,
    MenuItemsReply,
    MessagesReply,
    ObjectTreeReply,
    SceneSnapshotReply,
    SetPropertyReply,
    SignalsReply,
    SnapshotReply,
    ThreadCheckReply,
    TriggerActionReply,
    WaitReply,
    WidgetDetailsReply,
)
from qtpy_mcp.server.instances import InstanceError, InstanceManager
from qtpy_mcp.server.probe_client import ProbeConnectionError, ProbeError
from qtpy_mcp.untyped import ProbeResult

__all__ = ["AsyncQtClient"]


_T = TypeVar("_T")


class AsyncQtClient:
    """One resolved, connected probe. Create with :meth:`AsyncQtClient.connect`.

    Exposes the probe's JSON-RPC methods as plain async methods, plus a generic
    :meth:`call` for anything not given a typed wrapper (see ``qtpy_mcp.probe.Probe``'s
    dispatch table for every method name).
    """

    def __init__(self, instance_id: str, manager: InstanceManager) -> None:
        self.instance_id = instance_id
        self._manager = manager

    @classmethod
    async def connect(
        cls, instance: str | int | None = None, *, manager: InstanceManager | None = None
    ) -> AsyncQtClient:
        """Resolve ``instance`` (pid, id, name or window-title words) and connect to it.

        With one app running, ``instance`` can be omitted. ``manager`` is normally left
        unset — pass one explicitly only to share a connection cache across several
        :class:`AsyncQtClient` instances.
        """
        mgr = manager or InstanceManager()
        try:
            info = await mgr.resolve(instance)
            await mgr.client(info.id)
        except InstanceError as exc:
            raise QtClientError(str(exc)) from exc
        except ProbeConnectionError as exc:
            raise QtClientError(str(exc)) from exc
        return cls(info.id, mgr)

    async def call(self, method: str, /, **params: JSON) -> ProbeResult:
        """Call any probe RPC method by name, e.g. ``await client.call("ping")``."""
        try:
            probe = await self._manager.client(self.instance_id)
            return await probe.call(method, params)
        except InstanceError as exc:
            raise QtClientError(str(exc)) from exc
        except (ProbeConnectionError, ProbeError) as exc:
            raise QtClientError(str(exc)) from exc

    async def _call_dict(self, method: str, **params: JSON) -> JsonObject:
        """Like :meth:`call`, typed for methods whose result is a JSON object."""
        result = await self.call(method, **params)
        if not isinstance(result, dict):
            raise QtClientError(f"{method} returned {type(result).__name__}, expected an object")
        return result

    async def _call_typed(self, shape: Callable[..., _T], method: str, **params: JSON) -> _T:
        """Like :meth:`_call_dict`, with the reply checked and typed as the ``TypedDict``."""
        return as_shape(shape, await self.call(method, **params), method)

    async def close(self) -> None:
        """Close the underlying probe connection(s) held by this client's manager."""
        await self._manager.aclose()

    async def __aenter__(self) -> AsyncQtClient:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.close()

    # --- typed wrappers over the probe's JSON-RPC methods ------------------------------

    async def snapshot(
        self, max_depth: int = 10, root_ref: str | None = None, skip_hidden: bool = False
    ) -> SnapshotReply:
        """Full widget tree (see ``qtpy_mcp.probe.introspector.Introspector.snapshot``)."""
        params: JsonObject = {"max_depth": max_depth, "skip_hidden": skip_hidden}
        if root_ref:
            params["root_ref"] = root_ref
        return await self._call_typed(SnapshotReply, "snapshot", **params)

    async def find_widget(
        self,
        pattern: str = "",
        class_name: str = "",
        object_name: str = "",
        text: str = "",
        root_ref: str | None = None,
        visible_only: bool = True,
        max_results: int = 20,
    ) -> FindWidgetReply:
        """Search the widget tree; returns ``{"widgets": [...], "count": N}`` with refs."""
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
        return await self._call_typed(FindWidgetReply, "find_widget", **params)

    async def widget_details(self, ref: str) -> WidgetDetailsReply:
        """All properties, geometry and parent chain for one widget."""
        return await self._call_typed(WidgetDetailsReply, "widget_details", ref=ref)

    async def click(
        self,
        ref: str,
        button: str = "left",
        modifiers: list[str] | None = None,
        position: list[int] | None = None,
    ) -> None:
        """Click a widget by ref (``button``: left/right/middle)."""
        params: JsonObject = {"ref": ref, "button": button}
        if modifiers:
            params["modifiers"] = modifiers
        if position:
            params["position"] = position
        await self.call("click", **params)

    async def type_text(
        self, ref: str, text: str, clear_first: bool = False, use_clipboard: bool = False
    ) -> None:
        """Type text into a widget by ref."""
        await self.call(
            "type_text", ref=ref, text=text, clear_first=clear_first, use_clipboard=use_clipboard
        )

    async def key_press(self, key: str, ref: str | None = None) -> None:
        """Send a key event (e.g. ``'Return'``, ``'Ctrl+S'``) to ``ref`` or the focused widget."""
        params: JsonObject = {"key": key}
        if ref:
            params["ref"] = ref
        await self.call("key_press", **params)

    async def get_text(self, ref: str) -> GetTextReply:
        """Text content of a text/input widget: ``{"text": ..., "length": ..., ...}``."""
        return await self._call_typed(GetTextReply, "get_text", ref=ref)

    async def set_property(self, ref: str, property_name: str, value: object) -> SetPropertyReply:
        """Set a Qt property on a widget; returns ``{"old_value": ...}``."""
        return await self._call_typed(
            SetPropertyReply,
            "set_property",
            ref=ref,
            property_name=property_name,
            value=as_json(value),
        )

    async def invoke_slot(
        self, ref: str, method_name: str, args: JsonList | None = None
    ) -> InvokeResult:
        """Call a slot/method on a QObject by ref with JSON ``args``.

        Returns ``{"ok", "result", "result_type", "lossy"}``.
        """
        params: JsonObject = {"ref": ref, "method_name": method_name}
        if args:
            params["args"] = args
        return await self._call_typed(InvokeResult, "invoke_slot", **params)

    async def trigger_action(
        self, ref: str, action_text: str | None = None, action_index: int | None = None
    ) -> TriggerActionReply:
        """Trigger a menu/toolbar action on ``ref`` by its text or index."""
        if (action_text is None) == (action_index is None):
            raise QtClientError("Provide exactly one of action_text or action_index")
        params: JsonObject = {"ref": ref}
        if action_text is not None:
            params["action_text"] = action_text
        if action_index is not None:
            params["action_index"] = action_index
        return await self._call_typed(TriggerActionReply, "trigger_action", **params)

    async def wait_for(
        self,
        condition: str,
        timeout_ms: int = 5000,
        object_name: str | None = None,
        ref: str | None = None,
        property_name: str | None = None,
        value: object = None,
    ) -> WaitReply:
        """Wait for a UI state change (``'widget_visible'``, ``'property_equals'``, ...)."""
        params: JsonObject = {"condition": condition, "timeout_ms": timeout_ms}
        if object_name:
            params["object_name"] = object_name
        if ref:
            params["ref"] = ref
        if property_name:
            params["property_name"] = property_name
        if value is not None:
            params["value"] = as_json(value)
        return await self._call_typed(WaitReply, "wait_for", **params)

    async def screenshot(
        self,
        ref: str | None = None,
        full_window: bool = False,
        max_width: int = 1920,
        max_height: int = 1080,
        format: str = "png",
        quality: int = 80,
    ) -> bytes:
        """Raw image bytes for a widget (``ref``) or the active window (default)."""
        params: JsonObject = {
            "max_width": max_width,
            "max_height": max_height,
            "format": format,
            "quality": quality,
        }
        if ref:
            params["ref"] = ref
        if full_window:
            params["full_window"] = full_window
        result = await self.call("screenshot", **params)
        return base64.b64decode(result["image"])

    async def list_windows(self, skip_hidden: bool = True) -> ListWindowsReply:
        """All top-level windows and their types."""
        return await self._call_typed(ListWindowsReply, "list_windows", skip_hidden=skip_hidden)

    async def object_tree(
        self, root_ref: str | None = None, max_depth: int = 10
    ) -> ObjectTreeReply:
        """Full QObject parent-child tree (not just visible widgets)."""
        params: JsonObject = {"max_depth": max_depth}
        if root_ref:
            params["root_ref"] = root_ref
        return await self._call_typed(ObjectTreeReply, "object_tree", **params)

    async def active_popup(self) -> ActivePopupReply:
        """Any active popup/modal dialog widget."""
        return await self._call_typed(ActivePopupReply, "active_popup")

    async def menu_items(self, ref: str) -> MenuItemsReply:
        """Actions on a QMenu widget by ref."""
        return await self._call_typed(MenuItemsReply, "menu_items", ref=ref)

    async def qt_messages(self, level: str = "info") -> MessagesReply:
        """Captured Qt log messages at or above ``level``, then clears the buffer."""
        return await self._call_typed(MessagesReply, "qt_messages", level=level)

    async def thread_check(self) -> ThreadCheckReply:
        """Thread affinity of every QObject (flags widgets on non-GUI threads)."""
        return await self._call_typed(ThreadCheckReply, "thread_check")

    async def signals(self, ref: str) -> SignalsReply:
        """Signal connections on a QObject by ref."""
        return await self._call_typed(SignalsReply, "signals", ref=ref)

    async def layout_check(self) -> IssuesReply:
        """Layout issues (zero-size, overlap, clipped text, ...) in the visible tree."""
        return await self._call_typed(IssuesReply, "layout_check")

    async def scene_snapshot(self, ref: str) -> SceneSnapshotReply:
        """Items in a QGraphicsScene behind a QGraphicsView widget."""
        return await self._call_typed(SceneSnapshotReply, "scene_snapshot", ref=ref)

    async def instance_info(self) -> InstanceInfoReply:
        """This instance's registry data plus its visible window titles."""
        return await self._call_typed(InstanceInfoReply, "instance_info")
