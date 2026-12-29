"""``qt_launch`` and ``qt_close`` against the real widget app: start it, drive it, close it."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import pytest

from tests.real.conftest import APP, ROOT, Harness, platform, text_of

pytestmark = [pytest.mark.real, pytest.mark.requires_socket]


def test_launch_drive_and_close(harness: Harness, tmp_path: Path) -> None:
    """Launch drive and close."""
    env = {
        "QT_QPA_PLATFORM": platform(),
        "PYTHONPATH": os.pathsep.join([str(ROOT / "src"), str(ROOT)]),
    }
    launched = harness.drive(
        "qt_launch",
        {
            "command": [sys.executable, str(APP), "--pid-file", str(tmp_path / "pid")],
            "name": "launched-real",
            "env": env,
            "startup_timeout": 60,
        },
    )
    assert not launched.is_error, text_of(launched)
    match = re.search(r"pid\D*(\d+)", text_of(launched))
    assert match, text_of(launched)
    pid = int(match.group(1))

    try:
        assert str(pid) in text_of(harness.drive("qt_list_instances", {}))
        found = harness.drive("qt_find_widget", {"object_name": "counterLabel", "instance": pid})
        assert not found.is_error, text_of(found)
    finally:
        closed = harness.drive("qt_close", {"instance": pid, "force": True})

    assert not closed.is_error, text_of(closed)
    assert str(pid) not in text_of(harness.drive("qt_list_instances", {}))
