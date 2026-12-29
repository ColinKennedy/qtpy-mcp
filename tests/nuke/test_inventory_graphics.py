"""``qt_scene_snapshot`` and ``qt_graphics`` on a ``QGraphicsView`` built inside Nuke.

Nuke's own node graph is OpenGL, not a QGraphicsView, so a small view is made through
Nuke's Python to prove the tools run on Nuke's Qt.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterator

import pytest

from tests.nuke.conftest import NukeApp
from tests.real.conftest import text_of


def eventually(check: Callable[[], bool], seconds: float = 8.0) -> bool:
    """Poll ``check`` until it is true or the time runs out."""
    deadline = time.monotonic() + seconds

    while time.monotonic() < deadline:
        if check():
            return True

        time.sleep(0.2)

    return False


def _qt(app: NukeApp) -> str:
    has_6 = app.py("__import__('importlib.util').util.find_spec('PySide6') is not None")

    return "PySide6" if has_6 == "True" else "PySide2"


@pytest.fixture
def scene_view(nuke: NukeApp) -> Iterator[str]:
    """A visible QGraphicsView with two rectangles that count the clicks they get."""
    module = _qt(nuke)
    nuke.py_exec(
        f"from {module} import QtWidgets, QtCore, QtGui\n"
        "import __main__\n"
        "class Box(QtWidgets.QGraphicsRectItem):\n"
        "    def mousePressEvent(self, event):\n"
        "        __main__.qtpy_graphics_clicks.append(self.data(0))\n"
        "        event.accept()\n"
        "__main__.qtpy_graphics_clicks = []\n"
        "scene = QtWidgets.QGraphicsScene(0, 0, 300, 200)\n"
        "for index, x in enumerate((20, 160)):\n"
        "    box = Box(x, 60, 100, 60); box.setData(0, 'box%d' % index)\n"
        "    box.setBrush(QtGui.QBrush(QtGui.QColor(60 + index * 100, 120, 200)))\n"
        "    scene.addItem(box)\n"
        "view = QtWidgets.QGraphicsView(scene)\n"
        "view.setObjectName('inventory_graphics')\n"
        "view.setWindowTitle('inventory-graphics'); view.resize(340, 240); view.show()\n"
        "__main__.qtpy_graphics_view = (view, scene)"
    )
    assert eventually(
        lambda: "Found" in nuke.text("qt_find_widget", object_name="inventory_graphics")
    )
    found = nuke.text("qt_find_widget", object_name="inventory_graphics", visible_only=True)
    match = re.search(r"\[ref=(w\d+)\]", found)
    assert match, found
    time.sleep(1)  # let the window finish showing before input is sent

    yield match.group(1)
    nuke.py_exec("import __main__; v = __main__.qtpy_graphics_view[0]; v.close(); v.deleteLater()")


def _clicks(app: NukeApp) -> str:
    """Return how many clicks the target has received."""
    return app.py("__import__('__main__').qtpy_graphics_clicks")


def test_scene_snapshot_lists_the_items(nuke: NukeApp, scene_view: str) -> None:
    """Scene snapshot lists the items."""
    out = nuke.text("qt_scene_snapshot", ref=scene_view)

    assert "Scene items (2)" in out


def test_graphics_click_reaches_an_item(nuke: NukeApp, scene_view: str) -> None:
    """Graphics click reaches an item."""
    nuke.text("qt_graphics", ref=scene_view, action="click", item=1)

    assert eventually(lambda: "box" in _clicks(nuke))


def test_graphics_drag_moves_between_items(nuke: NukeApp, scene_view: str) -> None:
    """Graphics drag moves between items."""
    result = nuke.call("qt_graphics", ref=scene_view, action="drag", item=0, to_item=1)

    assert not result.is_error, text_of(result)


def test_screenshot_of_the_scene_view(nuke: NukeApp, scene_view: str) -> None:
    """Screenshot of the scene view."""
    result = nuke.call("qt_screenshot", ref=scene_view)

    assert not result.is_error, text_of(result)
    assert re.search(r"\d", text_of(result)) or result.content
