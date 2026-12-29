"""Menus, tool bars, views and Qt.labs models through the QML-aware tools.

(``tests/fixtures/qml/controls_menus_grid.qml``, ``controls_labs.qml``; Qt 6 only).
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from qtpy_mcp.probe._qt import QT_BINDING, QtCore, QtWidgets, native
from qtpy_mcp.probe.itemviews import ItemViewActions
from qtpy_mcp.probe.ref_registry import RefRegistry
from tests.test_qml_input import FIXTURES, QtQml, QtQuick, Scene, _destroy  # noqa: F401

pytestmark = pytest.mark.skipif(
    QT_BINDING in ("PySide2", "PyQt5"), reason="the fixtures use Qt 6 imports"
)


@pytest.fixture
def scene(qapp: QtWidgets.QApplication) -> Iterator[Scene]:
    """A loaded QML scene, destroyed after the test."""
    s = Scene(qapp, "controls_menus_grid.qml")

    yield s
    _destroy(qapp, s.window, s.engine)


def test_menu_bar_path_triggers_actions_items_and_submenus(scene: Scene) -> None:
    """Menu bar path triggers actions items and submenus."""
    menu = scene.actions.menu_path
    assert [i["text"] for i in menu("", None, "list")["items"]] == ["File", "Edit"]
    menu("File > New")
    assert scene.prop("picked") == "New"
    menu("File > Recent > a.txt")
    assert scene.prop("picked") == "a.txt"

    with pytest.raises(ValueError, match="disabled"):
        menu("File > Disabled")

    assert menu("File > Check", None, "check")["checked"] is False
    menu("File > Check")
    assert menu("File > Check", None, "check")["checked"] is True


def test_tool_bar_buttons_click_and_disabled_ones_are_refused(scene: Scene) -> None:
    """Tool bar buttons click and disabled ones are refused."""
    scene.interactor.click(scene.ref("tb1"))
    assert scene.prop("picked") == "Save"

    with pytest.raises(ValueError, match="disabled"):
        scene.interactor.click(scene.ref("tb2"))

    assert scene.actions.set_value(scene.ref("tb4"), True)["checked"] is True


def test_grid_view_reports_columns_and_selects_far_cells(scene: Scene) -> None:
    """Grid view reports columns and selects far cells."""
    ref = scene.ref("grid")
    count = scene.views.item_view(ref, action="count")
    assert count["rows"] == 40
    assert count["columns"] == 5  # 300 px wide, 60 px cells
    scene.views.item_view(ref, action="select", row=35)
    assert scene.prop("picked") == "g35"
    empty = scene.views.item_view(scene.ref("grid0"), action="count")
    assert empty["rows"] == 0


def test_path_view_finds_and_selects_delegates(scene: Scene) -> None:
    """Path view finds and selects delegates."""
    ref = scene.ref("path")
    assert scene.views.item_view(ref, action="find", text="p2")["matches"][0]["row"] == 2
    picked = scene.views.item_view(ref, action="select", row=2)
    assert picked["delegate"]["text"] == "p2"


def test_empty_views_report_no_selection(scene: Scene) -> None:
    """Empty views report no selection."""
    assert scene.views.item_view(scene.ref("path0"), action="selected")["current_index"] == -1
    assert scene.views.item_view(scene.ref("grid0"), action="selected")["current_index"] == -1


class LabsScene:
    """A QML scene using the Qt.labs models."""

    def __init__(self, folder: Path) -> None:
        """Load the scene over ``folder``."""
        self.engine = QtQml.QQmlApplicationEngine()
        url = QtCore.QUrl.fromLocalFile(str(folder))
        self.engine.rootContext().setContextProperty("folderUrl", url)
        self.engine.load(str(FIXTURES / "controls_labs.qml"))
        roots = self.engine.rootObjects()

        if not roots:
            pytest.skip("Qt.labs.platform / folderlistmodel are not installed")

        self.window = roots[0]
        native("QtTest").QTest.qWaitForWindowExposed(self.window)

        for _ in range(20):  # FolderListModel fills in asynchronously
            QtWidgets.QApplication.processEvents()

        self.reg = RefRegistry()


@pytest.fixture
def labs(qapp: QtWidgets.QApplication, tmp_path: Path) -> Iterator[LabsScene]:
    """The Qt.labs controls scene over a folder of files."""
    for name in ("one.txt", "two.txt", "three.txt"):
        (tmp_path / name).write_text("x")

    scene = LabsScene(tmp_path)

    yield scene
    _destroy(qapp, scene.window, scene.engine)


def test_labs_platform_menu_bar_is_listed_and_triggered(labs: LabsScene) -> None:
    """Labs platform menu bar is listed and triggered."""
    from qtpy_mcp.probe.widget_actions import WidgetActions

    actions = WidgetActions(labs.reg)
    assert [i["text"] for i in actions.menu_path("", None, "list")["items"]] == ["Lab"]
    items = actions.menu_path("Lab", None, "list")["items"]
    assert [i["text"] for i in items] == ["LabItem", "LabCheck"]
    actions.menu_path("Lab > LabItem")
    assert labs.window.property("picked") == "LabItem"
    actions.menu_path("Lab > LabCheck")
    assert actions.menu_path("Lab > LabCheck", None, "check")["checked"] is True


def test_folder_list_model_rows_match_on_the_file_name(labs: LabsScene) -> None:
    """Folder list model rows match on the file name."""
    views = ItemViewActions(labs.reg)
    ref = labs.reg.register(labs.window.findChild(QtCore.QObject, "files"))

    # FolderListModel scans the folder asynchronously: wait for its rows.
    for _ in range(300):
        if views.item_view(ref, action="count")["rows"] == 3:
            break

        QtWidgets.QApplication.processEvents()
        native("QtTest").QTest.qWait(10)

    assert views.item_view(ref, action="count")["rows"] == 3
    # The row also holds the folder path and dates; only the name decides a match.
    assert views.item_view(ref, action="find", text="pytest")["count"] == 0
    hits = views.item_view(ref, action="find", text="two")["matches"]
    assert [h["text"] for h in hits] == ["two.txt"]
    rows = views.item_view(ref, action="read")["rows"]
    assert all(isinstance(r, dict) and isinstance(r["fileModified"], str) for r in rows)
    assert "PySide6" not in str(rows) and "QDateTime" not in str(rows)
