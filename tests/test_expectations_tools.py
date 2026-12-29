"""MCP wrappers for qt_expect and qt_wait_until, against a stub probe client (no Qt needed)."""

from __future__ import annotations

import pytest

from qtpy_mcp.server import mcp_server
from qtpy_mcp.server.probe_client import ProbeError
from tests.fakes import call, run

DIFF = (
    "Probe error: qt_expect failed: w1 (QLineEdit 'theLine') kind=text\n"
    "- expected: equals 'fail-me'\n"
    "+ actual:   'hello'"
)


class StubClient:
    """Probe client that records calls and returns canned replies."""

    def __init__(self) -> None:
        """Start with no recorded calls."""
        self.calls: list[tuple[str, dict[str, object]]] = []

    async def call(
        self, method: str, params: dict[str, object], timeout: float | None = None
    ) -> object:
        """Record the call and return a canned reply."""
        self.calls.append((method, params))

        if method == "expect":
            if params.get("expected") == "fail-me":
                raise ProbeError(DIFF)

            return {"ok": True, "ref": params["ref"], "kind": params["kind"], "actual": "hello"}

        if method == "wait_until":
            return {"ok": True, "elapsed_ms": 12, "ref": "w3"}

        raise AssertionError(method)


@pytest.fixture
def stub(monkeypatch: pytest.MonkeyPatch) -> StubClient:
    """Replace the probe connection with a stub client."""
    client = StubClient()

    async def connected(instance: object = None) -> StubClient:
        return client

    monkeypatch.setattr(mcp_server, "_ensure_connected", connected)

    return client


# wanna-split: ignore[WS204]
def test_qt_expect_success(stub: StubClient) -> None:
    """Qt expect success."""
    text, error = run(lambda: call("qt_expect", {"ref": "w1", "kind": "text", "expected": "hello"}))
    assert not error
    assert "OK: text on w1 matches" in text
    method, params = stub.calls[0]
    assert method == "expect"
    assert params["ref"] == "w1"
    assert params["kind"] == "text"
    assert params["expected"] == "hello"
    assert params["mode"] == "equals"


# wanna-split: ignore[WS204]
def test_qt_expect_omits_unset_optional_fields(stub: StubClient) -> None:
    """Qt expect omits unset optional fields."""
    run(lambda: call("qt_expect", {"ref": "w1", "kind": "enabled"}))
    _method, params = stub.calls[0]
    assert "expected" not in params
    assert "property_name" not in params
    assert "row" not in params


def test_qt_expect_passes_property_and_row(stub: StubClient) -> None:
    """Qt expect passes property and row."""
    run(
        lambda: call(
            "qt_expect",
            {"ref": "w2", "kind": "property", "property_name": "text", "expected": "hi"},
        )
    )
    _method, params = stub.calls[0]
    assert params["property_name"] == "text"
    run(lambda: call("qt_expect", {"ref": "w2", "kind": "model_data", "row": 1, "expected": "b"}))
    _method, params2 = stub.calls[1]
    assert params2["row"] == 1


# wanna-split: ignore[WS204]
def test_qt_expect_failure_surfaces_readable_diff(stub: StubClient) -> None:
    """Qt expect failure surfaces readable diff."""
    text, error = run(
        lambda: call("qt_expect", {"ref": "w1", "kind": "text", "expected": "fail-me"})
    )
    assert error
    assert "qt_expect failed" in text
    assert "fail-me" in text
    assert "hello" in text


# wanna-split: ignore[WS204]
def test_qt_wait_until(stub: StubClient) -> None:
    """Qt wait until."""
    text, error = run(lambda: call("qt_wait_until", {"condition": "event_loop_idle"}))
    assert not error
    assert '"ok": true' in text.lower()
    method, params = stub.calls[0]
    assert method == "wait_until"
    assert params["condition"] == "event_loop_idle"
    assert "window_title" not in params
    assert "class_name" not in params
    assert "ref" not in params
    assert "signal_name" not in params


# wanna-split: ignore[WS204]
def test_qt_wait_until_passes_through_window_filters(stub: StubClient) -> None:
    """Qt wait until passes through window filters."""
    run(
        lambda: call(
            "qt_wait_until",
            {
                "condition": "dialog_appears",
                "window_title": "Save As",
                "class_name": "QFileDialog",
                "timeout_ms": 1500,
            },
        )
    )
    _method, params = stub.calls[0]
    assert params["window_title"] == "Save As"
    assert params["class_name"] == "QFileDialog"
    assert params["timeout_ms"] == 1500


def test_qt_wait_until_passes_through_signal_fields(stub: StubClient) -> None:
    """Qt wait until passes through signal fields."""
    run(
        lambda: call(
            "qt_wait_until",
            {"condition": "signal_emitted", "ref": "w5", "signal_name": "clicked"},
        )
    )
    _method, params = stub.calls[0]
    assert params["ref"] == "w5"
    assert params["signal_name"] == "clicked"
