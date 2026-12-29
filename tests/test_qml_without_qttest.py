"""Qt Quick input and signal spies in a binding that has no ``QtTest``.

Maya 2027's PySide6 6.8.3 ships no ``QtTest`` module, so every QML click, hover, drag, wheel and
signal spy used to fail there with "QtTest is not available in this binding". These tests hide
``QtTest`` from the probe (the real module stays importable for the test's own set-up) and drive
the same QML scene as ``test_qml_input.py``.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from qtpy_mcp.probe import _quick_input, _quick_widgets
from qtpy_mcp.probe._qt import QtWidgets
from qtpy_mcp.reply_types import InputReply
from tests.test_qml_input import QtQml, QtQuick, Scene, _destroy


@pytest.fixture
def scene(qapp: QtWidgets.QApplication, monkeypatch: pytest.MonkeyPatch) -> Iterator[Scene]:
    """A loaded QML scene, destroyed after the test."""
    s = Scene(qapp, "input_basic.qml")
    monkeypatch.setitem(_quick_input._MODULES, "QtTest", None)
    assert _quick_input.qtest() is None

    yield s
    _destroy(qapp, s.window, s.engine)


def _expect_click_result(result: InputReply, scene: Scene) -> None:
    """Expect click result."""
    assert result["ok"]
    assert 1 == scene.prop("clicks")
    assert "clicked" == scene.prop("status")


def test_click_button(scene: Scene) -> None:
    """Click button."""
    result = scene.mouse.mouse(scene.ref("button"))

    _expect_click_result(result, scene)


def test_double_click_and_hover(scene: Scene) -> None:
    """Double click and hover."""
    ref = scene.ref("mouseArea")

    scene.mouse.mouse(ref, action="double_click")
    assert 1 == scene.prop("doubleClicks")
    scene.mouse.mouse(ref, action="hover")
    assert "in" == scene.prop("hovered")
    scene.mouse.mouse(scene.ref("button"), action="hover")
    assert "out" == scene.prop("hovered")


def test_right_click_menu_choice(scene: Scene) -> None:
    """Right click menu choice."""
    scene.mouse.mouse(scene.ref("menuArea"), action="context_menu", choose="Copy")

    assert "copied" == scene.prop("status")


def test_wheel_scrolls_a_flickable(scene: Scene) -> None:
    """Wheel scrolls a flickable."""
    lv = scene.ref("list")
    scene.mouse.scroll(lv, to="top")

    result = scene.mouse.scroll(lv, dy=3)

    assert result["scrolled"]
    assert result["after"]["y"] > result["before"]["y"]


def test_drag_moves_the_slider_handle(scene: Scene) -> None:
    """Drag moves the slider handle."""
    slider_item = scene.window.findChild(QtQuick.QQuickItem, "slider")
    handle = QtQml.QQmlExpression(
        QtQml.QQmlEngine.contextForObject(slider_item), slider_item, "handle"
    ).evaluate()[0]
    before = slider_item.property("value")

    scene.drag.drag({"ref": scene.reg.register(handle)}, delta=[80, 0])

    assert slider_item.property("value") > before


def test_signal_spy_counts_a_qml_signal(scene: Scene) -> None:
    """Signal spy counts a QML signal."""
    slider = scene.window.findChild(QtQuick.QQuickItem, "slider")
    spy = _quick_widgets.signal_spy(slider, "valueChanged")

    scene.actions.set_value(scene.ref("slider"), 60)

    assert spy.count() >= 1
