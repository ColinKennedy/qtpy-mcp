"""Recorder and code generation: record probe calls, emit a runnable pytest file.

Like ``playwright codegen``, much smaller. A :class:`Recorder` collects ``method``/``params``
pairs, the same ``(method, params)`` shape ``QtClient.call`` takes and the probe's own
dispatch table uses, so no new action format is invented.

Refs (``w12``) are per-session, so they are never written into a generated test. Whoever
records (the ``qt_codegen`` MCP tool, or your own code) attaches a *locator* to each call
for every ref parameter (see :mod:`qtpy_mcp.locator_types`), and the generated test
re-resolves it with :func:`locate` when it runs, so it keeps working after a restart or after
widgets move, as long as the locator's name or text still identifies the widget.

``emit_pytest_file`` writes the calls as a pytest function using the ``qtpy_mcp_launch``
fixture from ``qtpy_mcp.pytest_plugin`` and ``qtpy_mcp.client``, so the result runs with no
LLM or MCP server involved.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from qtpy_mcp.client._sync import QtClient
from qtpy_mcp.client.errors import QtClientError
from qtpy_mcp.locator_types import Locator, ResolveResult

__all__ = [
    "LocatorError",
    "RecordedCall",
    "Recorder",
    "emit_pytest_file",
    "emit_pytest_source",
    "locate",
]

JsonValue = str | int | float | bool | None | list["JsonValue"] | dict[str, "JsonValue"]
"""What a recorded call's parameters may hold: whatever survives a JSON round trip."""

DEFAULT_LOCATE_TIMEOUT_SECONDS = 5.0
LOCATE_POLL_SECONDS = 0.1


class LocatorError(QtClientError):
    """A locator matched no widget (after waiting), or more than one."""


def locate(
    qt: QtClient,
    locator: Locator,
    *,
    timeout: float = DEFAULT_LOCATE_TIMEOUT_SECONDS,
    visible_only: bool = True,
) -> str:
    """Resolve ``locator`` to a ref in the app ``qt`` is connected to.

    Waits up to ``timeout`` seconds for exactly one widget to match (an app is often still
    building its UI right after launch), then raises :class:`LocatorError` saying how many
    matched. The returned ref is valid for this session only, so call this again rather than
    keeping the ref.
    """
    deadline = time.monotonic() + timeout
    while True:
        result: ResolveResult = qt.call(
            "resolve_locator", locator=locator, visible_only=visible_only
        )
        if result["count"] == 1 or time.monotonic() >= deadline:
            break
        time.sleep(LOCATE_POLL_SECONDS)
    if result["count"] != 1:
        raise LocatorError(
            f"Locator {json.dumps(locator, sort_keys=True)} matched {result['count']} widgets, "
            f"expected exactly 1. Regenerate it with qt_generate_locator or give the widget "
            f"an objectName."
        )
    return result["refs"][0]


@dataclass
class RecordedCall:
    """One recorded probe RPC call. ``method``/``params`` match ``QtClient.call`` exactly.

    ``locators`` maps a parameter name (normally ``"ref"``) to the locator that replaces its
    value in generated code. ``expect_text`` turns a recorded ``get_text`` into an assertion.
    """

    method: str
    params: dict[str, JsonValue]
    note: str = ""
    locators: dict[str, Locator] = field(default_factory=dict)
    expect_text: str | None = None


@dataclass
class Recorder:
    """Records a sequence of actions for later codegen. Not a client itself: wrap one.

    Usage::

        rec = Recorder()
        qt = QtClient.connect()
        ref = qt.find_widget(text="Save")["widgets"][0]["ref"]
        locator = qt.call("generate_locator", ref=ref)["locator"]
        rec.record("click", {"ref": ref}, locators={"ref": locator})
        qt.click(ref)
        emit_pytest_file(rec, Path("test_recorded.py"), app_command=[sys.executable, "app.py"])
    """

    calls: list[RecordedCall] = field(default_factory=list)

    def record(
        self,
        method: str,
        params: dict[str, JsonValue] | None = None,
        note: str = "",
        locators: dict[str, Locator] | None = None,
        expect_text: str | None = None,
    ) -> None:
        """Append one call to the recording, in call order."""
        self.calls.append(
            RecordedCall(
                method=method,
                params=dict(params or {}),
                note=note,
                locators=dict(locators or {}),
                expect_text=expect_text,
            )
        )

    def clear(self) -> None:
        """Discard everything recorded so far."""
        self.calls.clear()


class _Constants:
    """Names for locator constants at the top of a generated file, one per distinct locator."""

    def __init__(self) -> None:
        self._by_key: dict[str, str] = {}
        self._source: dict[str, Locator] = {}

    def name_for(self, locator: Locator) -> str:
        key = json.dumps(locator, sort_keys=True)
        if key not in self._by_key:
            base = _constant_base(locator)
            name, n = base, 2
            while name in self._source:
                name, n = f"{base}_{n}", n + 1
            self._by_key[key] = name
            self._source[name] = locator
        return self._by_key[key]

    def lines(self) -> list[str]:
        out: list[str] = []
        for name, locator in self._source.items():
            out.append(f"{name}: Locator = {_literal(locator)}")
        return out


def _constant_base(locator: Locator) -> str:
    label = (
        locator.get("object_name")
        or locator.get("accessible_name")
        or locator.get("text")
        or locator.get("class_name")
        or "widget"
    )
    ident = re.sub(r"[^0-9A-Za-z]+", "_", label).strip("_").upper() or "WIDGET"
    return f"_{ident}" if ident[0].isdigit() else ident


def _literal(value: object) -> str:
    """Python source for a JSON-like value (``repr`` works since JSON maps onto literals)."""
    return repr(value)


def _call_lines(call: RecordedCall, constants: _Constants, indent: str) -> list[str]:
    lines = []
    if call.note:
        lines.append(f"{indent}# {call.note}")
    args: list[str] = []
    for key, value in call.params.items():
        if key in call.locators:
            args.append(f"{key}=locate(qt, {constants.name_for(call.locators[key])})")
        else:
            args.append(f"{key}={_literal(value)}")
    call_src = f"qt.call({call.method!r}{''.join(', ' + a for a in args)})"
    if call.expect_text is not None:
        lines.append(f'{indent}assert {call_src}["text"] == {call.expect_text!r}')
    else:
        lines.append(f"{indent}{call_src}")
    return lines


def emit_pytest_source(
    recorder: Recorder,
    *,
    app_command: list[str] | str,
    test_name: str = "test_recorded",
) -> str:
    """The source of a pytest file that replays ``recorder``'s calls against ``app_command``."""
    constants = _Constants()
    body: list[str] = []
    for call in recorder.calls:
        body.extend(_call_lines(call, constants, indent="    "))
    lines = [
        '"""Generated by qtpy_mcp.client.codegen. Edit freely."""',
        "",
        "from __future__ import annotations",
        "",
        "from collections.abc import Callable",
        "",
        "from qtpy_mcp.client import QtClient",
        "from qtpy_mcp.client.codegen import locate",
        "from qtpy_mcp.locator_types import Locator",
        "",
    ]
    const_lines = constants.lines()
    if const_lines:
        lines.extend(const_lines)
        lines.append("")
    lines.extend(
        [
            "",
            f"def {test_name}(qtpy_mcp_launch: Callable[..., QtClient]) -> None:",
            f"    qt = qtpy_mcp_launch({app_command!r})",
            *body,
            "",
        ]
    )
    return "\n".join(lines)


def emit_pytest_file(
    recorder: Recorder,
    path: Path,
    *,
    app_command: list[str] | str,
    test_name: str = "test_recorded",
) -> Path:
    """Write a runnable pytest file that replays ``recorder``'s calls against ``app_command``.

    The emitted test takes the ``qtpy_mcp_launch`` fixture (registered by
    ``qtpy_mcp.pytest_plugin``) to start ``app_command``, attach, and close automatically;
    it needs no LLM and no MCP server to run, only ``pytest`` with ``qtpy-mcp`` installed.
    Widgets are found through locators, never refs. It is a starting point meant to be
    edited: add assertions (``qt.get_text(...)``, ``qt.find_widget(...)``) between steps.
    """
    path.write_text(
        emit_pytest_source(recorder, app_command=app_command, test_name=test_name),
        encoding="utf-8",
    )
    return path
