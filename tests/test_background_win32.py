"""Real Windows windows: a tool must not activate or restore the window it drives.

Each scenario runs in a fresh process on the ``windows`` Qt platform plugin (the other tests use
``offscreen``, which has no OS foreground or taskbar) and reads the real state through user32.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="needs the Win32 window manager")

APP = Path(__file__).resolve().parent / "fixtures" / "background_win32_app.py"
ROOT = Path(__file__).resolve().parents[1]


def _run(scenario: str, kind: str) -> dict[str, object]:
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT / "src"), env.get("PYTHONPATH", "")])
    done = subprocess.run(
        [sys.executable, str(APP), scenario, kind],
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    parsed: dict[str, object] = json.loads(done.stdout.strip().splitlines()[-1])

    return parsed


@pytest.mark.parametrize("kind", ["widget", "view"])
# wanna-split: ignore[WS204]
def test_resizing_a_minimized_window_keeps_it_minimized(kind: str) -> None:
    """Resizing a minimized window keeps it minimized."""
    out = _run("minimized_resize", kind)

    assert out["iconic"] is True
    assert out["state"] == ["minimized"]
    assert out["size"] == [350, 280]


def test_keys_to_a_widget_do_not_take_the_os_foreground() -> None:
    """Keys to a widget do not take the OS foreground."""
    out = _run("foreground_keys", "widget")

    if not out["occluder_foreground"]:
        pytest.skip("this session did not let the test window take the foreground")

    assert out["target_foreground"] is False
