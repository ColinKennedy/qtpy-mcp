"""``qt_trigger_action`` on a QMenu that is not open must not wait for it to become visible.

Its docs name a QMenu as a target, but a menu is only visible while open, so the auto-wait timed
out ("not visible") for every menu of a menu bar or tool button (seen on Maya's option menus).
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from qtpy_mcp.probe._qt import QtGui, QtWidgets
from qtpy_mcp.probe.expectations import AutoWaiter, _AutoWaitTimeout
from qtpy_mcp.probe.ref_registry import RefRegistry


@pytest.fixture
def menu_window(
    qapp: QtWidgets.QApplication,
) -> Iterator[tuple[QtWidgets.QWidget, QtWidgets.QMenu]]:
    """A window with a tool button menu."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    win = QtWidgets.QWidget()
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    tool = QtWidgets.QToolButton(win)
    menu = QtWidgets.QMenu(tool)
    menu.addAction(QtGui.QAction("Do Thing", menu))
    tool.setMenu(menu)
    win.show()
    qapp.processEvents()

    yield win, menu
    win.close()
    qapp.processEvents()


def _register_menu(
    menu_window: tuple[QtWidgets.QWidget, QtWidgets.QMenu], registry: RefRegistry
) -> str:
    """Register menu."""
    _, menu = menu_window

    return registry.register(menu)


def test_trigger_action_does_not_wait_for_a_closed_menu(
    registry: RefRegistry,
    screenshotter: object,
    menu_window: tuple[QtWidgets.QWidget, QtWidgets.QMenu],
) -> None:
    """Trigger action does not wait for a closed menu."""
    ref = _register_menu(menu_window, registry)

    AutoWaiter(registry, screenshotter).ensure_ready(
        "trigger_action", {"ref": ref, "wait_timeout_ms": 300}
    )


def test_clicking_a_closed_menu_still_times_out(
    registry: RefRegistry,
    screenshotter: object,
    menu_window: tuple[QtWidgets.QWidget, QtWidgets.QMenu],
) -> None:
    """Clicking a closed menu still times out."""
    ref = _register_menu(menu_window, registry)

    with pytest.raises(_AutoWaitTimeout):
        AutoWaiter(registry, screenshotter).ensure_ready(
            "click", {"ref": ref, "wait_timeout_ms": 100}
        )
