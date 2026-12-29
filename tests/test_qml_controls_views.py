"""Qt Quick Controls containers and views through the QML-aware tools.

The tools are ``qt_container``, ``qt_scroll`` and ``qt_item_view``
(``tests/fixtures/qml/controls_views.qml``; Qt 6 only, unversioned imports).
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from qtpy_mcp.probe._qt import QT_BINDING, QtWidgets
from qtpy_mcp.reply_types import ContainerReply, ItemViewReply, SetValueReply
from tests.test_qml_input import QtQuick, Scene, _destroy  # noqa: F401 (skips without QtQuick)

pytestmark = pytest.mark.skipif(
    QT_BINDING in ("PySide2", "PyQt5"), reason="the fixture needs Qt 6 (TableView selectionModel)"
)


@pytest.fixture
def scene(qapp: QtWidgets.QApplication) -> Iterator[Scene]:
    """A loaded QML scene, destroyed after the test."""
    s = Scene(qapp, "controls_views.qml")

    yield s
    _destroy(qapp, s.window, s.engine)


def _expect_pages_selectable(info: ContainerReply | SetValueReply, ref: str, scene: Scene) -> None:
    """Expect pages selectable."""
    assert info["pages"] == ["firstPage", "beta", "gamma"]
    assert scene.actions.container(ref, "select", "gamma")["current"] == 2
    assert scene.actions.container(ref, "select", "1")["current"] == 1


def test_swipe_view_pages_are_listed_and_selected_by_label(scene: Scene) -> None:
    """Swipe view pages are listed and selected by label."""
    ref = scene.ref("swipe")
    info = scene.actions.container(ref, "info")
    _expect_pages_selectable(info, ref, scene)

    with pytest.raises(ValueError, match="No page 'nope'"):
        scene.actions.container(ref, "select", "nope")


def test_stack_view_reports_its_pages(scene: Scene) -> None:
    """Stack view reports its pages."""
    ref = scene.ref("stack")
    info = scene.actions.container(ref, "info")
    assert info["count"] == 1
    assert info["pages"] == ["stackRoot"]

    with pytest.raises(ValueError, match="only action='info'"):
        scene.actions.container(ref, "select", 0)


def test_scroll_view_scrolls_and_clamps(scene: Scene) -> None:
    """Scroll view scrolls and clamps."""
    ref = scene.ref("scroll")
    reply = scene.actions.container(ref, "scroll", y=100000)
    assert reply["max_y"] > 0
    assert reply["y"] == pytest.approx(reply["max_y"])  # not 100000: the content ends there
    reply = scene.actions.container(ref, "scroll", y=-50)
    assert reply["y"] == 0
    moved = scene.interactor._quick.scroll(ref, to="bottom")
    assert moved["scrolled"] and moved["after"] is not None


def _expect_truncated_miss(miss: ItemViewReply) -> None:
    """Expect truncated miss."""
    assert miss["count"] == 0
    assert miss["truncated"] is True
    assert miss["searched"] == 2000


@pytest.mark.slow
def test_find_in_a_huge_model_says_when_it_stopped_searching(scene: Scene) -> None:
    """Find in a huge model says when it stopped searching."""
    ref = scene.ref("big")
    miss = scene.views.item_view(ref, action="find", text="Row 40000")
    _expect_truncated_miss(miss)
    hit = scene.views.item_view(ref, action="find", text="Row 150", exact=True)
    assert hit["count"] == 1


def test_table_view_selection_model_is_reported(scene: Scene) -> None:
    """Table view selection model is reported."""
    ref = scene.ref("table")
    assert scene.views.item_view(ref, action="selected")["selected"] == []
    picked = scene.views.item_view(ref, action="select", text="pear")
    assert picked["selected"] is True
    assert scene.views.item_view(ref, action="selected")["selected"] == [{"row": 1, "column": 0}]
    scene.views.item_view(ref, action="select", row=2)
    assert scene.views.item_view(ref, action="selected")["selected"] == [{"row": 2, "column": 0}]
