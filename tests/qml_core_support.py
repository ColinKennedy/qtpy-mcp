"""Helpers for the core QML tests: load ``tests/fixtures/qml/core_*.qml`` with real QtQuick."""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Protocol

from qtpy_mcp.probe._qt import QT_BINDING, QtCore, QtWidgets
from qtpy_mcp.probe._quick_protocols import QuickWidgetLike, _QuickViewLike

FIXTURES = Path(__file__).parent / "fixtures" / "qml"


class LoadedView(_QuickViewLike, Protocol):
    """A ``QQuickView`` as the tests use it."""

    def show(self) -> None:
        """Show the window."""

    def hide(self) -> None:
        """Hide the window."""

    def resize(self, width: int, height: int) -> None:
        """Resize the window."""

    def errors(self) -> list[object]:
        """The QML load errors."""

    def isExposed(self) -> bool:
        """Whether the window is exposed."""

    def setSource(self, source: QtCore.QUrl) -> None:
        """Load the QML file at ``source``."""


class LoadedQuickWidget(QuickWidgetLike, Protocol):
    """A ``QQuickWidget`` as the tests use it."""

    def show(self) -> None:
        """Show the window."""

    def hide(self) -> None:
        """Hide the window."""

    def close(self) -> bool:
        """Close the widget."""

    def deleteLater(self) -> None:
        """Delete the object from the event loop."""

    def resize(self, width: int, height: int) -> None:
        """Resize the window."""

    def setParent(self, parent: QtWidgets.QWidget) -> None:
        """Reparent the widget."""

    def rect(self) -> QtCore.QRect:
        """The widget's local rectangle."""

    def setSource(self, source: QtCore.QUrl) -> None:
        """Load the QML file at ``source``."""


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


def _load_native_view(name: str) -> LoadedView:
    """Load native view."""
    quick = importlib.import_module(f"{QT_BINDING}.QtQuick")
    view = quick.QQuickView()
    view.setResizeMode(quick.QQuickView.ResizeMode.SizeRootObjectToView)
    view.setSource(QtCore.QUrl.fromLocalFile(str(FIXTURES / name)))

    if view.status() != quick.QQuickView.Status.Ready:
        errors = "; ".join(e.toString() for e in view.errors())

        raise RuntimeError(f"QML failed to load: {errors}")

    loaded: LoadedView = view

    return loaded


def _wait_until_exposed(view: LoadedView) -> None:
    """Wait until exposed."""
    for _ in range(60):  # a loaded machine can take a while to expose the window
        if view.isExposed():
            break

        pump(50)


def load_view(name: str = "core_main.qml", *, show: bool = True) -> LoadedView:
    """A shown ``QQuickView`` for the fixture; raises if the QML has errors."""
    view = _load_native_view(name)

    view.resize(500, 740)

    if show:
        view.show()
        pump(100)

        _wait_until_exposed(view)

    loaded: LoadedView = view

    return loaded


def load_quick_widget(name: str = "core_main.qml") -> LoadedQuickWidget:
    """A shown ``QQuickWidget`` for the fixture; raises if the QML has errors."""
    qw = importlib.import_module(f"{QT_BINDING}.QtQuickWidgets")
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    widget = qw.QQuickWidget()
    widget.setResizeMode(qw.QQuickWidget.ResizeMode.SizeRootObjectToView)
    widget.setSource(QtCore.QUrl.fromLocalFile(str(FIXTURES / name)))

    if widget.status() != qw.QQuickWidget.Status.Ready:
        errors = "; ".join(e.toString() for e in widget.errors())

        raise RuntimeError(f"QML failed to load: {errors}")

    widget.resize(500, 740)
    widget.show()
    pump(150)
    loaded: LoadedQuickWidget = widget

    return loaded
