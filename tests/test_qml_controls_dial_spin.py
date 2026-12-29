"""``qt_set_value`` on a Qt Quick ``Dial`` and a wrapping ``SpinBox``.

(``tests/fixtures/qml/controls_dial_spin.qml``, Basic style).
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from qtpy_mcp.probe._qt import QT_BINDING, QtCore, QtWidgets
from tests.test_qml_input import QtQuick, Scene, _destroy  # noqa: F401 (skips without QtQuick)

pytestmark = pytest.mark.skipif(
    QT_BINDING in ("PySide2", "PyQt5"),
    reason="these QML fixtures and QQuickWindow checks need Qt 6",
)


@pytest.fixture
def scene(qapp: QtWidgets.QApplication) -> Iterator[Scene]:
    """A loaded QML scene, destroyed after the test."""
    s = Scene(qapp, "controls_dial_spin.qml")

    yield s
    _destroy(qapp, s.window, s.engine)


def _value(scene: Scene, name: str) -> float:
    control = scene.window.findChild(QtCore.QObject, name)

    return float(control.property("value"))


@pytest.mark.parametrize("goal", [0, 5, 10, 2.5, 9, 7.3])
def test_dial_reaches_values_in_any_order(scene: Scene, goal: float) -> None:
    """Dial reaches values in any order."""
    ref = scene.ref("dial")
    # Go to the far end first so the next jump is more than half a turn.
    scene.actions.set_value(ref, 10 if goal < 5 else 0)
    reply = scene.actions.set_value(ref, goal)
    assert reply["ok"]
    assert _value(scene, "dial") == pytest.approx(goal, abs=0.2)


def test_dial_step_and_range(scene: Scene) -> None:
    """Dial step and range."""
    ref = scene.ref("dial")
    scene.actions.set_value(ref, 4)
    assert scene.actions.set_value(ref, None, 2)["ok"]
    assert _value(scene, "dial") == pytest.approx(6, abs=0.2)

    with pytest.raises(ValueError, match="out of range"):
        scene.actions.set_value(ref, 11)


def test_dial_with_pointer_drag_input_is_rejected(scene: Scene) -> None:
    """Dial with pointer drag input is rejected."""
    with pytest.raises(ValueError, match="circular"):
        scene.actions.set_value(scene.ref("hdial"), 5)


def _expect_wrap_past_end(ref: str, scene: Scene) -> None:
    """Expect wrap past end."""
    assert scene.actions.set_value(ref, None, 1)["ok"]
    assert 0 == _value(scene, "wrapSpin")
    assert scene.actions.set_value(ref, None, -1)["ok"]


def _expect_wrap_past_start(ref: str, scene: Scene) -> None:
    """Expect wrap past start."""
    assert 3 == _value(scene, "wrapSpin")
    assert scene.actions.set_value(ref, None, 6)["ok"]
    assert 1 == _value(scene, "wrapSpin")


def test_wrapping_spin_box_steps_round_the_end(scene: Scene) -> None:
    """Wrapping spin box steps round the end."""
    ref = scene.ref("wrapSpin")
    _expect_wrap_past_end(ref, scene)
    _expect_wrap_past_start(ref, scene)


def test_spin_box_without_wrap_still_rejects_stepping_past_the_end(scene: Scene) -> None:
    """Spin box without wrap still rejects stepping past the end."""
    with pytest.raises(ValueError, match="out of range"):
        scene.actions.set_value(scene.ref("fixedSpin"), None, 1)
