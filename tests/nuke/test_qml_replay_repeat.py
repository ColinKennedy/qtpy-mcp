"""Regression for locator misses after repeated replay in a QQuickView."""

from pathlib import Path

import pytest

from tests.nuke.conftest import QmlDemo
from tests.nuke.test_qml_capture import (
    test_recorded_script_replays_against_the_live_app as replay_once,
)

VARIANTS = {("demo_controls", "view")}


@pytest.mark.timeout(300)
def test_recorded_replay_keeps_finding_quick_items(demo: QmlDemo, tmp_path: Path) -> None:
    """Recorded replay keeps finding quick items."""
    for cycle in range(25):
        directory = tmp_path / str(cycle)
        directory.mkdir()
        replay_once(demo, directory)
