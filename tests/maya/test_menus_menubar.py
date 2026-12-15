"""``qt_menu``, ``qt_menu_items`` and ``qt_active_popup`` on Maya's main menu bar."""

# ruff: noqa: E501  (long Maya script and MEL strings)

from __future__ import annotations

import json
import re

from tests.maya.conftest import MayaApp
from tests.real.conftest import text_of


def _nodes(maya: MayaApp, pattern: str) -> list[str]:
    return list(
        json.loads(
            maya.py(
                f"__import__('json').dumps(__import__('maya.cmds').cmds.ls({pattern!r}, transforms=True))"
            )
        )
    )


def _new_scene(maya: MayaApp) -> None:
    maya.mel("file -f -new")


def test_menu_lists_the_top_level_of_mayas_menu_bar(maya: MayaApp) -> None:
    out = maya.text("qt_menu", path="", action="list")

    for title in ("File", "Edit", "Create", "Modify", "Windows"):
        assert title in out


def test_menu_lists_nested_items(maya: MayaApp) -> None:
    out = maya.text("qt_menu", path="Create > Polygon Primitives", action="list")

    assert "Cube" in out
    assert "Sphere" in out


def test_menu_trigger_create_cube_makes_a_node(maya: MayaApp) -> None:
    _new_scene(maya)
    assert _nodes(maya, "pCube*") == []

    maya.text("qt_menu", path="Create > Polygon Primitives > Cube", action="trigger")

    assert _nodes(maya, "pCube*") == ["pCube1"]
    assert maya.py("__import__('maya.cmds').cmds.ls(sl=True)") == "['pCube1']"


def test_menu_trigger_select_all_selects_the_scene(maya: MayaApp) -> None:
    _new_scene(maya)
    maya.mel("polyCube -n boxA; polyCube -n boxB; select -cl")
    assert maya.py("__import__('maya.cmds').cmds.ls(sl=True)") == "[]"

    maya.text("qt_menu", path="Select > All", action="trigger")

    assert sorted(
        json.loads(maya.py("__import__('json').dumps(__import__('maya.cmds').cmds.ls(sl=True))"))
    ) == [
        "boxA",
        "boxB",
    ]


def test_menu_check_reads_state_without_triggering(maya: MayaApp) -> None:
    _new_scene(maya)

    out = maya.text("qt_menu", path="Create > Polygon Primitives > Cube", action="check")

    assert "Cube" in out
    assert _nodes(maya, "pCube*") == []


def test_menu_unknown_item_lists_what_exists(maya: MayaApp) -> None:
    result = maya.call("qt_menu", path="Create > No Such Thing", action="trigger")

    assert result.is_error
    assert "No menu item" in text_of(result)
    assert "Polygon Primitives" in text_of(result)


def test_menu_on_the_main_window_ref(maya: MayaApp) -> None:
    window = maya.ref(object_name="MayaWindow")

    out = maya.text("qt_menu", path="", action="list", ref=window)

    assert "Create" in out


def test_menu_items_of_a_menu_bar_menu(maya: MayaApp) -> None:
    created = json.loads(
        maya.text("qt_menu", path="Create", action="list", ref=maya.ref(object_name="MayaWindow"))
    )
    assert created["items"]

    found = maya.text(
        "qt_find_widget", class_name="QMenu", object_name="outlinerPanel1Popup", visible_only=False
    )
    menu_ref = re.search(r"\[ref=([^\]]+)\]", found)
    assert menu_ref, found
    assert maya.text("qt_menu_items", ref=menu_ref.group(1))


def test_active_popup_reports_an_open_menu_and_none_after_close(maya: MayaApp) -> None:
    maya.py_exec(
        """
from PySide6 import QtWidgets, QtCore, QtGui
import __main__
__main__.qtmcp_popup = QtWidgets.QMenu(QtWidgets.QApplication.topLevelWidgets()[0])
__main__.qtmcp_popup.setObjectName('qtmcpPopup')
__main__.qtmcp_popup.addAction('Alpha')
__main__.qtmcp_popup.addAction('Beta')
__main__.qtmcp_popup.popup(QtCore.QPoint(300, 300))
"""
    )

    shown = maya.text("qt_active_popup")
    maya.py_exec("__import__('__main__').qtmcp_popup.close()")
    gone = maya.text("qt_active_popup")

    assert "qtmcpPopup" in shown
    assert "No active popup" in gone
