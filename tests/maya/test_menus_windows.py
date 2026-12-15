"""``qt_window``, ``qt_resize_sweep``, ``qt_find_min_size`` and ``qt_dock`` on Maya."""

from __future__ import annotations

import json
import re

import pytest

from tests.maya.conftest import FIXTURES, MayaApp
from tests.real.conftest import text_of

UI_WINDOW = FIXTURES / "scripts" / "ui_window.py"
CLOSE_WINDOW = FIXTURES / "scripts" / "close_ui_window.py"


def _eval(maya: MayaApp, expression: str) -> object:
    return json.loads(maya.py(f"__import__('json').dumps({expression})"))


def _pair(maya: MayaApp, flag: str) -> list[int]:
    value = _eval(maya, f"__import__('maya.cmds').cmds.window('qtmcpPanel', q=True, {flag}=True)")
    assert isinstance(value, list)
    return [int(v) for v in value]


def _size(maya: MayaApp) -> list[int]:
    return _pair(maya, "widthHeight")


def _position(maya: MayaApp) -> list[int]:
    return _pair(maya, "topLeftCorner")


@pytest.fixture
def panel(maya: MayaApp) -> str:
    maya.run_script(UI_WINDOW)
    return maya.ref(object_name="qtmcpPanel")


def test_window_get_reports_title_and_size(maya: MayaApp, panel: str) -> None:
    out = maya.text("qt_window", action="get", ref=panel)

    assert "qtmcp panel" in out


def test_window_resize_changes_the_cmds_window_size(maya: MayaApp, panel: str) -> None:
    maya.text("qt_window", action="resize", ref=panel, width=620, height=640)

    assert _size(maya) == [620, 640]


def test_window_move_changes_the_cmds_window_position(maya: MayaApp, panel: str) -> None:
    maya.text("qt_window", action="move", ref=panel, x=150, y=170)

    top, left = _position(maya)
    assert (left, top) == (150, 170) or (top, left) == (150, 170)


def test_window_maximize_and_restore(maya: MayaApp, panel: str) -> None:
    def maximized() -> object:
        return _eval(
            maya,
            "[w.isMaximized() for w in __import__('PySide6.QtWidgets', fromlist=['x'])"
            ".QApplication.topLevelWidgets() if w.windowTitle() == 'qtmcp panel'][0]",
        )

    maya.text("qt_window", action="maximize", ref=panel)
    assert maximized() is True
    maya.text("qt_window", action="restore", ref=panel)
    assert maximized() is False


def test_resize_sweep_reports_each_size_and_restores(maya: MayaApp, panel: str) -> None:
    maya.text("qt_window", action="resize", ref=panel, width=500, height=560)

    result = maya.call(
        "qt_resize_sweep", sizes=[[700, 700], [420, 480], [360, 400]], ref=panel, screenshots=False
    )

    assert not result.is_error, text_of(result)
    out = text_of(result)
    assert "700x700" in out and "420x480" in out
    assert _size(maya) == [500, 560]


def test_find_min_size_returns_a_size_and_restores(maya: MayaApp, panel: str) -> None:
    maya.text("qt_window", action="resize", ref=panel, width=600, height=620)

    out = maya.text("qt_find_min_size", ref=panel)

    assert re.search(r"\d+\s*x\s*\d+", out), out
    assert _size(maya) == [600, 620]


def test_window_close_removes_the_cmds_window(maya: MayaApp, panel: str) -> None:
    out = maya.text("qt_window", action="close", ref=panel)

    assert "closed" in out
    assert _eval(maya, "__import__('maya.cmds').cmds.window('qtmcpPanel', exists=True)") is False
    maya.run_script(CLOSE_WINDOW)


def test_window_get_on_a_closed_window_ref_is_a_clear_error(maya: MayaApp) -> None:
    maya.run_script(UI_WINDOW)
    ref = maya.ref(object_name="qtmcpPanel")
    maya.run_script(CLOSE_WINDOW)

    result = maya.call("qt_window", action="get", ref=ref)

    assert result.is_error
    assert text_of(result)


def test_dock_list_on_a_maya_workspace_control_says_why_not(maya: MayaApp) -> None:
    window = maya.ref(object_name="MayaWindow")

    result = maya.call("qt_dock", action="list", ref=window)

    assert result.is_error
    assert "plain QWidget" in text_of(result)


def test_workspace_control_float_and_dock_through_the_host(maya: MayaApp) -> None:
    """Maya's docking is its own (workspaceControl), driven through ``qt_host`` / MEL."""
    query = "__import__('maya.cmds').cmds.workspaceControl('Outliner', q=True, floating=True)"
    maya.mel('workspaceControl -e -floating true "Outliner"')
    assert _eval(maya, query) is True

    maya.mel('workspaceControl -e -dockToMainWindow right 0 "Outliner"')

    assert _eval(maya, query) is False
