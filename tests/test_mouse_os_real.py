"""QTMCP-001 (mouse), real OS input into our OWN disposable windows (Windows desktop only).

``tests/fixtures/os_mouse_real.py`` opens a target window and a covering ``SINK`` window and
clicks with ``input_mode="os"``. The outcome is judged by the clicks each window really received,
never by the tool's ``ok``. Opt-in (``-m real``): it moves the real cursor of an interactive
desktop, so it never runs in the default suite or on headless CI.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from qtpy_mcp.probe._qt import QT_BINDING
from qtpy_mcp.probe._quick import quick_module

SCRIPT = Path(__file__).parent / "fixtures" / "os_mouse_real.py"

pytestmark = [
    pytest.mark.real,
    pytest.mark.skipif(sys.platform != "win32", reason="real-input windows tests need Windows"),
]


def _run(kind: str) -> dict[str, dict[str, object]]:
    env = {k: v for k, v in os.environ.items() if k != "QT_QPA_PLATFORM"}
    done = subprocess.run(
        [sys.executable, str(SCRIPT), kind],
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    payload = json.loads(done.stdout.strip().splitlines()[-1])

    if "skipped" in payload:
        pytest.skip(str(payload["skipped"]))

    return {r["scenario"]: r for r in payload["results"]}


@pytest.mark.parametrize("kind", ["widget", "quickview", "quickwidget"])
def test_real_click_never_lands_on_the_covering_window(kind: str) -> None:
    """A real desktop click never reaches a window covering the target."""
    if kind != "widget" and (quick_module() is None or QT_BINDING == "PySide2"):
        pytest.skip("Qt Quick is unavailable here")

    results = _run(kind)

    free = results["uncovered"]

    if free["raised"] and "SINK" not in str(free["error"]):
        # Another application (the user's own window) holds the foreground and Windows will not
        # let this background process raise past it. The tool correctly refused to click it.
        pytest.skip(f"the desktop foreground belongs to another application: {free['error']}")

    assert free["raised"] is False
    assert free["target_clicks"] == 1 and free["sink_presses"] == 0

    # The cover can be raised past: the target is brought forward and gets the click.
    plain = results["covered_plain"]
    assert plain["sink_presses"] == 0
    assert plain["target_clicks"] == 1 and plain["raised"] is False

    # A topmost cover cannot be raised past: refuse, and inject nothing anywhere.
    topmost = results["covered_topmost"]
    assert topmost["raised"] is True
    assert topmost["sink_presses"] == 0 and topmost["target_clicks"] == 0

    # A minimised target is restored, then clicked.
    mini = results["minimized"]
    assert mini["raised"] is False and mini["target_clicks"] == 1 and mini["sink_presses"] == 0
