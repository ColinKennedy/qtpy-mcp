"""``qt_scroll`` on Qt Quick controls that are not Flickables.

They are PathView, SwipeView, Tumbler and ScrollBar (``tests/fixtures/qml/controls_scroll.qml``,
Basic style; Qt 6 only). A wheel event does
nothing to them, so ``qt_scroll`` used to answer ``ok`` while nothing moved.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._qt import QT_BINDING, QtCore, QtWidgets
from qtpy_mcp.probe._quick_protocols import QuickItemLike
from qtpy_mcp.reply_types import InputReply
from tests.test_qml_input import QtQuick, Scene, _destroy  # noqa: F401 (skips without QtQuick)

pytestmark = pytest.mark.skipif(
    QT_BINDING in ("PySide2", "PyQt5"), reason="the fixture needs Qt 6 (unversioned imports)"
)


@pytest.fixture
def scene(qapp: QtWidgets.QApplication) -> Iterator[Scene]:
    """A loaded QML scene, destroyed after the test."""
    s = Scene(qapp, "controls_scroll.qml")

    yield s
    _destroy(qapp, s.window, s.engine)


def _prop(scene: Scene, name: str, prop: str) -> float:
    item = scene.window.findChild(QtCore.QObject, name)
    assert item is not None, name

    return float(item.property(prop))


def _expect_two_notches(name: str, reply: InputReply, scene: Scene) -> None:
    """Expect two notches."""
    assert reply["ok"] and reply["scrolled"]
    assert reply["value_before"] == 0 and reply["value_after"] == 2
    assert _prop(scene, name, "currentIndex") == 2


def _expect_index_steps_both_ways(name: str, ref: str, scene: Scene) -> None:
    """Expect index steps both ways."""
    assert scene.mouse.scroll(ref, dy=-1)["value_after"] == 1
    assert _prop(scene, name, "currentIndex") == 1
    # Horizontal notches step too (dx > 0 is forward).
    assert scene.mouse.scroll(ref, dx=1)["value_after"] == 2


@pytest.mark.parametrize("name", ["path", "swipe", "tumbler", "wrapTumbler"])
def test_wheel_notches_step_the_current_index(scene: Scene, name: str) -> None:
    """Wheel notches step the current index."""
    ref = scene.ref(name)
    reply = scene.mouse.scroll(ref, dy=2)
    _expect_two_notches(name, reply, scene)
    _expect_index_steps_both_ways(name, ref, scene)


@pytest.mark.parametrize(("name", "last"), [("path", 7), ("swipe", 2), ("tumbler", 9)])
def test_to_end_and_back_to_start(scene: Scene, name: str, last: int) -> None:
    """To end and back to start."""
    ref = scene.ref(name)
    assert scene.mouse.scroll(ref, to="bottom")["value_after"] == last
    assert _prop(scene, name, "currentIndex") == last
    assert scene.mouse.scroll(ref, to="top")["value_after"] == 0


def test_swipe_view_stops_at_its_last_page_and_says_so(scene: Scene) -> None:
    """Swipe view stops at its last page and says so."""
    ref = scene.ref("swipe")
    reply = scene.mouse.scroll(ref, dy=50)
    assert reply["ok"] and reply["value_after"] == 2
    again = scene.mouse.scroll(ref, dy=1)
    assert again["ok"] and again["scrolled"] is False
    assert "already" in again["note"]


def test_path_view_and_wrapping_tumbler_loop_but_plain_tumbler_clamps(scene: Scene) -> None:
    """Path view and wrapping tumbler loop but plain tumbler clamps."""
    assert scene.mouse.scroll(scene.ref("path"), dy=-1)["value_after"] == 7
    assert scene.mouse.scroll(scene.ref("wrapTumbler"), dy=-1)["value_after"] == 4
    assert scene.mouse.scroll(scene.ref("tumbler"), dy=-1)["scrolled"] is False


def test_row_jumps_to_an_index_and_rejects_a_missing_one(scene: Scene) -> None:
    """Row jumps to an index and rejects a missing one."""
    ref = scene.ref("path")
    assert scene.mouse.scroll(ref, row=5)["value_after"] == 5

    with pytest.raises(ValueError, match="out of range"):
        scene.mouse.scroll(ref, row=99)

    with pytest.raises(ValueError, match="by index"):
        scene.mouse.scroll(ref, text="P3")


def test_scrolling_nothing_is_rejected_not_reported_ok(scene: Scene) -> None:
    """Scrolling nothing is rejected not reported OK."""
    with pytest.raises(ValueError, match="Give dx/dy"):
        scene.mouse.scroll(scene.ref("path"))


def _expect_position_clamped(ref: str, scene: Scene) -> None:
    """Expect position clamped."""
    assert scene.mouse.scroll(ref, dy=3)["value_after"] == pytest.approx(0.3)
    assert _prop(scene, "bar", "position") == pytest.approx(0.3)
    assert scene.mouse.scroll(ref, dy=100)["value_after"] == pytest.approx(0.8)


def test_scroll_bar_moves_its_position_and_clamps(scene: Scene) -> None:
    """Scroll bar moves its position and clamps."""
    ref = scene.ref("bar")  # size 0.2, so position runs 0..0.8, default step 0.1
    _expect_position_clamped(ref, scene)
    assert scene.mouse.scroll(ref, to="top")["value_after"] == 0
    assert scene.mouse.scroll(ref, to="end")["value_after"] == pytest.approx(0.8)


def test_an_attached_scroll_bar_scrolls_its_list(scene: Scene) -> None:
    """An attached scroll bar scrolls its list."""
    ref = scene.ref("attachedBar")
    before = _prop(scene, "listWithBar", "contentY")
    assert scene.mouse.scroll(ref, dy=3)["scrolled"]
    assert _prop(scene, "listWithBar", "contentY") > before


def _inner_leaf(name: str, scene: Scene) -> QuickItemLike:
    """The deepest item of the list inside the control called ``name``."""
    tumbler = scene.window.findChild(QtCore.QObject, name)
    inner = tumbler.property("contentItem")  # a ListView, or a PathView when it wraps

    return list(_quick.iter_items(inner))[-1]


def _scroll_inner_leaf(name: str, scene: Scene) -> InputReply:
    """Scroll one notch on the inner leaf of the control called ``name``."""
    leaf = _inner_leaf(name, scene)

    return scene.mouse.scroll(scene.reg.register(leaf), dy=1)


@pytest.mark.parametrize("name", ["tumbler", "wrapTumbler", "swipe"])
def test_an_inner_item_scrolls_its_control_not_the_list_inside_it(scene: Scene, name: str) -> None:
    """An inner item scrolls its control not the list inside it."""
    reply = _scroll_inner_leaf(name, scene)
    assert reply["control"] == _quick.qml_type(scene.window.findChild(QtCore.QObject, name))
    assert _prop(scene, name, "currentIndex") == 1


def test_a_list_view_still_scrolls_with_the_wheel(scene: Scene) -> None:
    """A list view still scrolls with the wheel."""
    ref = scene.ref("listWithBar")
    reply = scene.mouse.scroll(ref, dy=2)
    assert "control" not in reply
    assert reply["after"] is not None
