"""Drive widgets and QML that live in *this* process: no subprocess, socket or desktop.

``QtClient.connect`` talks to a probe in another process. A unit test that builds its widgets
itself (the way most Qt tests do) has no other process, so :class:`InProcessQtClient` calls the
probe's dispatcher directly on the calling thread. The calls are the same ones a remote client
makes (``find_widget``, ``click``, ``keys``, ``expect``, ``screenshot``, ...), with the same
replies and errors, so a test written against one runs against the other.

It is headless by default: when no ``QApplication`` exists yet, one is created on the
``offscreen`` Qt platform, which shows no window, never takes the desktop's focus and sends no
real input (see ``QTPY_MCP_HEADLESS``). Use it from the thread that owns the ``QApplication``::

    from qtpy_mcp.client.inprocess import InProcessQtClient

    def test_counter(qapp) -> None:
        window = build_main_window()
        window.show()
        with InProcessQtClient.create() as qt:
            button = qt.find_widget(object_name="IncrementButton")["widgets"][0]["ref"]
            qt.click(button)

A few tools need a visible top-level window (a widget must be ``show()``n, or a ``QQuickView``
visible): ``screenshot``, ``record_*``, ``find_widget`` with ``visible_only`` and anything that
hit-tests or waits for a paint. Tools that need a real desktop (``input_mode="os"``, native
dialogs, the system tray) say so in their errors. ``docs/HEADLESS.md`` has the full list.
"""

from __future__ import annotations

import json
import os
from collections.abc import Coroutine
from types import TracebackType
from typing import TYPE_CHECKING, TypeVar

from qtpy_mcp.client._async import AsyncQtClient
from qtpy_mcp.client._sync import QtClient
from qtpy_mcp.client.errors import QtClientError
from qtpy_mcp.client.launcher import headless_default
from qtpy_mcp.json_types import JSON
from qtpy_mcp.untyped import ProbeResult

if TYPE_CHECKING:
    from qtpy_mcp.probe import Probe

__all__ = ["InProcessAsyncClient", "InProcessQtClient"]

_T = TypeVar("_T")

# The QApplication this module created, kept alive: PyQt destroys an unreferenced one at once.
_owned_app: object | None = None


class InProcessAsyncClient(AsyncQtClient):
    """:class:`AsyncQtClient` whose ``call`` runs the probe method right here.

    It never awaits anything real, so it is safe to drive from :class:`InProcessQtClient`'s
    inline runner as well as from an ``async`` test.
    """

    def __init__(self, probe: Probe) -> None:
        """Call the given probe directly instead of over a socket."""
        self.instance_id = "in-process"
        self._probe = probe

    async def call(self, method: str, /, **params: JSON) -> ProbeResult:
        """Run one probe RPC method in this process."""
        try:
            result = self._probe._dispatch_guarded(method, dict(params))
        except Exception as exc:  # same boundary as the RPC server: every handler failure
            raise QtClientError(f"Probe error: {exc}") from exc

        # The wire path serializes the reply; do the same so both clients return the same shapes.
        parsed: ProbeResult = json.loads(json.dumps(result, default=str))

        return parsed

    async def close(self) -> None:
        """Shut the probe down and delete it, so closed clients leave nothing on the app."""
        self._probe.shutdown()
        self._probe.setParent(None)
        self._probe.deleteLater()


class _InlineLoop:
    """Runs a coroutine that never suspends to completion on the calling thread."""

    def run(self, coro: Coroutine[object, object, _T]) -> _T:
        try:
            coro.send(None)
        except StopIteration as done:
            result: _T = done.value

            return result

        coro.close()

        raise RuntimeError("an in-process call tried to wait on something; it must not suspend")

    def close(self) -> None:
        """Nothing to stop: there is no background thread."""


class InProcessQtClient(QtClient):
    """Synchronous probe client for widgets and QML in the calling process."""

    def __init__(self, probe: Probe) -> None:
        """Wrap the in-process async client around the probe."""
        self._probe = probe
        super().__init__(InProcessAsyncClient(probe), _InlineLoop())  # type: ignore[arg-type]

    @classmethod
    def create(cls, headless: bool | None = None) -> InProcessQtClient:
        """Attach a server-less probe to the running ``QApplication`` (created if there is none).

        ``headless`` (default: on, unless ``QTPY_MCP_HEADLESS=0``) only matters when this
        call has to create the ``QApplication``: it then uses the ``offscreen`` platform
        unless ``QT_QPA_PLATFORM`` is already set.
        """
        # NOTE: Qt is optional; this module must load without it.
        from qtpy_mcp.probe import Probe, QtWidgets, running_app

        app = running_app()

        if app is None:
            # False is a valid value here, not the same as None.
            if (
                headless_default(True) if headless is None else headless  # colint: ignore[API-006]
            ) and (  # colint: ignore[API-006]
                "QT_QPA_PLATFORM" not in os.environ
            ):
                os.environ["QT_QPA_PLATFORM"] = "offscreen"

            global _owned_app
            app = _owned_app = QtWidgets.QApplication([])

        return cls(Probe(app, port=0))

    @property
    def probe(self) -> Probe:
        """The probe behind this client, for tests that want to look inside."""
        return self._probe

    def __enter__(self) -> InProcessQtClient:
        """Return the client itself."""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Close the client."""
        self.close()
