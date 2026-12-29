"""Synchronous wrapper over :class:`AsyncQtClient`, for plain ``def test_...`` functions.

Runs one asyncio event loop on a background thread so the probe connection stays open
between calls (sockets belong to the loop that opened them), without requiring the calling
test function itself to be ``async``.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Coroutine
from types import TracebackType
from typing import TypeVar

from qtpy_mcp.client._async import AsyncQtClient
from qtpy_mcp.json_types import JSON, JsonList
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
from qtpy_mcp.server.instances import InstanceManager
from qtpy_mcp.untyped import ProbeResult

__all__ = ["QtClient"]

_T = TypeVar("_T")


class _LoopThread:
    """One asyncio event loop running forever on its own daemon thread."""

    def __init__(self) -> None:
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._thread.start()

    def run(self, coro: Coroutine[object, object, _T]) -> _T:
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result()

    def close(self) -> None:
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=5)
        self._loop.close()


class QtClient:
    """Synchronous probe client: same methods as :class:`AsyncQtClient`, blocking calls.

    Example::

        with QtClient.connect("PIPE-1234") as qt:
            found = qt.find_widget(text="Save")
            qt.click(found["widgets"][0]["ref"])
    """

    def __init__(self, async_client: AsyncQtClient, loop_thread: _LoopThread) -> None:
        self._async = async_client
        self._loop_thread = loop_thread

    @classmethod
    def connect(cls, instance: str | int | None = None) -> QtClient:
        """Resolve ``instance`` (pid, id, name or window-title words) and connect to it."""
        loop_thread = _LoopThread()

        try:
            async_client = loop_thread.run(
                AsyncQtClient.connect(instance, manager=InstanceManager())
            )
        except BaseException:
            loop_thread.close()

            raise

        return cls(async_client, loop_thread)

    @property
    def instance_id(self) -> str:
        return self._async.instance_id

    def call(self, method: str, /, **params: JSON) -> ProbeResult:
        """Call any probe RPC method by name, e.g. ``client.call("ping")``."""
        return self._loop_thread.run(self._async.call(method, **params))

    def close(self) -> None:
        """Close the underlying probe connection and stop the background event loop."""
        try:
            self._loop_thread.run(self._async.close())
        finally:
            self._loop_thread.close()

    def __enter__(self) -> QtClient:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    # --- typed wrappers, mirroring AsyncQtClient 1:1 -----------------------------------

    def snapshot(
        self, max_depth: int = 10, root_ref: str | None = None, skip_hidden: bool = False
    ) -> SnapshotReply:
        return self._loop_thread.run(self._async.snapshot(max_depth, root_ref, skip_hidden))

    def find_widget(
        self,
        pattern: str = "",
        class_name: str = "",
        object_name: str = "",
        text: str = "",
        root_ref: str | None = None,
        visible_only: bool = True,
        max_results: int = 20,
    ) -> FindWidgetReply:
        return self._loop_thread.run(
            self._async.find_widget(
                pattern, class_name, object_name, text, root_ref, visible_only, max_results
            )
        )

    def widget_details(self, ref: str) -> WidgetDetailsReply:
        return self._loop_thread.run(self._async.widget_details(ref))

    def click(
        self,
        ref: str,
        button: str = "left",
        modifiers: list[str] | None = None,
        position: list[int] | None = None,
    ) -> None:
        self._loop_thread.run(self._async.click(ref, button, modifiers, position))

    def type_text(
        self, ref: str, text: str, clear_first: bool = False, use_clipboard: bool = False
    ) -> None:
        self._loop_thread.run(self._async.type_text(ref, text, clear_first, use_clipboard))

    def key_press(self, key: str, ref: str | None = None) -> None:
        self._loop_thread.run(self._async.key_press(key, ref))

    def get_text(self, ref: str) -> GetTextReply:
        return self._loop_thread.run(self._async.get_text(ref))

    def set_property(self, ref: str, property_name: str, value: object) -> SetPropertyReply:
        return self._loop_thread.run(self._async.set_property(ref, property_name, value))

    def invoke_slot(self, ref: str, method_name: str, args: JsonList | None = None) -> InvokeResult:
        return self._loop_thread.run(self._async.invoke_slot(ref, method_name, args))

    def trigger_action(
        self, ref: str, action_text: str | None = None, action_index: int | None = None
    ) -> TriggerActionReply:
        return self._loop_thread.run(self._async.trigger_action(ref, action_text, action_index))

    def wait_for(
        self,
        condition: str,
        timeout_ms: int = 5000,
        object_name: str | None = None,
        ref: str | None = None,
        property_name: str | None = None,
        value: object = None,
    ) -> WaitReply:
        return self._loop_thread.run(
            self._async.wait_for(condition, timeout_ms, object_name, ref, property_name, value)
        )

    def screenshot(
        self,
        ref: str | None = None,
        full_window: bool = False,
        max_width: int = 1920,
        max_height: int = 1080,
        format: str = "png",
        quality: int = 80,
    ) -> bytes:
        return self._loop_thread.run(
            self._async.screenshot(ref, full_window, max_width, max_height, format, quality)
        )

    def list_windows(self, skip_hidden: bool = True) -> ListWindowsReply:
        return self._loop_thread.run(self._async.list_windows(skip_hidden))

    def object_tree(self, root_ref: str | None = None, max_depth: int = 10) -> ObjectTreeReply:
        return self._loop_thread.run(self._async.object_tree(root_ref, max_depth))

    def active_popup(self) -> ActivePopupReply:
        return self._loop_thread.run(self._async.active_popup())

    def menu_items(self, ref: str) -> MenuItemsReply:
        return self._loop_thread.run(self._async.menu_items(ref))

    def qt_messages(self, level: str = "info") -> MessagesReply:
        return self._loop_thread.run(self._async.qt_messages(level))

    def thread_check(self) -> ThreadCheckReply:
        return self._loop_thread.run(self._async.thread_check())

    def signals(self, ref: str) -> SignalsReply:
        return self._loop_thread.run(self._async.signals(ref))

    def layout_check(self) -> IssuesReply:
        return self._loop_thread.run(self._async.layout_check())

    def scene_snapshot(self, ref: str) -> SceneSnapshotReply:
        return self._loop_thread.run(self._async.scene_snapshot(ref))

    def instance_info(self) -> InstanceInfoReply:
        return self._loop_thread.run(self._async.instance_info())
