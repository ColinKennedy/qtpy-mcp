"""Screen-capture fallback for QML targets whose Qt render is uniformly black (QTMCP-003)."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

from qtpy_mcp.probe import _capture
from qtpy_mcp.probe._qt import QT_BINDING, QtCore, QtGui, QtWidgets, native
from qtpy_mcp.probe._quick import quick_module

FIXTURES = Path(__file__).parent / "fixtures" / "qml"

pytestmark = [
    pytest.mark.skipif(quick_module() is None, reason=f"{QT_BINDING}.QtQuick is not installed"),
    pytest.mark.skipif(QT_BINDING == "PySide2", reason="PySide2 offscreen Quick grabs abort"),
]


def _pump(qapp: QtWidgets.QApplication, ms: int = 50) -> None:
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec() if hasattr(loop, "exec") else loop.exec_()
    qapp.processEvents()


def _two_tone() -> QtGui.QPixmap:
    pixmap = QtGui.QPixmap(40, 40)
    pixmap.fill(QtGui.QColor("red"))
    painter = QtGui.QPainter(pixmap)
    painter.fillRect(QtCore.QRect(0, 0, 20, 40), QtGui.QColor("blue"))
    painter.end()

    return pixmap


def _flat_black() -> QtGui.QPixmap:
    pixmap = QtGui.QPixmap(40, 40)
    pixmap.fill(QtGui.QColor("black"))

    return pixmap


@pytest.fixture
def black_window(qapp: QtWidgets.QApplication) -> Iterator[QtGui.QWindow]:
    """Show a QML window that renders black."""
    engine = native("QtQml").QQmlApplicationEngine()
    engine.load(QtCore.QUrl.fromLocalFile(str(FIXTURES / "black_scene.qml")))
    _pump(qapp, 150)
    roots = engine.rootObjects()
    assert roots, "black_scene.qml failed to load"
    window = roots[0]
    window.show()
    _pump(qapp, 150)

    yield window
    window.close()
    engine.deleteLater()
    _pump(qapp)


def test_black_quick_window_falls_back_to_screen(
    black_window: QtGui.QWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Black quick window falls back to screen."""
    calls: list[object] = []

    def fake(window: object, screen: object, crop: object) -> QtGui.QPixmap:
        calls.append(crop)

        return _two_tone()

    monkeypatch.setattr(_capture, "_screen_grab", fake)
    _pixmap, method = _capture.grab_target_with_method(black_window)
    assert method == "screen"
    assert calls == [None]


def test_black_quick_item_falls_back_with_item_crop(
    black_window: QtGui.QWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Black quick item falls back with item crop."""
    calls: list[object] = []

    def fake(window: object, screen: object, crop: object) -> QtGui.QPixmap:
        calls.append(crop)

        return _two_tone()

    monkeypatch.setattr(_capture, "_screen_grab", fake)
    item = black_window.findChild(QtCore.QObject, "blackBox")
    assert item is not None
    _pixmap, method = _capture.grab_target_with_method(item)
    assert method == "screen"
    assert calls == [(30, 20, 50, 40)]


def test_legitimately_black_quick_window_stays_render(
    black_window: QtGui.QWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Legitimately black quick window stays render."""
    monkeypatch.setattr(_capture, "_screen_grab", lambda w, s, c: _flat_black())
    _pixmap, method = _capture.grab_target_with_method(black_window)
    assert method == "render"
