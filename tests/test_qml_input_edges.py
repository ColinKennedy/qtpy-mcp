"""Qt Quick input edge cases: items destroyed by their own handler, focus that does not land."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from qtpy_mcp.probe._qt import QT_BINDING, QtWidgets
from qtpy_mcp.reply_types import InputReply
from tests.test_qml_input import Scene, _destroy

pytestmark = pytest.mark.skipif(
    QT_BINDING in ("PySide2", "PyQt5"),
    reason="these QML fixtures and QQuickWindow checks need Qt 6",
)


@pytest.fixture
def scene(qapp: QtWidgets.QApplication) -> Iterator[Scene]:
    """A loaded QML scene, destroyed after the test."""
    s = Scene(qapp, "input_edge.qml")

    yield s
    _destroy(qapp, s.window, s.engine)


def _expect_deleted_target_reply(ref: str, result: InputReply) -> None:
    """Expect deleted target reply."""
    assert result["ok"]
    assert result["target_deleted"] is True
    assert result["target"]["ref"] == ref


def test_click_on_item_destroyed_by_its_press_handler_reports_ok(scene: Scene) -> None:
    """Click on item destroyed by its press handler reports OK."""
    ref = scene.ref("doomedArea")
    result = scene.mouse.mouse(ref, action="press")
    _expect_deleted_target_reply(ref, result)
    # the release still goes to the window, so no button is left held
    scene.mouse.mouse(scene.ref("first"), action="release")


def test_focus_set_on_focus_scope_confirms_the_child(scene: Scene) -> None:
    """Focus set on focus scope confirms the child."""
    reply = scene.keyboard.focus(action="set", ref=scene.ref("second"))
    assert reply["focus_confirmed"] is True
    assert reply["focus"]["object_name"] == "second"


def test_focus_set_on_disabled_item_is_not_confirmed(scene: Scene) -> None:
    """Focus set on disabled item is not confirmed."""
    reply = scene.keyboard.focus(action="set", ref=scene.ref("locked"))
    assert reply["focus_confirmed"] is False
    assert reply["requested"]["object_name"] == "locked"
