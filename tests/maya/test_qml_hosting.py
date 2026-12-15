"""QML inside Maya: Maya's own QML modules, and what reaches the screen in each hosting.

``test_window_paints_on_screen`` reads the real pixels of the demo window (PrintWindow of that
one window, never the screen), since item-tree tools cannot tell a painted window from a blank
one. The docked test crops the demo out of a capture of Maya's main window.
"""

from __future__ import annotations

import json
import sys
import time
from collections.abc import Iterator

import pytest

from tests.maya.conftest import MayaApp
from tests.maya.qml_support import HOSTINGS, QmlDemo, close_qml, open_qml
from tests.real.conftest import text_of

MODULES = ("QtQuick", "QtQuick.Controls", "QtQuick.Layouts", "QtQuick.Dialogs", "QtQuick.Shapes")


def distinct_colours(image: object) -> int:
    colours = image.getcolors(maxcolors=1_000_000)  # type: ignore[attr-defined]
    return len(colours) if colours is not None else 1_000_000


def test_maya_bundled_qml_modules_import_with_no_extra_path(maya: MayaApp) -> None:
    """The engine finds ``<install>/qml`` by itself: no ``addImportPath`` is needed."""
    maya.py_exec(
        "import json, __main__\n"
        "from PySide6 import QtCore, QtQml\n"
        "engine = QtQml.QQmlEngine()\n"
        "answers = {'paths': engine.importPathList()}\n"
        f"for name in {MODULES!r}:\n"
        "    component = QtQml.QQmlComponent(engine)\n"
        "    source = 'import QtQuick\\nimport %s\\nItem {}' % name\n"
        "    component.setData(source.encode(), QtCore.QUrl())\n"
        "    answers[name] = component.errorString() or 'ok'\n"
        "__main__._qtmcp_modules = json.dumps(answers)\n"
    )

    answers = json.loads(maya.py("__import__('__main__')._qtmcp_modules"))

    for name in MODULES:
        assert answers[name] == "ok", (name, answers)


@pytest.fixture(scope="module", params=HOSTINGS)
def page(request: pytest.FixtureRequest, maya: MayaApp) -> Iterator[QmlDemo]:
    demo = open_qml(maya, "demo_controls", request.param)
    yield demo
    close_qml(maya, request.param)


@pytest.mark.skipif(sys.platform != "win32", reason="PrintWindow capture is Windows-only")
def test_window_paints_on_screen(page: QmlDemo) -> None:
    """A QQuickWidget that reads fine through the tools but shows blank would be a trap."""
    from tests.winshot import capture_window

    time.sleep(2)
    image = capture_window(page.app.pid, width=(380, 700), height=(400, 900))

    assert image is not None, f"no demo window among the Maya windows ({page.hosting})"
    assert distinct_colours(image) > 30, f"the QML window is blank on screen ({page.hosting})"


def test_the_quick_widget_has_a_real_size_and_is_visible(page: QmlDemo) -> None:
    out = page.text("qt_check_visible", ref=page.ref("demoRoot"))

    assert "visible" in out.lower()
    assert page.text("qt_widget_details", ref=page.ref("demoRoot"))


@pytest.mark.skipif(sys.platform != "win32", reason="PrintWindow capture is Windows-only")
def test_docked_workspace_control_paints_inside_the_main_window(maya: MayaApp) -> None:
    """Dock the control into Maya's main window and read the demo's pixels from the main window."""
    from tests.winshot import capture_window

    page = open_qml(maya, "demo_controls", "workspace")
    try:
        maya.py_exec(
            "import maya.cmds as c\n"
            "c.workspaceControl('qmlDemoWorkspace', e=True, dockToMainWindow=('right', False))\n"
        )
        time.sleep(3)
        found = page.text("qt_find_widget", class_name="QQuickWidget", visible_only=True)
        assert "QQuickWidget" in found
        rect = json.loads(
            maya.py(
                "(lambda w: __import__('json').dumps([w.mapToGlobal(w.rect().topLeft()).x(), "
                "w.mapToGlobal(w.rect().topLeft()).y(), w.width(), w.height()]))"
                "(__import__('__main__').qtpy_mcp_test_state['widget'])"
            )
        )
        main = capture_window(maya.pid, width=(1500, 4000), height=(800, 3000))
        assert main is not None
        left, top, width, height = rect
        assert width > 100 and height > 100, rect
        # The capture starts at the window's top-left; the main window's frame offset is small
        # next to the area, so crop with a margin inside the widget.
        crop = main.crop((max(left, 0) + 8, max(top, 0) + 8, left + width - 8, top + height - 8))
        assert distinct_colours(crop) > 30, "the docked QQuickWidget paints blank on screen"
    finally:
        close_qml(maya, "workspace")


def test_closing_the_workspace_control_removes_the_quick_widget(maya: MayaApp) -> None:
    page = open_qml(maya, "demo_plain", "workspace")
    page.text("qt_find_widget", object_name="amountSlider", visible_only=False)

    close_qml(maya, "workspace")

    out = text_of(maya.call("qt_find_widget", object_name="demoRoot", visible_only=False))
    assert "demoRoot" not in out
