"""A QQuickView embedded with ``QWidget.createWindowContainer`` is never given to grabWindow().

``QQuickWindow.grabWindow()`` on such a child window crashed Nuke 17.1 (access violation) once a
popup had been opened in it, so the probe grabs those windows from the screen instead. The
real-Nuke run of this lives in ``tests/nuke/test_qml_stress.py``.
"""

from __future__ import annotations

import importlib
import os
from pathlib import Path

import pytest

from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._qt import QT_BINDING, QtCore, QtGui, QtWidgets, native
from qtpy_mcp.probe._quick import _grab_embedded_content, grab_window_image, quick_module

os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

FIXTURE = Path(__file__).parent / "fixtures" / "qml" / "embedded_popup.qml"

pytestmark = [
    pytest.mark.skipif(quick_module() is None, reason=f"{QT_BINDING}.QtQuick is not installed"),
    pytest.mark.skipif(
        QT_BINDING == "PySide2",
        reason="PySide2 offscreen Quick grabs abort the process and poison later tests",
    ),
]


def _pump(qapp: QtWidgets.QApplication, ms: int = 100) -> None:
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec() if hasattr(loop, "exec") else loop.exec_()
    qapp.processEvents()


def _make_view(grab_calls: list[str]) -> object:
    quick = native("QtQuick")

    class SpyView(quick.QQuickView):  # type: ignore[name-defined]
        def grabWindow(self):  # type: ignore[no-untyped-def]
            grab_calls.append("grabWindow")

            return super().grabWindow()

    return SpyView()


# wanna-split: ignore[WS201, WS204]
def test_embedded_view_is_not_grabbed_with_grab_window(qapp: QtWidgets.QApplication) -> None:
    """Embedded view is not grabbed with grab window."""
    grab_calls: list[str] = []
    view = _make_view(grab_calls)
    view.setSource(QtCore.QUrl.fromLocalFile(str(FIXTURE)))  # type: ignore[attr-defined]
    dialog = QtWidgets.QDialog()
    layout = QtWidgets.QVBoxLayout(dialog)
    container = QtWidgets.QWidget.createWindowContainer(view, dialog)
    container.setMinimumSize(300, 200)
    layout.addWidget(container)
    dialog.show()
    _pump(qapp, 300)
    popup = view.rootObject().findChild(QtCore.QObject, "embeddedPopup")  # type: ignore[attr-defined]
    assert popup is not None
    popup.open()
    _pump(qapp, 300)
    popup.close()
    _pump(qapp, 300)

    image = grab_window_image(view)

    assert [] == grab_calls
    assert not image.isNull()
    assert "#3366cc" == image.pixelColor(image.width() // 2, image.height() // 2).name()
    dialog.close()
    dialog.deleteLater()
    _pump(qapp)


def test_top_level_view_still_uses_grab_window(qapp: QtWidgets.QApplication) -> None:
    """Top level view still uses grab window."""
    grab_calls: list[str] = []
    view = _make_view(grab_calls)
    view.setSource(QtCore.QUrl.fromLocalFile(str(FIXTURE)))  # type: ignore[attr-defined]
    view.show()  # type: ignore[attr-defined]
    _pump(qapp, 300)

    grab_window_image(view)

    # Qt 5's software backend returns a null image, so grab_window_image retries the call.
    assert grab_calls
    assert {"grabWindow"} == set(grab_calls)
    view.close()  # type: ignore[attr-defined]
    view.deleteLater()  # type: ignore[attr-defined]
    _pump(qapp)


def test_pending_content_grab_stops_when_window_is_destroyed(
    qapp: QtWidgets.QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pending content grab stops when window is destroyed."""
    view = _make_view([])
    assert isinstance(view, QtGui.QWindow)
    view.setSource(QtCore.QUrl.fromLocalFile(str(FIXTURE)))  # type: ignore[attr-defined]
    view.show()
    _pump(qapp)

    class PendingResult(QtCore.QObject):
        ready = QtCore.Signal()

        def image(self) -> QtGui.QImage:
            return QtGui.QImage()

    class PendingItem:
        def grabToImage(self) -> PendingResult:
            return PendingResult()

    monkeypatch.setattr(view, "contentItem", lambda: PendingItem())
    destroyed: list[bool] = []
    view.destroyed.connect(lambda: destroyed.append(True))
    deleters = {
        "PySide6": "shiboken6",
        "PySide2": "shiboken2",
        "PyQt6": "PyQt6.sip",
        "PyQt5": "PyQt5.sip",
    }
    module = importlib.import_module(deleters[QT_BINDING])
    QtCore.QTimer.singleShot(0, lambda: module.delete(view))
    image = _grab_embedded_content(view, 1000)
    assert image.isNull()
    assert [True] == destroyed


def test_content_grab_waits_for_ready_even_when_image_is_already_non_null(
    qapp: QtWidgets.QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Content grab waits for ready even when image is already non null."""
    view = _make_view([])
    assert isinstance(view, QtGui.QWindow)
    view.show()
    observed: list[bool] = []

    class EarlyImage(QtCore.QObject):
        ready = QtCore.Signal()

        def image(self) -> QtGui.QImage:
            image = QtGui.QImage(10, 10, QtGui.QImage.Format.Format_RGB32)
            image.fill(QtGui.QColor("magenta"))

            return image

    result = EarlyImage()

    class Item:
        def grabToImage(self) -> EarlyImage:
            return result

    result.ready.connect(lambda: observed.append(True))
    monkeypatch.setattr(view, "contentItem", lambda: Item())
    QtCore.QTimer.singleShot(20, result.ready.emit)
    image = _grab_embedded_content(view, 500)
    assert [True] == observed, "image became available before the completion event was delivered"
    assert not image.isNull()
    view.close()
    view.deleteLater()
    _pump(qapp)


@pytest.mark.parametrize("completion", ["ready", "destroyed"])
def test_timed_out_grab_is_retained_until_safe_release(
    qapp: QtWidgets.QApplication, monkeypatch: pytest.MonkeyPatch, completion: str
) -> None:
    """Timed out grab is retained until safe release."""
    view = _make_view([])
    assert isinstance(view, QtGui.QWindow)
    view.show()

    class Pending(QtCore.QObject):
        ready = QtCore.Signal()

        def image(self) -> QtGui.QImage:
            return QtGui.QImage()

    result = Pending()

    class Item:
        def grabToImage(self) -> Pending:
            return result

    monkeypatch.setattr(view, "contentItem", lambda: Item())
    assert _grab_embedded_content(view, 0).isNull()
    assert any(id(grab) == id(result) for grab in _quick._PENDING_ITEM_GRABS.values())

    if completion == "ready":
        result.ready.emit()
    else:
        view.deleteLater()

    _pump(qapp)
    assert all(id(grab) != id(result) for grab in _quick._PENDING_ITEM_GRABS.values())

    if completion == "ready":
        view.close()
        view.deleteLater()
        _pump(qapp)
