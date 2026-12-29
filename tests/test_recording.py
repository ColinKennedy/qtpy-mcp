"""GIF recording with real widgets: probe captures frames, server encodes the GIF.

These run on Linux, Windows and macOS CI runners alike (Qt's offscreen platform plus
Pillow), which is what makes the recorder portable: no ffmpeg, no X11 grabbing, no
platform screen-capture APIs.
"""

from __future__ import annotations

import base64
import time
from collections.abc import Iterator

import pytest

from qtpy_mcp.probe._qt import QtWidgets
from qtpy_mcp.probe.recording import RecordingManager
from qtpy_mcp.reply_types import RecordStartReply, RecordStopReply
from qtpy_mcp.server.gif import encode_gif
from tests.gif_util import GifInfo, read_gif

pytestmark = pytest.mark.qt


@pytest.fixture
def animated(qapp: QtWidgets.QApplication) -> Iterator[QtWidgets.QLabel]:
    """A shown label that keeps changing colour."""
    from qtpy_mcp.probe._qt import QtCore, QtWidgets

    label = QtWidgets.QLabel("animated")
    label.resize(160, 90)
    label.show()
    colours = ["#e02020", "#20c020", "#2020e0"]
    state = {"i": 0}

    def step() -> None:
        """Change the label's colour."""
        state["i"] += 1
        label.setStyleSheet(f"background-color: {colours[state['i'] % 3]};")

    step()
    timer = QtCore.QTimer()
    timer.timeout.connect(step)
    timer.start(30)
    qapp.processEvents()

    yield label
    timer.stop()
    label.close()
    qapp.processEvents()


def _pump(qapp: QtWidgets.QApplication, seconds: float) -> None:
    end = time.monotonic() + seconds

    while time.monotonic() < end:
        qapp.processEvents()
        time.sleep(0.005)


def test_grab_png_returns_a_png_of_the_widget(
    qapp: QtWidgets.QApplication, animated: QtWidgets.QLabel
) -> None:
    """Grab PNG returns a PNG of the widget."""
    from qtpy_mcp.probe.recording import _grab_png

    png, width, height = _grab_png(animated)
    assert png.startswith(b"\x89PNG")
    assert (width, height) == (160, 90)


def _register_with_manager(widget: QtWidgets.QLabel) -> tuple[RecordingManager, str]:
    """A new recording manager and the ref of ``widget`` in its registry."""
    from qtpy_mcp.probe.recording import RecordingManager
    from qtpy_mcp.probe.ref_registry import RefRegistry

    reg = RefRegistry()
    manager = RecordingManager(reg)

    return manager, reg.register(widget, prefix="w")


def _record_animated_widget(
    animated: QtWidgets.QLabel,
) -> tuple[RecordingManager, RecordStartReply]:
    """Start a 20 fps recording of ``animated``."""
    manager, ref = _register_with_manager(animated)
    started = manager.record_start(ref=ref, fps=20, max_seconds=5)

    return manager, started


def _expect_animated_gif(frames: list[tuple[bytes, float]], gif: GifInfo) -> None:
    """Expect animated gif."""
    assert gif.is_animated
    # Pillow merges identical neighbouring frames (summing their durations).
    assert 2 <= gif.n_frames <= len(frames)
    assert sum(gif.durations) >= 40 * gif.n_frames  # 20 fps is 50 ms a frame, minus jitter


def _expect_looping_full_size(gif: GifInfo) -> None:
    """Expect looping full size."""
    assert gif.size == (160, 90)
    assert gif.loop == 0
    assert len(set(gif.frames)) >= 2, "all frames identical: nothing was animating"


def test_record_a_widget_and_encode_a_real_gif(
    qapp: QtWidgets.QApplication, animated: QtWidgets.QLabel
) -> None:
    """Record a widget and encode a real GIF."""
    manager, started = _record_animated_widget(animated)
    _pump(qapp, 0.5)
    result = manager.record_stop(started["recording_id"])

    assert result["error"] == ""
    frames = [(base64.b64decode(f["png"]), float(f["t"])) for f in result["frames"]]
    assert len(frames) >= 4
    times = [t for _, t in frames]
    assert times == sorted(times)

    encoded = encode_gif(frames, max_width=None)
    assert encoded.data[:3] == b"GIF"
    gif = read_gif(encoded.data)
    _expect_animated_gif(frames, gif)
    _expect_looping_full_size(gif)


def _build_recording_manager() -> RecordingManager:
    """Build recording manager."""
    from qtpy_mcp.probe.recording import RecordingManager
    from qtpy_mcp.probe.ref_registry import RefRegistry

    return RecordingManager(RefRegistry())


def test_record_defaults_to_the_largest_visible_window(
    qapp: QtWidgets.QApplication, animated: QtWidgets.QLabel
) -> None:
    """Record defaults to the largest visible window."""
    manager = _build_recording_manager()
    started = manager.record_start(fps=10, max_seconds=2)
    _pump(qapp, 0.2)
    result = manager.record_stop(started["recording_id"])
    assert result["frames"]


def _record_with_short_limit(
    animated: QtWidgets.QLabel,
) -> tuple[RecordingManager, RecordStartReply]:
    """Start a recording of ``animated`` that stops itself after 0.3 seconds."""
    manager, ref = _register_with_manager(animated)
    started = manager.record_start(ref=ref, fps=30, max_seconds=0.3)

    return manager, started


def _expect_frames_within_limit(result: RecordStopReply) -> None:
    """Expect frames within limit."""
    assert result["frames"]
    assert result["frames"][-1]["t"] <= 0.3 + 0.25  # no frames after the limit
    assert len(result["frames"]) <= 30 * 0.3 + 4


def test_recording_halts_itself_at_max_seconds(
    qapp: QtWidgets.QApplication, animated: QtWidgets.QLabel
) -> None:
    """Recording halts itself at max seconds."""
    manager, started = _record_with_short_limit(animated)
    _pump(qapp, 0.8)
    result = manager.record_stop(started["recording_id"])
    _expect_frames_within_limit(result)


@pytest.mark.parametrize(("fps", "seconds"), [(0, 5), (1000, 5), (10, 0), (10, 100000)])
def test_record_start_validates_limits(
    qapp: QtWidgets.QApplication, animated: QtWidgets.QLabel, fps: float, seconds: float
) -> None:
    """Record start validates limits."""
    from qtpy_mcp.probe.recording import RecordingManager
    from qtpy_mcp.probe.ref_registry import RefRegistry

    with pytest.raises(ValueError, match=r"must be (in|between)"):
        RecordingManager(RefRegistry()).record_start(fps=fps, max_seconds=seconds)


def test_stopping_an_unknown_recording_is_an_error(qapp: QtWidgets.QApplication) -> None:
    """Stopping an unknown recording is an error."""
    from qtpy_mcp.probe.recording import RecordingManager
    from qtpy_mcp.probe.ref_registry import RefRegistry

    with pytest.raises(ValueError, match="Unknown recording"):
        RecordingManager(RefRegistry()).record_stop("r999")
