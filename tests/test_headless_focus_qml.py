"""Qt Quick: ``input_mode="qt"`` types into a window that is not the foreground window.

Same contract as ``test_headless_focus``: another window holds the foreground and the QML
window must receive keys without ``requestActivate()`` and without taking the foreground.
"""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest

from qtpy_mcp.probe._qt import QtWidgets

os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

from typing import TYPE_CHECKING, Protocol

from tests.test_qml_input import QtQuick, Scene, _destroy

if TYPE_CHECKING:
    from qtpy_mcp.json_types import JsonObject


class _Focusable(Protocol):
    """An item that reports whether it holds the focus."""

    def hasFocus(self) -> bool:
        """Return whether the item has the focus."""


@pytest.fixture
def scene(qapp: QtWidgets.QApplication) -> Iterator[Scene]:
    """Load the QML scene used by these tests."""
    s = Scene(qapp, "os_foreground.qml")

    yield s
    _destroy(qapp, s.window, s.engine)


@pytest.fixture
def holder(qapp: QtWidgets.QApplication, scene: Scene) -> Iterator[QtWidgets.QWidget]:
    """Show a widget that holds the focus instead of the QML window."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    widget = QtWidgets.QWidget()
    widget.show()
    widget.activateWindow()

    for _ in range(20):
        qapp.processEvents()

    assert widget.isActiveWindow()
    assert not scene.window.isActive()

    yield widget
    widget.close()


def test_qml_keys_type_into_a_background_window_without_foreground(
    scene: Scene, holder: QtWidgets.QWidget, monkeypatch: pytest.MonkeyPatch
) -> None:
    """QML typing works without calling ``requestActivate`` on the background window."""
    requests: list[bool] = []
    monkeypatch.setattr(type(scene.window), "requestActivate", lambda self: requests.append(True))

    scene.keyboard.keys(ref=scene.ref("field"), text="abc", method="keys")

    field = scene.window.findChild(QtQuick.QQuickItem, "field")
    assert "abc" == field.property("text")
    assert [] == requests  # never asked the OS for the foreground
    assert holder.isActiveWindow()
    assert not scene.window.isActive()


def _assert_unconfirmed_focus(field: _Focusable, reply: JsonObject) -> None:
    """Assert the field has focus and the reply does not claim it is confirmed."""
    assert field.hasFocus()
    assert reply["focus_confirmed"] is False
    assert "field" == reply["requested"]["object_name"]


def test_qml_focus_set_does_not_take_the_foreground(
    scene: Scene, holder: QtWidgets.QWidget
) -> None:
    """The reply reports unconfirmed focus when the QML window is not active."""
    reply = scene.keyboard.focus(action="set", ref=scene.ref("field"))

    field = scene.window.findChild(QtQuick.QQuickItem, "field")
    # Qt Quick only reports *active* focus in a window the OS activated; the item still holds
    # the scene's logical focus and the reply says so instead of pretending.
    _assert_unconfirmed_focus(field, reply)
    assert holder.isActiveWindow()
