"""``qt_set_value`` / ``qt_type`` on Qt Quick Controls the first version got wrong.

Real QtQuick scene from ``tests/fixtures/qml/controls_values.qml`` (Basic style).
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from qtpy_mcp.probe._qt import QT_BINDING, QtCore, QtWidgets
from qtpy_mcp.reply_types import SetValueReply
from tests.test_qml_input import QtQuick, Scene, _destroy  # noqa: F401 (skips without QtQuick)

pytestmark = pytest.mark.skipif(
    QT_BINDING in ("PySide2", "PyQt5"),
    reason="these QML fixtures and QQuickWindow checks need Qt 6",
)


@pytest.fixture
def scene(qapp: QtWidgets.QApplication) -> Iterator[Scene]:
    """A loaded QML scene, destroyed after the test."""
    s = Scene(qapp, "controls_values.qml")

    yield s
    _destroy(qapp, s.window, s.engine)


def _prop(scene: Scene, name: str, prop: str) -> object:
    return scene.window.findChild(QtCore.QObject, name).property(prop)


def _expect_ordered_range(reply: SetValueReply) -> None:
    """Expect ordered range."""
    assert reply["ok"]
    assert reply["value"][0] > 95
    assert reply["value"][1] > reply["value"][0]


@pytest.mark.slow
def test_range_slider_takes_first_and_second(scene: Scene) -> None:
    """Range slider takes first and second."""
    reply = scene.actions.set_value(scene.ref("range"), [30, None])
    assert reply["ok"]
    assert [30.0, 80.0] == reply["value"]
    reply = scene.actions.set_value(scene.ref("range"), [None, 95])
    assert [30.0, 95.0] == reply["value"]
    # moving first past the old second must move second out of the way first
    reply = scene.actions.set_value(scene.ref("range"), [96, 99])
    _expect_ordered_range(reply)


def test_range_slider_rejects_a_scalar_and_a_step(scene: Scene) -> None:
    """Range slider rejects a scalar and a step."""
    with pytest.raises(ValueError, match="value=\\[first, second\\]"):
        scene.actions.set_value(scene.ref("range"), 3)

    with pytest.raises(ValueError, match="step is not supported"):
        scene.actions.set_value(scene.ref("range"), None, 1)


def test_tristate_checkbox_reaches_the_requested_state(scene: Scene) -> None:
    """Tristate checkbox reaches the requested state."""
    ref = scene.ref("tri")
    reply = scene.actions.set_value(ref, True)
    assert reply["ok"] and reply["checked"] is True
    assert 2 == reply["value"]
    reply = scene.actions.set_value(ref, False)
    assert reply["ok"] and reply["checked"] is False
    assert 0 == reply["value"]


def test_radio_button_cannot_be_unchecked(scene: Scene) -> None:
    """Radio button cannot be unchecked."""
    ref = scene.ref("radio")
    assert scene.actions.set_value(ref, True)["checked"] is True

    with pytest.raises(ValueError, match="exclusive"):
        scene.actions.set_value(ref, False)


def test_empty_combo_box_says_it_is_empty(scene: Scene) -> None:
    """Empty combo box says it is empty."""
    with pytest.raises(ValueError, match="no entries"):
        scene.actions.set_value(scene.ref("emptyCombo"), 0)


def test_editable_combo_accepts_text_that_is_not_an_entry(scene: Scene) -> None:
    """Editable combo accepts text that is not an entry."""
    ref = scene.ref("editCombo")
    reply = scene.actions.set_value(ref, "zz")
    assert reply["ok"] and reply["text"] == "zz"
    assert -1 == reply["current"]
    reply = scene.actions.set_value(ref, "b")  # an entry still selects it through the popup
    assert reply["ok"] and reply["current"] == 1


def _expect_rejected_text(reply: SetValueReply, scene: Scene) -> None:
    """Expect rejected text."""
    assert "50" == reply["text"]
    assert reply["ok"] is False
    assert scene.actions.set_value(scene.ref("plainField"), "new")["ok"] is True


def test_text_field_reports_what_the_validator_kept(scene: Scene) -> None:
    """Text field reports what the validator kept."""
    reply = scene.actions.set_value(scene.ref("limited"), "500")
    _expect_rejected_text(reply, scene)


def test_typing_into_read_only_or_disabled_fields_is_an_error(scene: Scene) -> None:
    """Typing into read only or disabled fields is an error."""
    with pytest.raises(ValueError, match="read-only"):
        scene.interactor.type_text(scene.ref("readonly"), "x")

    with pytest.raises(ValueError, match="disabled"):
        scene.interactor.type_text(scene.ref("disabled"), "x")

    with pytest.raises(ValueError, match="disabled"):
        scene.actions.set_value(scene.ref("disabled"), "x")

    assert "hello" == _prop(scene, "plainField", "text")
