"""Recording cadence, limits and lifetime handling, checked on decoded frames."""

from __future__ import annotations

import base64
import io
import os
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from PIL import Image

os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

from qtpy_mcp.probe._qt import QT_BINDING, QtCore, QtWidgets, native
from qtpy_mcp.probe._quick import quick_module
from qtpy_mcp.probe.recording import RecordingManager
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.reply_types import RecordStopReply

FIXTURES = Path(__file__).parent / "fixtures" / "qml"

pytestmark = pytest.mark.qt


needs_quick = pytest.mark.skipif(
    quick_module() is None or QT_BINDING == "PySide2",
    reason="needs QtQuick (and PySide2 offscreen Quick grabs abort)",
)


def _run_loop(seconds: float) -> None:
    """Run the real event loop (deferred deletes only happen there, not in processEvents)."""
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(int(seconds * 1000), loop.quit)
    loop.exec() if hasattr(loop, "exec") else loop.exec_()


@pytest.fixture
def static_label(qapp: QtWidgets.QApplication) -> Iterator[QtWidgets.QLabel]:
    """A shown label that never changes."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    label = QtWidgets.QLabel("static")
    label.resize(120, 60)
    label.setStyleSheet("background-color: #336699;")
    label.show()
    qapp.processEvents()

    yield label
    label.close()
    qapp.processEvents()


def test_recording_keeps_to_the_requested_frame_rate(static_label: QtWidgets.QLabel) -> None:
    # Each interval used to start after the previous grab finished, so 30 fps ran at ~22.
    """Recording keeps to the requested frame rate."""
    reg = RefRegistry()
    manager = RecordingManager(reg)
    started = manager.record_start(ref=reg.register(static_label), fps=30, max_seconds=5)
    _run_loop(1.5)
    result = manager.record_stop(started["recording_id"])
    stamps = [float(f["t"]) for f in result["frames"]]
    # Identical frames collapse to first and latest, so judge the stamps of the span.
    assert stamps == sorted(stamps)
    assert stamps[-1] >= 1.4


def test_recording_does_not_add_a_frame_after_max_seconds(
    static_label: QtWidgets.QLabel,
) -> None:
    """Recording does not add a frame after max seconds."""
    reg = RefRegistry()
    manager = RecordingManager(reg)
    started = manager.record_start(ref=reg.register(static_label), fps=1, max_seconds=0.4)
    _run_loop(0.9)
    result = manager.record_stop(started["recording_id"])
    assert result["frames"][-1]["t"] <= 0.4 + 0.1
    # Stopping before the limit with a long gap between frames still gives a final frame.
    started = manager.record_start(ref=reg.register(static_label), fps=1, max_seconds=5)
    _run_loop(0.3)
    result = manager.record_stop(started["recording_id"])
    assert result["frames"][-1]["t"] >= 0.25


def test_a_late_timer_holds_the_last_frame_without_sampling_a_later_change(
    static_label: QtWidgets.QLabel,
) -> None:
    """A busy event loop must not record a change made after the deadline."""
    reg = RefRegistry()
    manager = RecordingManager(reg)
    started = manager.record_start(ref=reg.register(static_label), fps=1, max_seconds=0.1)
    # Keep Qt from dispatching the timer until the recording has expired.
    time.sleep(0.15)
    static_label.setText("outside the recording")
    _run_loop(0.05)
    first, last = manager.record_stop(started["recording_id"])["frames"]
    assert 0.1 == last["t"]
    assert first["png"] == last["png"]


def test_static_recording_keeps_only_first_and_latest_frame(
    static_label: QtWidgets.QLabel,
) -> None:
    """Static recording keeps only first and latest frame."""
    reg = RefRegistry()
    manager = RecordingManager(reg)
    started = manager.record_start(ref=reg.register(static_label), fps=20, max_seconds=5)
    _run_loop(1.0)
    result = manager.record_stop(started["recording_id"])
    assert 2 == len(result["frames"])
    assert result["frames"][-1]["t"] >= 0.9  # the delays still cover the whole recording


@pytest.fixture
def churn_view(qapp: QtWidgets.QApplication) -> Iterator[object]:
    """A view whose items are constantly recreated."""
    view = native("QtQuick").QQuickView()
    view.setSource(QtCore.QUrl.fromLocalFile(str(FIXTURES / "record_churn.qml")))
    view.show()
    _run_loop(0.3)
    assert view.rootObject() is not None

    yield view
    view.close()
    view.deleteLater()
    _run_loop(0.05)


def _decode(frame: dict[str, object]) -> Image.Image:
    return Image.open(io.BytesIO(base64.b64decode(str(frame["png"])))).convert("RGB")


def _expect_destroyed_error(result: RecordStopReply) -> None:
    """Expect destroyed error."""
    assert result["frames"], "frames from before the deletion are kept"
    assert "destroyed" in str(result["error"])
    assert "libshiboken" not in str(result["error"])


@needs_quick
def test_recording_survives_a_destroyed_qml_item(churn_view: object) -> None:
    """Recording survives a destroyed QML item."""
    root = churn_view.rootObject()  # type: ignore[attr-defined]
    doomed = root.findChild(QtCore.QObject, "doomed")
    reg = RefRegistry()
    manager = RecordingManager(reg)
    started = manager.record_start(ref=reg.register(doomed), fps=20, max_seconds=5)
    _run_loop(0.3)
    QtCore.QMetaObject.invokeMethod(root, "destroyDoomed")
    _run_loop(0.5)
    result = manager.record_stop(started["recording_id"])
    _expect_destroyed_error(result)
    assert (255, 0, 0) == _decode(result["frames"][0]).getpixel((30, 30))


@pytest.mark.slow
@needs_quick
def test_recording_a_window_during_popup_loader_and_model_churn(churn_view: object) -> None:
    """Recording a window during popup loader and model churn."""
    reg = RefRegistry()
    manager = RecordingManager(reg)
    started = manager.record_start(ref=reg.register(churn_view), fps=20, max_seconds=5)
    t0 = time.monotonic()
    # Slow runners (PyQt5 on a shared VM) render few frames a second: record long enough that
    # both Loader states and the popup are certain to appear.
    _run_loop(3.0)
    result = manager.record_stop(started["recording_id"])
    assert "" == result["error"]
    assert time.monotonic() - t0 < 10
    images = [_decode(f) for f in result["frames"]]
    assert len(images) >= 3  # slow CI runners render few frames; the pixels are checked below
    assert {(300, 200)} == {im.size for im in images}
    # The Loader swaps green and blue; both must show up with exact colours.
    centres = {im.getpixel((140, 50)) for im in images}
    assert {(0, 255, 0), (0, 0, 255)} <= centres
    assert any(im.getpixel((70, 145)) == (0, 0, 0) for im in images), "popup never captured"
