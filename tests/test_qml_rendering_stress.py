"""Supervised rendering and lifetime checks across scene-graph configurations."""

import json
import sys
from pathlib import Path

import pytest

from qtpy_mcp.json_types import JsonObject, as_json_object
from qtpy_mcp.probe._qt import QtCore
from tests.native_crash_support import run_native_case
from tests.qml_core_support import has_quick

pytestmark = [
    pytest.mark.qt,
    pytest.mark.skipif(not has_quick(), reason="Qt Quick is unavailable"),
]


def _run_lifecycle_case(mode: str) -> JsonObject:
    """Run lifecycle case."""
    script = Path(__file__).parent / "fixtures" / "animated_lifecycle.py"
    proc = run_native_case(script, mode, require_return=True)

    return as_json_object(json.loads(proc.stdout.strip().splitlines()[-1]))


def _expect_rendered_frames(result: JsonObject) -> None:
    """Expect rendered frames."""
    assert result["tick"] > 0
    assert result["destroyed"] > 0
    assert result["qt_version"]


def _expect_capture_calls(mode: str, result: JsonObject) -> None:
    """Expect capture calls."""
    if result["qt_version"].startswith("6."):
        assert result["graphics_api"]

    assert result["calls"] == (40 if mode == "probe" else 0)

    if mode == "probe":
        assert result["distinct_frames"] > 1


@pytest.mark.slow
@pytest.mark.parametrize("backend", ["", "software"], ids=["default", "software"])
@pytest.mark.parametrize("render_loop", ["basic", "threaded"])
@pytest.mark.parametrize("mode", ["control", "probe"])
@pytest.mark.parametrize(
    "platform", ["offscreen", "windows"] if sys.platform == "win32" else ["offscreen"]
)
def test_animated_scene_survives_capture_and_normal_shutdown(
    monkeypatch: pytest.MonkeyPatch, backend: str, render_loop: str, mode: str, platform: str
) -> None:
    """Animated scene survives capture and normal shutdown."""
    if platform == "offscreen" and not backend and QtCore.qVersion().startswith("5."):
        pytest.skip("Qt 5's default scene graph needs OpenGL, which the offscreen platform lacks")

    monkeypatch.setenv("QT_QPA_PLATFORM", platform)
    monkeypatch.setenv("QT_QUICK_BACKEND", backend)
    monkeypatch.setenv("QSG_RENDER_LOOP", render_loop)
    result = _run_lifecycle_case(mode)
    assert result["mode"] == mode
    _expect_rendered_frames(result)

    _expect_capture_calls(mode, result)
