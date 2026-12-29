"""``input_mode="qt"`` must never take the OS foreground from another window.

A Playwright-style driver works on a page without raising it. Here a second window holds the
foreground (Qt's active window); driving a different window with the default synthetic input
has to deliver the keys without asking the OS to activate the target or changing the active
window afterwards. ``input_mode="os"`` is the one mode that needs the real foreground.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING

import pytest

from qtpy_mcp.probe._qt import QtGui, QtWidgets
from qtpy_mcp.probe.keyboard import KeyboardInput
from qtpy_mcp.probe.ref_registry import RefRegistry

if TYPE_CHECKING:
    from qtpy_mcp.json_types import JsonObject


class _Window(QtWidgets.QWidget):
    """A top-level window that records every request for OS activation."""

    def __init__(self, title: str) -> None:
        super().__init__()
        self.setWindowTitle(title)
        self.edit = QtWidgets.QLineEdit()
        self.edit.setObjectName(f"{title}_edit")
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(self.edit)
        self.os_activations = 0

    def activateWindow(self) -> None:
        self.os_activations += 1
        super().activateWindow()

    def raise_(self) -> None:
        self.os_activations += 1
        super().raise_()


def _settle(qapp: QtWidgets.QApplication) -> None:
    for _ in range(20):
        qapp.processEvents()


@pytest.fixture
def windows(qapp: QtWidgets.QApplication) -> Iterator[tuple[_Window, _Window]]:
    """Show a target window and a second window that holds the focus."""
    target, holder = _Window("target"), _Window("holder")
    target.show()
    holder.show()
    holder.activateWindow()
    _settle(qapp)
    assert holder.isActiveWindow()
    target.os_activations = holder.os_activations = 0

    yield target, holder
    target.close()
    holder.close()


def _assert_holder_untouched(holder: _Window) -> None:
    """Assert the holder is still the active window and received no text."""
    assert holder.isActiveWindow()
    assert QtWidgets.QApplication.activeWindow() is holder
    assert holder.edit.text() == ""


def test_keys_reach_a_background_window_without_taking_the_foreground(
    qapp: QtWidgets.QApplication, windows: tuple[_Window, _Window]
) -> None:
    """Keys and a shortcut arrive while another window stays in the foreground."""
    target, holder = windows
    registry = RefRegistry()
    keyboard = KeyboardInput(registry)

    keyboard.keys(ref=registry.register(target.edit), text="hello", method="keys")
    keyboard.keys(ref=registry.register(target.edit), keys="Ctrl+A")

    assert target.edit.text() == "hello"
    assert target.os_activations == 0  # the OS was never asked to move the foreground
    _assert_holder_untouched(holder)


def _assert_focused_without_activation(reply: JsonObject, target: _Window) -> None:
    """Assert the focus moved without any OS activation."""
    assert target.os_activations == 0
    assert reply["focus"] is not None
    assert reply["focus"]["object_name"] == "target_edit"


def test_focus_set_does_not_ask_the_os_to_activate(
    qapp: QtWidgets.QApplication, windows: tuple[_Window, _Window]
) -> None:
    """``focus(action="set")`` moves Qt focus without activating or raising the window."""
    target, _holder = windows
    registry = RefRegistry()
    keyboard = KeyboardInput(registry)

    reply = keyboard.focus(action="set", ref=registry.register(target.edit))

    _assert_focused_without_activation(reply, target)


def test_shortcuts_fire_in_a_background_window(
    qapp: QtWidgets.QApplication, windows: tuple[_Window, _Window]
) -> None:
    """Qt only runs shortcuts in the active window, so the target is made active in-process."""
    target, holder = windows
    fired: list[bool] = []
    action = (
        QtGui.QAction("go", target)
        if hasattr(QtGui, "QAction")
        else QtWidgets.QAction("go", target)  # type: ignore[attr-defined]
    )
    action.setShortcut("Ctrl+K")
    action.triggered.connect(lambda *_: fired.append(True))
    target.addAction(action)
    registry = RefRegistry()
    keyboard = KeyboardInput(registry)

    keyboard.keys(ref=registry.register(target.edit), keys="Ctrl+K")

    assert fired == [True]
    assert target.os_activations == 0
    assert holder.isActiveWindow()
