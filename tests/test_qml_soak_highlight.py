"""Keep failed QML captures from leaving visible, unowned highlight overlays."""

import time
from pathlib import Path

import pytest

from qtpy_mcp.probe._qt import QT_BINDING, QtCore, QtWidgets, native
from qtpy_mcp.probe.highlight import Highlighter
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.screenshotter import Screenshotter
from qtpy_mcp.reply_types import ScreenshotReply
from tests.qml_core_support import LoadedView, has_quick

pytestmark = [
    pytest.mark.qt,
    pytest.mark.skipif(QT_BINDING != "PySide6" or not has_quick(), reason="requires PySide6 Quick"),
]


def _show_registry_view() -> LoadedView:
    """Show registry view."""
    view: LoadedView = native("QtQuick").QQuickView()
    path = Path(__file__).resolve().parent / "fixtures" / "qml" / "soak_registry.qml"
    view.setSource(QtCore.QUrl.fromLocalFile(str(path)))
    view.show()

    return view


@pytest.mark.parametrize("duration_ms", [0, 30_000])
def test_failed_capture_of_hidden_quick_view_leaves_no_overlay(
    qapp: QtWidgets.QApplication, duration_ms: int
) -> None:
    """Failed capture of hidden quick view leaves no overlay."""
    view = _show_registry_view()
    qapp.processEvents()
    root = view.rootObject()
    assert root is not None, view.errors()
    refs = RefRegistry()
    target = refs.register(root)
    highlighter = Highlighter(refs, Screenshotter(refs))

    try:
        view.hide()
        qapp.processEvents()
        before = [widget for widget in qapp.topLevelWidgets() if widget.isVisible()]

        for _ in range(3):
            with pytest.raises(ValueError, match="window is not visible"):
                highlighter.highlight(target, duration_ms=duration_ms, capture=True)

        assert [widget for widget in qapp.topLevelWidgets() if widget.isVisible()] == before
        assert not highlighter._overlays

        view.show()
        qapp.processEvents()
        recovered = highlighter.highlight(target, duration_ms=0, capture=True)
        assert recovered["image"]
        assert highlighter.highlight_stop(recovered["highlight_id"])["ok"]
    finally:
        for overlay_id in list(highlighter._overlays):
            highlighter.highlight_stop(overlay_id)

        view.close()
        view.deleteLater()
        qapp.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        refs.clear()


def test_highlight_rechecks_a_quick_target_destroyed_during_capture(
    qapp: QtWidgets.QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Highlight rechecks a quick target destroyed during capture."""
    view = native("QtQuick").QQuickView()
    path = Path(__file__).resolve().parent / "fixtures" / "qml" / "soak_registry.qml"
    view.setSource(QtCore.QUrl.fromLocalFile(str(path)))
    view.show()
    qapp.processEvents()
    root = view.rootObject()
    assert root is not None, view.errors()
    refs = RefRegistry()
    target = refs.register(root)
    screenshotter = Screenshotter(refs)
    capture = screenshotter.screenshot
    highlighter = Highlighter(refs, screenshotter)

    def capture_then_unload(*, ref: str, **options: str) -> ScreenshotReply:
        """Capture, then unload the QML scene."""
        image = capture(ref=ref, format=options["format"])
        view.setSource(QtCore.QUrl())
        qapp.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)

        return image

    monkeypatch.setattr(screenshotter, "screenshot", capture_then_unload)

    try:
        with pytest.raises(ValueError, match="no longer exists"):
            highlighter.highlight(target, duration_ms=0, capture=True)

        assert not highlighter._overlays
    finally:
        for overlay_id in list(highlighter._overlays):
            highlighter.highlight_stop(overlay_id)

        view.close()
        view.deleteLater()
        qapp.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        refs.clear()


def _expect_highlight_expires(qapp: QtWidgets.QApplication, view: LoadedView) -> None:
    """Expect highlight expires."""
    root = view.rootObject()
    assert root is not None, view.errors()
    refs = RefRegistry()
    highlighter = Highlighter(refs, Screenshotter(refs))

    try:
        shown = highlighter.highlight(refs.register(root), duration_ms=15, capture=False)
        overlay = highlighter._overlays[shown["highlight_id"]]
        assert overlay.isVisible()
        deadline = time.monotonic() + 2

        while highlighter._overlays:
            assert time.monotonic() < deadline, "the highlight did not expire"
            qapp.processEvents()
            time.sleep(0.001)
    finally:
        highlighter.close()
        view.close()
        view.deleteLater()
        qapp.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def test_timed_quick_highlight_still_expires(qapp: QtWidgets.QApplication) -> None:
    """Timed quick highlight still expires."""
    view = _show_registry_view()
    qapp.processEvents()
    _expect_highlight_expires(qapp, view)
