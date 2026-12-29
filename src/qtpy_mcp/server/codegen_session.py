"""Recording of an agent's tool calls into a :class:`~qtpy_mcp.client.codegen.Recorder`.

``qt_codegen(action="start")`` installs a :class:`CodegenSession` as the
:class:`~qtpy_mcp.server.probe_client.CallObserver` of every probe connection. Each action
call the agent makes (click, type, set a value, ...) is turned into a
:class:`~qtpy_mcp.client.codegen.RecordedCall` whose widget refs are replaced by locators
(asked from the probe at that moment, while the widget still exists). Reads are not
recorded, except ``get_text``, which becomes an assertion of the text it returned.

Only calls that succeed are recorded. Real user input (an event filter in the app) is not
recorded.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass

from mcp.server.mcpserver.exceptions import ToolError

from qtpy_mcp.client.codegen import JsonValue, RecordedCall, Recorder
from qtpy_mcp.json_types import JsonObject
from qtpy_mcp.locator_types import Locator, LocatorResult
from qtpy_mcp.server.probe_client import ProbeClient

_log = logging.getLogger(__name__)

__all__ = ["RECORDED_ACTIONS", "CodegenSession"]

RECORDED_ACTIONS = frozenset(
    {
        "click",
        "type_text",
        "key_press",
        "set_property",
        "invoke_slot",
        "trigger_action",
        "set_value",
        "mouse",
        "keys",
        "menu_path",
        "focus",
    }
)
"""Probe methods that change the app. ``get_text`` is also recorded, as an assertion."""

_ASSERTED_READS = frozenset({"get_text"})
_LOW_STABILITY_NOTE = (
    "low-stability locator ({strategy}): give this widget an objectName to make it robust"
)


class CodegenSession:
    """Collects recordable calls seen by :class:`ProbeClient` while it is installed."""

    def __init__(
        self, port: int | None = None, describe_port: Callable[[int], str] | None = None
    ) -> None:
        """Start with nothing recorded."""
        self.port = port
        """Record only the app listening on this port; ``None`` records every app."""
        self.recorder = Recorder()
        self.warnings: list[str] = []
        self.apps: dict[str, str] = {}
        """App name (``app1``, ...) -> description (instance id), in order of first use."""
        self._describe_port = describe_port
        self._app_by_port: dict[int, str] = {}
        self._staged: dict[int, list[_Staged]] = {}
        self._done: list[tuple[tuple[int, int], RecordedCall]] = []
        self._next_token = 0

    def _app_name(self, client: ProbeClient) -> str:
        """Stable name for the app behind ``client``, so one recording can span many apps."""
        name = self._app_by_port.get(client.port)

        if name is None:
            name = f"app{len(self._app_by_port) + 1}"
            self._app_by_port[client.port] = name
            described = self._describe_port(client.port) if self._describe_port else ""
            self.apps[name] = described or f"port {client.port}"

        return name

    def install(self) -> None:
        """Start observing probe calls."""
        ProbeClient.observer = self

    def uninstall(self) -> None:
        """Stop observing probe calls."""
        # Safe to call in any state is this function's contract.
        if ProbeClient.observer is self:  # colint: ignore[API-001]
            ProbeClient.observer = None

    async def _locator_for(self, client: ProbeClient, ref: str) -> tuple[Locator, str] | None:
        try:
            result: LocatorResult = await client.call("generate_locator", {"ref": ref})
        except ToolError as exc:
            message = f"Not recorded: no locator for ref {ref}: {exc}"
            _log.warning(message)
            self.warnings.append(message)

            return None

        note = ""

        if result["stability"] == "low":
            note = _LOW_STABILITY_NOTE.format(strategy=result["strategy"])

        return result["locator"], note

    async def _build(
        self, client: ProbeClient, method: str, params: JsonObject
    ) -> RecordedCall | None:
        locators: dict[str, Locator] = {}
        notes: list[str] = []
        ref = params.get("ref")

        if isinstance(ref, str) and ref:
            found = await self._locator_for(client, ref)

            if found is None:
                return None

            locators["ref"] = found[0]

            if found[1]:
                notes.append(found[1])

        recorded: dict[str, JsonValue] = dict(params.items())

        return RecordedCall(
            method=method,
            params=recorded,
            note="; ".join(notes),
            locators=locators,
            app=self._app_name(client),
        )

    async def before_call(self, client: ProbeClient, method: str, params: JsonObject) -> int | None:
        """Stage the locators for a call that is about to be made."""
        staged: list[_Staged] = []

        if self.port is not None and client.port != self.port:
            return None

        if method == "batch":
            steps = params.get("steps")

            for index, step in enumerate(steps if isinstance(steps, list) else []):
                if not isinstance(step, dict):
                    continue

                step_method = step.get("method")

                if step_method in RECORDED_ACTIONS or step_method in _ASSERTED_READS:
                    call = await self._build(client, step_method, step.get("params") or {})

                    if call is not None:
                        staged.append(_Staged(index, call))
        elif method in RECORDED_ACTIONS or method in _ASSERTED_READS:
            call = await self._build(client, method, params)

            if call is not None:
                staged.append(_Staged(None, call))

        if not staged:
            return None

        self._next_token += 1
        self._staged[self._next_token] = staged

        return self._next_token

    def after_call(self, token: int, result: object, ok: bool) -> None:
        """Record the staged step if the call succeeded."""
        staged = self._staged.pop(token, [])

        if not ok:
            return

        for position, item in enumerate(staged):
            step_result: JsonObject | None

            if item.step is None:
                step_result = result if isinstance(result, dict) else {}
            else:
                step_result = _batch_step_result(result, item.step)

            # An empty container is a value of its own here, not the same as None.
            if step_result is None:  # colint: ignore[API-006]
                continue  # batch step did not run or failed

            if item.call.method in _ASSERTED_READS:
                text = step_result.get("text")

                if not isinstance(text, str):
                    continue

                item.call.expect_text = text

            # Calls may run at once against different apps and finish out of order; keep
            # them in the order they were issued.
            self._done.append(((token, position), item.call))
            self._done.sort(key=lambda entry: entry[0])
            self.recorder.calls[:] = [call for _, call in self._done]


@dataclass
class _Staged:
    """A call built before sending; ``step`` is its index inside a ``batch`` (else ``None``)."""

    step: int | None
    call: RecordedCall


def _batch_step_result(result: object, step: int) -> JsonObject | None:
    """The result dict of batch step ``step`` if it ran and succeeded."""
    if not isinstance(result, dict):
        return None

    results = result.get("results")

    if not isinstance(results, list) or step >= len(results):
        return None

    entry = results[step]

    if not isinstance(entry, dict) or not entry.get("ok"):
        return None

    value = entry.get("result")

    return value if isinstance(value, dict) else {}
