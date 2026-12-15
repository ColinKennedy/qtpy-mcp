"""A heavy scene (2000 cubes): tool timing, and what the Outliner offers at that size.

Maya's Outliner is a custom-painted ``QWidget`` (no model, no ``QAbstractItemView``), so
``qt_item_view`` cannot list its rows; it says so, and the test asserts that message.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from tests.maya.conftest import MayaApp
from tests.real.conftest import text_of

SCRIPTS = Path(__file__).resolve().parents[1] / "fixtures" / "maya" / "scripts"
CUBES = 2000
# Generous: the point is "answers, does not hang or crash", not a benchmark.
LIMIT_SECONDS = 20.0
pytestmark = pytest.mark.timeout(900)


def _timed(maya: MayaApp, tool: str, **args: object) -> tuple[float, str]:
    started = time.monotonic()
    result = maya.call(tool, **args)
    elapsed = time.monotonic() - started
    assert not result.is_error, f"{tool}: {text_of(result)[:300]}"
    return elapsed, text_of(result)


def _wait_until_answering(maya: MayaApp) -> float:
    """Maya keeps redrawing its editors for ~30 s after 2000 nodes appear; wait it out."""
    started = time.monotonic()
    while time.monotonic() - started < 300:
        if not maya.call("qt_host", action="info").is_error:
            return time.monotonic() - started
    pytest.fail("Maya never answered again after the heavy scene was built")


def test_tools_stay_fast_in_a_2000_node_scene(maya: MayaApp) -> None:
    started = time.monotonic()
    maya.run_script(SCRIPTS / "lifecycle_heavy_scene.py", COUNT=CUBES)
    timings: dict[str, float] = {"scene build": time.monotonic() - started}
    timings["busy afterwards"] = _wait_until_answering(maya)
    assert maya.py("len(__import__('maya.cmds').cmds.ls(type='mesh'))") == str(CUBES)

    maya.mel("OutlinerWindow")
    timings["find_widget(QPushButton)"], _ = _timed(
        maya, "qt_find_widget", class_name="QPushButton", visible_only=False
    )
    timings["find_widget(text)"], _ = _timed(maya, "qt_find_widget", text="Outliner")
    timings["snapshot"], snapshot = _timed(maya, "qt_snapshot")
    timings["object_tree"], tree = _timed(maya, "qt_object_tree")
    timings["list_windows"], _ = _timed(maya, "qt_list_windows")
    print("heavy-scene timings (s):", json.dumps(timings, indent=1))
    assert "MayaWindow" in snapshot
    assert tree.strip()
    for name in ("find_widget(QPushButton)", "find_widget(text)", "snapshot", "object_tree"):
        assert timings[name] < LIMIT_SECONDS, (name, timings[name])


def test_outliner_is_not_an_item_view_and_says_so(maya: MayaApp) -> None:
    maya.mel("OutlinerWindow")
    ref = maya.visible_ref(object_name="outlinerPanel1")

    result = maya.call("qt_item_view", ref=ref, action="count")

    assert result.is_error
    assert "not an item view" in text_of(result)
    assert maya.mel("about -version")
