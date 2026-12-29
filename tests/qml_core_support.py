"""Helpers for the core QML tests: load ``tests/fixtures/qml/core_*.qml`` with real QtQuick."""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

from qtpy_mcp.probe._qt import QT_BINDING, QtCore, QtWidgets

FIXTURES = Path(__file__).parent / "fixtures" / "qml"


def has_quick() -> bool:
    """Whether QtQuick, QtQml and QtQuickWidgets import."""
    for name in ("QtQuick", "QtQml", "QtQuickWidgets"):
        try:
            importlib.import_module(f"{QT_BINDING}.{name}")
        except ImportError:
            return False

    return True


def pump(ms: int = 50) -> None:
    """Run the event loop for ``ms`` milliseconds."""
    app = QtWidgets.QApplication.instance()
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec() if hasattr(loop, "exec") else loop.exec_()
    app.processEvents()


def load_view(name: str = "core_main.qml", *, show: bool = True) -> Any:
    """A shown ``QQuickView`` for the fixture; raises if the QML has errors."""
    quick = importlib.import_module(f"{QT_BINDING}.QtQuick")
    view = quick.QQuickView()
    view.setResizeMode(quick.QQuickView.ResizeMode.SizeRootObjectToView)
    view.setSource(QtCore.QUrl.fromLocalFile(str(FIXTURES / name)))

    if view.status() != quick.QQuickView.Status.Ready:
        errors = "; ".join(e.toString() for e in view.errors())

        raise RuntimeError(f"QML failed to load: {errors}")

    view.resize(500, 740)

    if show:
        view.show()
        pump(100)

        for _ in range(60):  # a loaded machine can take a while to expose the window
            if view.isExposed():
                break

            pump(50)

    return view


def load_quick_widget(name: str = "core_main.qml") -> Any:
    """A shown ``QQuickWidget`` for the fixture; raises if the QML has errors."""
    qw = importlib.import_module(f"{QT_BINDING}.QtQuickWidgets")
    widget = qw.QQuickWidget()
    widget.setResizeMode(qw.QQuickWidget.ResizeMode.SizeRootObjectToView)
    widget.setSource(QtCore.QUrl.fromLocalFile(str(FIXTURES / name)))

    if widget.status() != qw.QQuickWidget.Status.Ready:
        errors = "; ".join(e.toString() for e in widget.errors())

        raise RuntimeError(f"QML failed to load: {errors}")

    widget.resize(500, 740)
    widget.show()
    pump(150)

    return widget
