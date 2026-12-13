"""A wait or delay of days is refused up front instead of pinning the GUI thread.

``timeout_ms=10**9`` on a click whose target never becomes actionable made the probe pump
events for eleven days; the MCP client gave up after its own timeout while the host's UI
stayed frozen inside the loop.
"""

from __future__ import annotations

import time

import pytest

from qtpy_mcp.probe import _MAX_DURATION_MS, Probe, _check_durations
from qtpy_mcp.probe._qt import QtWidgets
from tests.qml_core_support import has_quick, load_view

pytestmark = pytest.mark.qt


@pytest.mark.parametrize(
    "name", ["timeout_ms", "wait_timeout_ms", "delay_ms", "step_delay_ms", "hold_ms", "idle_ms"]
)
def test_check_durations_refuses_an_absurd_value(name: str) -> None:
    with pytest.raises(ValueError, match=name):
        _check_durations({name: 10**9})


def test_check_durations_accepts_normal_and_missing_values() -> None:
    _check_durations({"timeout_ms": 5000, "delay_ms": _MAX_DURATION_MS, "other": 10**12})
    _check_durations({"timeout_ms": None, "hold_ms": True})
    _check_durations({})


def test_widget_wait_with_absurd_timeout_is_refused_at_once(
    qapp: QtWidgets.QApplication,
) -> None:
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


@pytest.mark.skipif(not has_quick(), reason="binding has no QtQuick")
def test_quick_click_with_absurd_timeout_is_refused_at_once(
    qapp: QtWidgets.QApplication,
) -> None:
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
