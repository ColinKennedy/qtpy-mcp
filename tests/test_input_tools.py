"""MCP wiring of the input tools: parameters reach the probe and results read well."""

from __future__ import annotations

from pathlib import Path

import pytest

from qtpy_mcp import registry
from qtpy_mcp.json_types import JSON, JsonObject, as_json
from qtpy_mcp.server import mcp_server
from qtpy_mcp.server.instances import InstanceManager
from tests import fakes
from tests.fakes import call, run

RESULTS: dict[str, JSON] = {
    "mouse": {
        "ok": True,
        "target": {"ref": "w3", "class": "QPushButton", "object_name": "Go", "point": [4, 5]},
        "chose": ["Export", "PNG"],
    },
    "scroll": {"ok": True, "scrolled": True, "after": {"x": 0, "y": 30}},
    "drag": {"ok": True, "method": "synthetic-drop", "accepted": True, "items": {"L": ["b", "a"]}},
    "keys": {"ok": True, "keys": ["Ctrl+S"], "focus": {"class": "QLineEdit", "object_name": "f"}},
    "focus": {
        "ok": True,
        "focus": {"class": "QLineEdit", "object_name": "b", "ref": "w2"},
        "path": [{"class": "QLineEdit", "object_name": "b", "ref": "w2"}],
        "active_window": "Main",
    },
}


class InputProbe(fakes.FakeProbe):
    """Fake probe that answers the input methods with canned results."""

    def _result(self, req: JsonObject) -> JSON:
        if req["method"] in RESULTS:
            return RESULTS[req["method"]]

        return as_json(super()._result(req))


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(registry._ENV_DIR, str(tmp_path / "reg"))
    monkeypatch.delenv("QTPY_MCP_PORT", raising=False)
    monkeypatch.setattr(mcp_server, "instance_manager", InstanceManager())
    monkeypatch.setattr(registry, "pid_alive", lambda pid: True)
    monkeypatch.setattr(fakes, "FakeProbe", InputProbe)


def _drive(tool: str, args: JsonObject) -> tuple[str, JSON]:
    async def main() -> tuple[str, JSON]:
        async with fakes.probes(("app", 4242)) as running:
            text, is_error = await call(tool, args)
            assert not is_error, text
            sent = [r for r in running[0].requests if r["method"] not in ("instance_info", "ping")]

            return text, sent[-1]["params"]

    return run(main)


def _assert_context_menu_call(params: JSON, text: str) -> None:
    """Assert the forwarded mouse options and the summary."""
    assert (
        {
            "ref": "w3",
            "action": "context_menu",
            "button": "left",
            "text": "x",
            "choose": "Export > PNG",
        }
    ) == params
    assert "chose=['Export', 'PNG']" in text
    assert "Go" in text


def test_mouse_tool_forwards_options_and_summarises() -> None:
    """``qt_mouse`` passes its options through and summarizes the chosen menu path."""
    text, params = _drive(
        "qt_mouse",
        {"ref": "w3", "action": "context_menu", "choose": "Export > PNG", "text": "x"},
    )
    _assert_context_menu_call(params, text)


def test_os_mode_is_only_sent_when_requested() -> None:
    """``input_mode="os"`` is forwarded when the caller asks for it."""
    _, params = _drive("qt_keys", {"keys": "Return", "input_mode": "os"})
    assert "os" == params["input_mode"]


def test_scroll_tool() -> None:
    """``qt_scroll`` forwards the delta and shows the new position."""
    text, params = _drive("qt_scroll", {"ref": "w1", "dy": 3})
    assert 3 == params["dy"]
    assert "scroll={'x': 0, 'y': 30}" in text


def _assert_drag_params(params: JSON) -> None:
    """Assert the forwarded source, target and drop position."""
    assert {"ref": "w1", "text": "a"} == params["source"]
    assert "w1" == params["target"]
    assert "after" == params["drop_position"]


def test_drag_tool_accepts_ref_or_object_specs() -> None:
    """``qt_drag`` accepts a spec object or a plain ref for each end."""
    text, params = _drive(
        "qt_drag",
        {"source": {"ref": "w1", "text": "a"}, "target": "w1", "drop_position": "after"},
    )
    _assert_drag_params(params)
    assert "synthetic-drop" in text


def _assert_keys_call(params: JSON, text: str) -> None:
    """Assert the forwarded keys and the summary."""
    assert ["Ctrl+S"] == params["keys"]
    assert "ime" == params["method"]
    assert "focus=QLineEdit:f" in text


def test_keys_tool() -> None:
    """``qt_keys`` forwards a key list and method and reports the focus."""
    text, params = _drive("qt_keys", {"keys": ["Ctrl+S"], "text": "é", "method": "ime"})
    _assert_keys_call(params, text)


def _assert_focus_walk(text: str) -> None:
    """Assert the summary lists the focus walk."""
    assert "Focus: QLineEdit" in text
    assert "-> QLineEdit" in text
    assert "Active window: Main" in text


def test_focus_tool_lists_the_walk() -> None:
    """``qt_focus`` forwards the walk and lists the widgets visited."""
    text, params = _drive("qt_focus", {"action": "next", "steps": 2})
    assert {"action": "next", "steps": 2} == params
    _assert_focus_walk(text)
