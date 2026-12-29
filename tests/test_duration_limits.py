"""A wait or delay of days is refused up front instead of pinning the GUI thread.

``timeout_ms=10**9`` on a click whose target never becomes actionable made the probe pump
events for eleven days; the MCP client gave up after its own timeout while the host's UI
stayed frozen inside the loop.
"""

from __future__ import annotations

import time

import pytest

from qtpy_mcp.probe import _MAX_WAIT_MS, Probe, _check_durations
from qtpy_mcp.probe._qt import QtWidgets
from tests.qml_core_support import has_quick, load_view

pytestmark = pytest.mark.qt


@pytest.mark.parametrize(
    "name",
    ["timeout_ms", "wait_timeout_ms", "delay_ms", "step_delay_ms", "hold_ms", "idle_ms", "wait_ms"],
)
def test_check_durations_refuses_an_absurd_value(name: str) -> None:
    """Check durations refuses an absurd value."""
    with pytest.raises(ValueError, match=name):
        _check_durations({name: 10**9})


@pytest.mark.parametrize("value", [_MAX_WAIT_MS + 1, float("inf"), float("nan"), -1, -float("inf")])
def test_check_durations_refuses_every_unusable_number(value: float) -> None:
    """One policy: reject (never clamp) what is not a finite wait of 0 to _MAX_WAIT_MS."""
    with pytest.raises(ValueError, match="timeout_ms"):
        _check_durations({"timeout_ms": value})


def test_check_durations_accepts_normal_and_missing_values() -> None:
    """Check durations accepts normal and missing values."""
    _check_durations({"timeout_ms": 5000, "delay_ms": _MAX_WAIT_MS, "idle_ms": 0, "other": 10**12})
    _check_durations({"timeout_ms": None, "hold_ms": True})
    _check_durations({})


def test_widget_wait_with_absurd_timeout_is_refused_at_once(
    qapp: QtWidgets.QApplication,
) -> None:
    """Widget wait with absurd timeout is refused at once."""
    probe = Probe(qapp)

    try:
        started = time.monotonic()

        with pytest.raises(ValueError, match="timeout_ms"):
            probe._dispatch_guarded("wait_for", {"condition": "exists", "timeout_ms": 10**9})

        assert time.monotonic() - started < 2
    finally:
        probe.shutdown()
        probe.setParent(None)
        probe.deleteLater()
        qapp.processEvents()


# wanna-split: ignore[WS204]
def test_batch_refuses_an_unusable_wait_without_waiting(qapp: QtWidgets.QApplication) -> None:
    """Batch refuses an unusable wait without waiting."""
    probe = Probe(qapp)

    try:
        started = time.monotonic()
        reply = probe._dispatch_guarded(
            "batch",
            {
                "steps": [
                    {"method": "wait", "params": {"ms": float("inf")}},
                ]
            },
        )
        assert isinstance(reply, dict)
        assert 0 == reply["failed_at"]
        assert "ms must be between 0 and" in str(reply["results"])
        step_reply = probe._dispatch_guarded(
            "batch", {"steps": [{"method": "ping", "wait_ms": float("nan")}]}
        )
        assert isinstance(step_reply, dict)
        assert 0 == step_reply["failed_at"]
        assert time.monotonic() - started < 2
    finally:
        probe.shutdown()
        probe.setParent(None)
        probe.deleteLater()
        qapp.processEvents()


@pytest.mark.skipif(not has_quick(), reason="binding has no QtQuick")
# wanna-split: ignore[WS209]
def test_quick_click_with_absurd_timeout_is_refused_at_once(
    qapp: QtWidgets.QApplication,
) -> None:
    """Quick click with absurd timeout is refused at once."""
    probe = Probe(qapp)
    view = load_view("basic.qml")

    try:
        found = probe._dispatch_guarded("find_widget", {"object_name": "box"})
        assert isinstance(found, dict)
        widgets = found["widgets"]
        assert isinstance(widgets, list) and widgets
        ref = widgets[0]["ref"]
        started = time.monotonic()

        with pytest.raises(ValueError, match="timeout_ms"):
            probe._dispatch_guarded("mouse", {"ref": ref, "action": "click", "timeout_ms": 10**9})

        assert time.monotonic() - started < 2
    finally:
        view.close()
        view.deleteLater()
        probe.shutdown()
        probe.setParent(None)
        probe.deleteLater()
        qapp.processEvents()
