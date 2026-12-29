"""``qt_wait_for(window_count_changed)`` counts shown windows, not every top-level widget."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from qtpy_mcp.probe._qt import QtCore, QtWidgets
from qtpy_mcp.probe.interactor import Interactor
from qtpy_mcp.probe.ref_registry import RefRegistry


@pytest.fixture
def window(qapp: QtWidgets.QApplication) -> Iterator[QtWidgets.QWidget]:
    """A shown window to count."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    win = QtWidgets.QWidget()
    win.setWindowTitle("count me")
    win.show()
    qapp.processEvents()

    yield win
    win.close()
    qapp.processEvents()


def test_hiding_a_window_is_a_change(registry: RefRegistry, window: QtWidgets.QWidget) -> None:
    """Hiding a window is a change."""
    QtCore.QTimer.singleShot(150, window.hide)

    reply = Interactor(registry).wait_for("window_count_changed", timeout_ms=3000)

    assert reply["ok"]


def test_showing_a_window_that_already_exists_is_a_change(
    registry: RefRegistry, window: QtWidgets.QWidget
) -> None:
    """Showing a window that already exists is a change."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    other = QtWidgets.QWidget()
    other.setWindowTitle("hidden at first")

    try:
        QtCore.QTimer.singleShot(150, other.show)

        reply = Interactor(registry).wait_for("window_count_changed", timeout_ms=3000)

        assert reply["ok"]
    finally:
        other.close()


def test_creating_a_hidden_widget_is_not_a_change(
    registry: RefRegistry, window: QtWidgets.QWidget
) -> None:
    """Creating a hidden widget is not a change."""
    created: list[QtWidgets.QWidget] = []
    QtCore.QTimer.singleShot(100, lambda: created.append(QtWidgets.QWidget()))

    with pytest.raises(Exception, match="window_count_changed"):
        Interactor(registry).wait_for("window_count_changed", timeout_ms=500)

    assert created
