"""QTMCP-010 regression: snapshot and click traversal over a churning Qt Quick scene.

A Loader, Repeater and ListView create and destroy items on a timer while the probe
snapshots and clicks. A native crash (access violation on a destroyed item) would kill the
subprocess, so the test asserts a clean exit and the expected counts. The failure did not
reproduce; this keeps it that way.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.native_crash_support import run_native_case
from tests.qml_core_support import has_quick

pytestmark = [
    pytest.mark.qt,
    pytest.mark.skipif(not has_quick(), reason="binding has no QtQuick/QtQml/QtQuickWidgets"),
]

SCRIPT = Path(__file__).resolve().parent / "fixtures" / "churn_stress.py"
SNAPSHOTS = 30


def _expect_no_lost_clicks(counts: dict[str, int]) -> None:
    """Expect no lost clicks."""
    assert counts["snapshots"] == SNAPSHOTS
    # Four targets per iteration: each is either clicked or honestly refused, never lost.
    assert counts["clicks"] + counts["refused"] == SNAPSHOTS * 4
    assert counts["button_taps"] == SNAPSHOTS


@pytest.mark.slow
@pytest.mark.parametrize("exit_mode", ["immediate", "normal"])
def test_snapshot_and_click_survive_a_churning_scene(exit_mode: str) -> None:
    """Snapshot and click survive a churning scene."""
    proc = run_native_case(SCRIPT, str(SNAPSHOTS), exit_mode, require_return=exit_mode == "normal")
    counts = json.loads(proc.stdout.strip().splitlines()[-1])
    _expect_no_lost_clicks(counts)
    assert counts["tick"] > 0
    assert counts["destroyed"] > 0
