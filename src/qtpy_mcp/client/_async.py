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
from typing import Any, cast

from qtpy_mcp.client.errors import QtClientError
from qtpy_mcp.server.instances import InstanceError, InstanceManager
from qtpy_mcp.server.probe_client import ProbeConnectionError, ProbeError
from qtpy_mcp.types import (
    FindResult,
    IssueReport,
    ObjectTreeResult,
    SnapshotResult,
    TextResult,
)

__all__ = ["AsyncQtClient"]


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

    async def call(self, method: str, **params: Any) -> Any:
        """Call any probe RPC method by name, e.g. ``await client.call("ping")``."""
        try:
            probe = await self._manager.client(self.instance_id)
            return await probe.call(method, params)
        except InstanceError as exc:
            raise QtClientError(str(exc)) from exc
        except (ProbeConnectionError, ProbeError) as exc:
            raise QtClientError(str(exc)) from exc

    async def _call_dict(self, method: str, **params: Any) -> dict[str, Any]:
        """Like :meth:`call`, typed for methods whose result is a JSON object."""
        return cast("dict[str, Any]", await self.call(method, **params))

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
    ) -> SnapshotResult:
        """Full widget tree (see ``qtpy_mcp.probe.introspector.Introspector.snapshot``)."""
        params: dict[str, Any] = {"max_depth": max_depth, "skip_hidden": skip_hidden}
        if root_ref:
            params["root_ref"] = root_ref
        return cast("SnapshotResult", await self.call("snapshot", **params))

    async def find_widget(
        self,
        pattern: str = "",
        class_name: str = "",
        object_name: str = "",
        text: str = "",
        root_ref: str | None = None,
        visible_only: bool = True,
        max_results: int = 20,
    ) -> FindResult:
        """Search the widget tree; returns ``{"widgets": [...], "count": N}`` with refs."""
        params: dict[str, Any] = {
            "pattern": pattern,
            "class_name": class_name,
            "object_name": object_name,
            "text": text,
            "visible_only": visible_only,
            "max_results": max_results,
        }
        if root_ref:
            params["root_ref"] = root_ref
        return cast("FindResult", await self.call("find_widget", **params))

    async def widget_details(self, ref: str) -> dict[str, Any]:
        """All properties, geometry and parent chain for one widget."""
        return await self._call_dict("widget_details", ref=ref)

    async def click(
        self,
        ref: str,
        button: str = "left",
        modifiers: list[str] | None = None,
        position: list[int] | None = None,
    ) -> None:
        """Click a widget by ref (``button``: left/right/middle)."""
        params: dict[str, Any] = {"ref": ref, "button": button}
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
        params: dict[str, Any] = {"key": key}
        if ref:
            params["ref"] = ref
        await self.call("key_press", **params)

    async def get_text(self, ref: str) -> TextResult:
        """Text content of a text/input widget: ``{"text": ..., "length": ..., ...}``."""
        return cast("TextResult", await self.call("get_text", ref=ref))

    async def set_property(self, ref: str, property_name: str, value: Any) -> dict[str, Any]:
        """Set a Qt property on a widget; returns ``{"old_value": ...}``."""
        return await self._call_dict(
            "set_property", ref=ref, property_name=property_name, value=value
        )

    async def invoke_slot(
        self, ref: str, method_name: str, args: list[Any] | None = None
    ) -> dict[str, Any]:
        """Call a slot/method on a QObject by ref with JSON ``args``.

        Returns ``{"ok", "result", "result_type", "lossy"}``.
        """
        params: dict[str, Any] = {"ref": ref, "method_name": method_name}
        if args:
            params["args"] = args
        return await self._call_dict("invoke_slot", **params)

    async def trigger_action(
        self, ref: str, action_text: str | None = None, action_index: int | None = None
    ) -> dict[str, Any]:
        """Trigger a menu/toolbar action on ``ref`` by its text or index."""
        if (action_text is None) == (action_index is None):
            raise QtClientError("Provide exactly one of action_text or action_index")
        params: dict[str, Any] = {"ref": ref}
        if action_text is not None:
            params["action_text"] = action_text
        if action_index is not None:
            params["action_index"] = action_index
        return await self._call_dict("trigger_action", **params)

    async def wait_for(
        self,
        condition: str,
        timeout_ms: int = 5000,
        object_name: str | None = None,
        ref: str | None = None,
        property_name: str | None = None,
        value: Any = None,
    ) -> dict[str, Any]:
        """Wait for a UI state change (``'widget_visible'``, ``'property_equals'``, ...)."""
        params: dict[str, Any] = {"condition": condition, "timeout_ms": timeout_ms}
        if object_name:
            params["object_name"] = object_name
        if ref:
            params["ref"] = ref
        if property_name:
            params["property_name"] = property_name
        if value is not None:
            params["value"] = value
        return await self._call_dict("wait_for", **params)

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
        params: dict[str, Any] = {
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

    async def list_windows(self, skip_hidden: bool = True) -> dict[str, Any]:
        """All top-level windows and their types."""
        return await self._call_dict("list_windows", skip_hidden=skip_hidden)

    async def object_tree(
        self, root_ref: str | None = None, max_depth: int = 10
    ) -> ObjectTreeResult:
        """Full QObject parent-child tree (not just visible widgets)."""
        params: dict[str, Any] = {"max_depth": max_depth}
        if root_ref:
            params["root_ref"] = root_ref
        return cast("ObjectTreeResult", await self.call("object_tree", **params))

    async def active_popup(self) -> dict[str, Any]:
        """Any active popup/modal dialog widget."""
        return await self._call_dict("active_popup")

    async def menu_items(self, ref: str) -> dict[str, Any]:
        """Actions on a QMenu widget by ref."""
        return await self._call_dict("menu_items", ref=ref)

    async def qt_messages(self, level: str = "info") -> dict[str, Any]:
        """Captured Qt log messages at or above ``level``, then clears the buffer."""
        return await self._call_dict("qt_messages", level=level)

    async def thread_check(self) -> dict[str, Any]:
        """Thread affinity of every QObject (flags widgets on non-GUI threads)."""
        return await self._call_dict("thread_check")

    async def signals(self, ref: str) -> dict[str, Any]:
        """Signal connections on a QObject by ref."""
        return await self._call_dict("signals", ref=ref)

    async def layout_check(self) -> IssueReport:
        """Layout issues (zero-size, overlap, clipped text, ...) in the visible tree."""
        return cast("IssueReport", await self.call("layout_check"))

    async def scene_snapshot(self, ref: str) -> dict[str, Any]:
        """Items in a QGraphicsScene behind a QGraphicsView widget."""
        return await self._call_dict("scene_snapshot", ref=ref)

    async def instance_info(self) -> dict[str, Any]:
        """This instance's registry data plus its visible window titles."""
        return await self._call_dict("instance_info")
