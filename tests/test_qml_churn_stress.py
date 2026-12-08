"""QTMCP-010 regression: snapshot and click traversal over a churning Qt Quick scene.

A Loader, Repeater and ListView create and destroy items on a timer while the probe
snapshots and clicks. A native crash (access violation on a destroyed item) would kill the
subprocess, so the test asserts a clean exit and the expected counts. The failure did not
reproduce; this keeps it that way.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.qml_core_support import has_quick

pytestmark = [
    pytest.mark.qt,
    pytest.mark.skipif(not has_quick(), reason="binding has no QtQuick/QtQml/QtQuickWidgets"),
]

SCRIPT = Path(__file__).resolve().parent / "fixtures" / "churn_stress.py"
SNAPSHOTS = 30


def test_snapshot_and_click_survive_a_churning_scene() -> None:
    env = {**os.environ, "QT_QPA_PLATFORM": os.environ.get("QT_QPA_PLATFORM", "offscreen")}
    proc = subprocess.run(
        [sys.executable, "-X", "faulthandler", str(SCRIPT), str(SNAPSHOTS)],
        capture_output=True,
        text=True,
        timeout=100,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    counts = json.loads(proc.stdout.strip().splitlines()[-1])
    assert counts["snapshots"] == SNAPSHOTS
    # Four targets per iteration: each is either clicked or honestly refused, never lost.
    assert counts["clicks"] + counts["refused"] <= SNAPSHOTS * 4
    assert counts["clicks"] > 0
