"""``qt_item_view`` and ``qt_container`` on Maya: views built for the test and Maya's own UI."""

# ruff: noqa: E501  (long Maya script and MEL strings)

from __future__ import annotations

import json

import pytest

from tests.maya.conftest import FIXTURES, MayaApp
from tests.real.conftest import text_of

SCRIPT = FIXTURES / "scripts" / "menus_views.py"


def _eval(maya: MayaApp, expression: str) -> object:
    return json.loads(maya.py(f"__import__('json').dumps({expression})"))


@pytest.fixture
def views(maya: MayaApp) -> MayaApp:
    maya.mel("file -f -new")
    maya.mel("polyCube -n boxA; polyCube -n boxB; polySphere -n ball; select -cl")
    maya.run_script(SCRIPT)
    return maya


def _selection(maya: MayaApp) -> object:
    return _eval(maya, "sorted(__import__('maya.cmds').cmds.ls(sl=True))")


def test_tree_count_and_read_list_scene_nodes(views: MayaApp) -> None:
    tree = views.ref(object_name="qtmcpTree")

    counted = json.loads(views.text("qt_item_view", ref=tree, action="count"))
    read = views.text("qt_item_view", ref=tree, action="read")

    assert counted["rows"] == 3
    for node in ("boxA", "boxB", "ball"):
        assert node in read


def test_tree_select_row_selects_the_maya_node(views: MayaApp) -> None:
    tree = views.ref(object_name="qtmcpTree")

    views.text("qt_item_view", ref=tree, action="select", text="boxB", exact=True)

    assert _selection(views) == ["boxB"]


def test_tree_select_several_rows_selects_all_nodes(views: MayaApp) -> None:
    tree = views.ref(object_name="qtmcpTree")

    views.text("qt_item_view", ref=tree, action="select", texts=["boxA", "ball"])

    assert _selection(views) == ["ball", "boxA"]
    assert "boxA" in views.text("qt_item_view", ref=tree, action="selected")


def test_tree_find_returns_matching_rows(views: MayaApp) -> None:
    tree = views.ref(object_name="qtmcpTree")

    out = views.text("qt_item_view", ref=tree, action="find", text="box")

    assert "boxA" in out and "boxB" in out and "ball" not in out


def test_tree_sort_descending_reorders_rows(views: MayaApp) -> None:
    tree = views.ref(object_name="qtmcpTree")

    views.text("qt_item_view", ref=tree, action="sort", column=0, order="desc")
    read = views.text("qt_item_view", ref=tree, action="read")

    assert read.index("boxB") < read.index("boxA") < read.index("ball")


def test_table_edit_cell_moves_the_node(views: MayaApp) -> None:
    table = views.ref(object_name="qtmcpTable")
    name = json.loads(views.text("qt_item_view", ref=table, action="read"))["rows"][0]["cells"][0]

    views.text("qt_item_view", ref=table, action="edit", row=0, column=1, value="4.5")

    assert _eval(views, f"__import__('maya.cmds').cmds.getAttr({name + '.translateX'!r})") == 4.5


def test_list_widget_select_and_current_item(views: MayaApp) -> None:
    listw = views.ref(object_name="qtmcpListW")

    views.text("qt_item_view", ref=listw, action="select", text="beta", exact=True)

    assert _eval(views, "__import__('__main__').qtmcp_views_state['list_current']") == "beta"


def test_maya_outliner_is_not_an_item_view_and_says_so(maya: MayaApp) -> None:
    outliner = maya.ref(object_name="outlinerPanel1")

    result = maya.call("qt_item_view", ref=outliner, action="count")

    assert result.is_error
    assert "view" in text_of(result).lower()


def test_container_info_and_select_on_a_qtabwidget(views: MayaApp) -> None:
    tabs = views.ref(object_name="qtmcpQtTabs")

    info = views.text("qt_container", ref=tabs, action="info")
    views.text("qt_container", ref=tabs, action="select", target="Two")

    assert "One" in info and "Two" in info
    assert (
        _eval(
            views,
            "[w for w in __import__('PySide6.QtWidgets', fromlist=['x']).QApplication.allWidgets() if w.objectName()=='qtmcpQtTabs'][0].currentIndex()",
        )
        == 1
    )


def test_container_on_cmds_tablayout(maya: MayaApp) -> None:
    maya.run_script(FIXTURES / "scripts" / "ui_window.py")
    maya.py_exec(
        "from PySide6 import QtWidgets\n"
        "import maya.OpenMayaUI as omui, shiboken6\n"
        "outer = shiboken6.wrapInstance(int(omui.MQtUtil.findControl('qtmcpTabs')), QtWidgets.QWidget)\n"
        "outer.findChild(QtWidgets.QTabWidget).setObjectName('qtmcpInnerTabs')\n"
    )
    inner = maya.ref(object_name="qtmcpInnerTabs")

    maya.text("qt_container", ref=inner, action="select", target="Two")

    assert (
        _eval(
            maya, "__import__('maya.cmds').cmds.tabLayout('qtmcpTabs', q=True, selectTabIndex=True)"
        )
        == 2
    )
    assert str(_eval(maya, "__import__('__main__').qtmcp_state['tab']")).endswith("qtmcpTabTwo")


def test_container_on_the_cmds_layout_wrapper_says_what_it_is(maya: MayaApp) -> None:
    maya.run_script(FIXTURES / "scripts" / "ui_window.py")

    result = maya.call(
        "qt_container", ref=maya.ref(object_name="qtmcpTabs"), action="select", target="Two"
    )

    assert result.is_error
    assert "not supported on" in text_of(result)
