"""Capture and code generation on the QML demos in Nuke: pictures are measured, not looked at.

``test_window_paints_on_screen`` reads the real pixels of the demo window (PrintWindow of that
one window, never the screen), since item-tree tools cannot tell a painted window from a blank one.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest
from PIL import Image

from qtpy_mcp.client import QtClient
from tests.nuke.conftest import QmlDemo
from tests.real.conftest import png_of, text_of

TEST_NAME = "test_recorded_in_nuke"


def distinct_colours(image: object) -> int:
    """Count the colours in the image, capped at one million."""
    colours = image.getcolors(maxcolors=1_000_000)  # type: ignore[attr-defined]

    return len(colours) if colours is not None else 1_000_000


def test_screenshot_of_a_qml_item(demo: QmlDemo) -> None:
    """Screenshot of a QML item."""
    image = png_of(demo.call("qt_screenshot", ref=demo.ref("amountSlider")))

    assert image.width > 50
    assert image.height > 5


def _assert_demo_window_painted(image: Image.Image) -> None:
    """The image covers the QML window and shows real content."""
    assert image.width >= 300
    assert image.height >= 300
    assert distinct_colours(image) >= 8


def test_screenshot_of_the_whole_qml_window(demo: QmlDemo) -> None:
    """Screenshot of the whole QML window."""
    image = png_of(demo.call("qt_screenshot", ref=demo.ref("demoRoot"), full_window=True))

    _assert_demo_window_painted(image)


def test_recording_a_qml_item(demo: QmlDemo) -> None:
    """Recording a QML item."""
    result = demo.call("qt_record", action="gif", ref=demo.ref("demoRoot"), duration=1.0, fps=4.0)

    assert not result.is_error, text_of(result)
    assert "GIF:" in text_of(result)


def _diff_status_label_twice(demo: QmlDemo) -> tuple[str, str]:
    """Create a visual baseline of the status label, then compare against it."""
    label = demo.ref("statusLabel")
    name = f"nuke-qml-{demo.qml}-{demo.hosting}-{int(time.time())}"

    created = demo.text("qt_visual_diff", ref=label, name=name)
    same = demo.text("qt_visual_diff", ref=label, name=name)

    return created, same


def test_visual_regression_on_a_qml_item(demo: QmlDemo) -> None:
    """Visual regression on a QML item."""
    created, same = _diff_status_label_twice(demo)

    assert "match: true" in created.lower()
    assert "match: true" in same.lower()


@pytest.mark.skipif(sys.platform != "win32", reason="PrintWindow capture is Windows-only")
def test_window_paints_on_screen(demo: QmlDemo) -> None:
    """A QML window that reads fine through the tools but shows blank would be a trap."""
    from tests.winshot import capture_window

    time.sleep(1)
    image = capture_window(demo.app.pid, width=(380, 700), height=(400, 900))

    assert image is not None, "the QML demo window was not found among the Nuke windows"
    assert distinct_colours(image) > 30, "the QML window is blank on screen"


def record_session(demo: QmlDemo, saved: Path) -> str:
    """Record a short interaction and return the generated script."""
    demo.text("qt_codegen", action="start")

    try:
        demo.text("qt_set_property", ref=demo.ref("amountSlider"), property_name="value", value=33)
        demo.text("qt_click", ref=demo.ref("nameField"))
        demo.text("qt_type", ref=demo.ref("nameField"), text="recorded")
    finally:
        demo.text("qt_codegen", action="stop", test_name=TEST_NAME, path=str(saved))

    return saved.read_text(encoding="utf-8")


def _assert_recorded_script(script: str) -> None:
    """The script holds the recorded slider test."""
    assert f"def {TEST_NAME}" in script
    assert "amountSlider" in script
    assert "recorded" in script


def test_recording_a_qml_session_yields_a_valid_script(demo: QmlDemo, tmp_path: Path) -> None:
    """Recording a QML session yields a valid script."""
    script = record_session(demo, tmp_path / "test_recorded.py")

    _assert_recorded_script(script)
    compile(script, "<recorded>", "exec")


def test_recorded_script_replays_against_the_live_app(demo: QmlDemo, tmp_path: Path) -> None:
    """Recorded script replays against the live app."""
    saved = tmp_path / "test_recorded.py"
    script = record_session(demo, saved)
    demo.text("qt_set_property", ref=demo.ref("amountSlider"), property_name="value", value=5)
    demo.text("qt_set_property", ref=demo.ref("nameField"), property_name="text", value="")
    namespace: dict[str, object] = {}
    exec(compile(script, str(saved), "exec"), namespace)  # our own generated output
    client = QtClient.connect(demo.app.pid)

    try:
        replay = namespace[TEST_NAME]
        assert callable(replay)
        replay(lambda _command: client)
    finally:
        client.close()

    demo.text(
        "qt_expect", ref=demo.ref("amountSlider"), kind="property", property_name="value",
        expected=33, timeout_ms=3000,
    )  # fmt: skip
    # Known timing flake on Controls in a QQuickView late in a long run: the replayed typing
    # can land a few seconds late, so wait generously instead of reading the field once.
    deadline = time.monotonic() + 20

    while demo.label("nameField") != "recorded" and time.monotonic() < deadline:
        time.sleep(0.2)

    assert demo.label("nameField") == "recorded"
