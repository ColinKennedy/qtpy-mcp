"""Input aimed at a closed or hidden Qt Quick window fails instead of reporting ok.

``QQuickItem.isVisible()`` stays true once the window is closed, so these calls used to
deliver events into a scene nobody can see and still answer ``ok``.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from qtpy_mcp.probe._qt import QT_BINDING, QtWidgets
from qtpy_mcp.probe.expectations import _AutoWaitTimeout
from tests.test_qml_input import QtQuick, Scene, _destroy

pytestmark = pytest.mark.skipif(
    QT_BINDING in ("PySide2", "PyQt5"),
    reason="these QML fixtures and QQuickWindow checks need Qt 6",
)


@pytest.fixture
def closed(qapp: QtWidgets.QApplication) -> Iterator[Scene]:
    """A scene whose window has been closed."""
    s = Scene(qapp, "input_basic.qml")
    s.window.close()
    qapp.processEvents()
    assert not s.window.isVisible()

    yield s
    _destroy(qapp, s.window, s.engine)


def _text(scene: Scene) -> object:
    return scene.window.findChild(QtQuick.QQuickItem, "field").property("text")


def test_click_on_closed_window_is_rejected(closed: Scene) -> None:
    """Click on closed window is rejected."""
    with pytest.raises(ValueError, match="not visible"):
        closed.mouse.mouse(closed.ref("button"))

    assert closed.prop("clicks") == 0


def test_hover_move_and_window_ref_are_rejected(closed: Scene) -> None:
    """Hover move and window ref are rejected."""
    with pytest.raises(ValueError, match="not visible"):
        closed.mouse.mouse(closed.ref("button"), action="move")

    with pytest.raises(ValueError, match="not visible"):
        closed.mouse.mouse(closed.reg.register(closed.window), position=[5, 5])

    assert closed.prop("clicks") == 0


def test_keys_and_focus_on_closed_window_are_rejected(closed: Scene) -> None:
    """Keys and focus on closed window are rejected."""
    with pytest.raises(ValueError, match="not visible"):
        closed.keyboard.keys(ref=closed.ref("field"), text="abc")

    with pytest.raises(ValueError, match="not visible"):
        closed.keyboard.focus(ref=closed.ref("field"))

    assert _text(closed) == ""


def test_scroll_on_closed_window_is_rejected(closed: Scene) -> None:
    """Scroll on closed window is rejected."""
    with pytest.raises(ValueError, match="not visible"):
        closed.mouse.scroll(closed.ref("button"), dy=1)


def test_force_still_sends_to_a_closed_window(closed: Scene) -> None:
    """Force still sends to a closed window."""
    result = closed.mouse.mouse(closed.ref("button"), force=True)
    assert result["ok"]
    assert closed.prop("clicks") == 1


def test_auto_wait_times_out_on_closed_window(closed: Scene) -> None:
    """Auto wait times out on closed window."""
    params = {"ref": closed.ref("button"), "wait_timeout_ms": 100}

    with pytest.raises(_AutoWaitTimeout, match="not visible"):
        closed.auto_wait.ensure_ready("mouse", params)


def test_reshown_window_accepts_input_again(closed: Scene) -> None:
    """Reshown window accepts input again."""
    closed.window.show()
    closed.mouse.mouse(closed.ref("button"))
    assert closed.prop("clicks") == 1
