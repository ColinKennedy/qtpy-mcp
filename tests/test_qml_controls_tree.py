"""``qt_item_view`` on a Qt Quick ``TreeView`` and on a ``ListView`` with an integer model.

(``tests/fixtures/qml/controls_tree.qml``, ``controls_views.qml``; Qt 6 only).
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._qt import QT_BINDING, QtCore, QtWidgets, native
from qtpy_mcp.probe.itemviews import ItemViewActions
from qtpy_mcp.probe.ref_registry import RefRegistry
from tests.test_qml_input import FIXTURES, QtQml, QtQuick, Scene, _destroy  # noqa: F401

pytestmark = pytest.mark.skipif(
    QT_BINDING in ("PySide2", "PyQt5"), reason="TreeView and the fixtures need Qt 6"
)


class TreeScene:
    """A QML ``TreeView`` over a two-level model."""

    def __init__(self) -> None:
        """Build the model and load the scene."""
        self._fill_model()

        self.engine = QtQml.QQmlApplicationEngine()
        self.engine.rootContext().setContextProperty("treeModel", self.model)
        self.engine.load(str(FIXTURES / "controls_tree.qml"))
        assert self.engine.rootObjects()
        self.window = self.engine.rootObjects()[0]
        native("QtTest").QTest.qWaitForWindowExposed(self.window)
        self.reg = RefRegistry()
        self.views = ItemViewActions(self.reg)
        self.tree = self.window.findChild(QtCore.QObject, "tree")
        self.ref = self.reg.register(self.tree)

    def _fill_model(self) -> None:
        """Fill model."""
        gui = native("QtGui")
        self._owner = QtCore.QObject()
        self.model = gui.QStandardItemModel(self._owner)

        for name in ("a", "b"):
            parent = gui.QStandardItem(name)
            self.model.appendRow(parent)

            for child in ("c1", "c2"):
                parent.appendRow(gui.QStandardItem(name + child))

    def expand(self, row: int) -> None:
        """Expand ``row`` and wait for the view to relayout."""
        before = self.tree.property("rows")
        _quick.qml_eval(self.tree, f"expand({row})")

        # The view relayouts asynchronously: wait for its row count to change.
        for _ in range(200):
            QtWidgets.QApplication.processEvents()

            if self.tree.property("rows") != before:
                break

            native("QtTest").QTest.qWait(10)

        native("QtTest").QTest.qWait(50)
        QtWidgets.QApplication.processEvents()


@pytest.fixture
def tree(qapp: QtWidgets.QApplication) -> Iterator[TreeScene]:
    """A tree widget with nested items."""
    scene = TreeScene()

    yield scene
    _destroy(qapp, scene.window, scene.engine)


@pytest.fixture
def scene(qapp: QtWidgets.QApplication) -> Iterator[Scene]:
    """A loaded QML scene, destroyed after the test."""
    s = Scene(qapp, "controls_views.qml")

    yield s
    _destroy(qapp, s.window, s.engine)


def test_tree_read_lists_the_rows_the_view_shows(tree: TreeScene) -> None:
    """Tree read lists the rows the view shows."""
    assert ["a", "b"] == tree.views.item_view(tree.ref, action="read")["rows"]
    tree.expand(0)
    reply = tree.views.item_view(tree.ref, action="read")
    assert ["a", "ac1", "ac2", "b"] == reply["rows"]
    assert 4 == reply["total"]


def test_tree_select_uses_flattened_rows_and_reports_the_selection(tree: TreeScene) -> None:
    """Tree select uses flattened rows and reports the selection."""
    tree.expand(0)
    picked = tree.views.item_view(tree.ref, action="select", text="ac2")
    assert picked["selected"] is True
    assert ([{"row": 2, "column": 0}]) == tree.views.item_view(tree.ref, action="selected")[
        "selected"
    ]
    tree.views.item_view(tree.ref, action="select", row=3)
    assert ([{"row": 3, "column": 0}]) == tree.views.item_view(tree.ref, action="selected")[
        "selected"
    ]


def test_tree_find_says_collapsed_rows_are_not_searched(tree: TreeScene) -> None:
    """Tree find says collapsed rows are not searched."""
    miss = tree.views.item_view(tree.ref, action="find", text="bc2")
    assert 0 == miss["count"]
    assert "expanded" in miss["note"]


@pytest.mark.slow
def test_integer_model_find_and_read_explain_where_the_text_came_from(scene: Scene) -> None:
    """Integer model find and read explain where the text came from."""
    ref = scene.ref("big")
    read = scene.views.item_view(ref, action="read", limit=3)
    assert ["0", "1", "2"] == read["rows"]
    assert "number" in read["note"]
    by_delegate = scene.views.item_view(ref, action="find", text="Row 150", exact=True)
    assert "delegate" == by_delegate["source"]
    assert "number" in by_delegate["note"]
    by_index = scene.views.item_view(ref, action="find", text="150", exact=True)
    assert "model" == by_index["source"]
    assert [{"row": 150, "text": "150"}] == by_index["matches"]
