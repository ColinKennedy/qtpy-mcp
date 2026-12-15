"""Interactive input on Maya's own UI (Script Editor, hotkeys, shelf, Outliner, viewport).

Every effect is read back through ``maya.cmds``. Each case runs with synthetic Qt events and with
``input_mode="os"`` (real OS input: it moves the real cursor, so keep the desktop untouched while
this runs and make sure no Autodesk "Welcome to your trial" window is open: it swallows real
clicks).
"""

from __future__ import annotations

import os
import re
import time
from collections.abc import Callable, Iterator

import pytest

from qtpy_mcp.server import os_input
from tests.maya.conftest import MayaApp
from tests.real.conftest import text_of

# QTPY_MCP_MAYA_NO_OS_INPUT=1 leaves out the real-OS-input runs (they move the real cursor).
MODES = ["qt"] if os.environ.get("QTPY_MCP_MAYA_NO_OS_INPUT") else ["qt", "os"]
ROW_HEIGHT = 19  # Outliner row pitch at 100 % scale; row 0 is the persp camera


@pytest.fixture(scope="module", autouse=True)
def _os_input_on() -> Iterator[None]:
    os_input.set_policy("on")
    yield
    os_input.set_policy(os_input.DEFAULT_OS_INPUT)


@pytest.fixture(scope="module")
def maya_ui(maya: MayaApp) -> MayaApp:
    maya.mel("file -f -new")
    maya.mel("ScriptEditor")  # make sure the Script Editor panel is open
    time.sleep(2)
    # a leftover always-on-top test window (test_input_widgets) would cover Maya's own widgets
    maya.py_exec(
        "from PySide6 import QtWidgets\n"
        "for w in QtWidgets.QApplication.topLevelWidgets():\n"
        "    if w.objectName() == 'qtmcpInputWin':\n"
        "        w.close()\n"
    )
    return maya


def cm(maya: MayaApp, call: str) -> str:
    """Evaluate ``maya.cmds.<call>`` in Maya and return its repr."""
    return maya.py(f"__import__('maya.cmds').cmds.{call}")


def attempt(action: Callable[[], object], done: Callable[[], bool], mode: str) -> None:
    """Repeat real OS input a few times (the desktop's one cursor is shared); qt gets one try."""
    for _ in range(6 if mode == "os" else 1):
        action()
        time.sleep(0.5)
        if done():
            return
    pytest.fail(f"no effect after the {mode} input")


def smallest(maya: MayaApp, name: str) -> str:
    """Ref of the smallest visible plain QWidget named ``name`` (the leaf Maya paints in)."""
    out = maya.text("qt_find_widget", object_name=name, visible_only=True)
    best: tuple[int, str] | None = None
    for ref, width, height in re.findall(r'QWidget "[^"]*" \[ref=(\w+)\] (\d+)x(\d+)', out):
        area = int(width) * int(height)
        if int(height) > 100 and (best is None or area < best[0]):
            best = (area, ref)
    assert best, out
    return best[1]


def outliner_ref(maya: MayaApp) -> str:
    return smallest(maya, "outlinerPanel1")


def row_y(row: int) -> int:
    return 10 + ROW_HEIGHT * row


def viewport_ref(maya: MayaApp) -> str:
    out = maya.text("qt_find_widget", object_name="modelPanel4", visible_only=True)
    stack = re.search(r'QStackedWidget "modelPanel4" \[ref=(\w+)\]', out)
    assert stack, out
    tree = maya.text("qt_object_tree", root_ref=stack.group(1), max_depth=2)
    child = re.search(r"- QWidget \[ref=(\w+)\]", tree)
    assert child, tree
    return child.group(1)


def new_scene(maya: MayaApp, *cubes: str) -> None:
    maya.mel("file -f -new")
    for name in cubes:
        maya.mel(f"polyCube -n {name}")
    maya.mel("select -cl")
    time.sleep(0.8)


# ----------------------------------------------------------------------------- Script Editor
@pytest.mark.parametrize("mode", MODES)
def test_script_editor_type_and_execute(maya_ui: MayaApp, mode: str) -> None:
    ref = maya_ui.visible_ref(object_name="cmdScrollFieldExecuter1")
    new_scene(maya_ui)
    code = f"polyCube -n seCube_{mode};"  # the visible executer tab is MEL

    def act() -> None:
        maya_ui.text("qt_keys", ref=ref, text=code, clear_first=True, input_mode=mode)
        maya_ui.text("qt_keys", ref=ref, keys="Ctrl+Return", input_mode=mode)

    attempt(act, lambda: cm(maya_ui, f"objExists('seCube_{mode}')") == "True", mode)


def test_script_editor_paste_and_ime(maya_ui: MayaApp) -> None:
    ref = maya_ui.visible_ref(object_name="cmdScrollFieldExecuter1")
    new_scene(maya_ui)
    maya_ui.text(
        "qt_keys", ref=ref, text="polyCube -n pasteCube;\nselect -cl;",
        method="paste", clear_first=True,
    )  # fmt: skip
    maya_ui.text("qt_keys", ref=ref, keys="Ctrl+Return")
    assert cm(maya_ui, "objExists('pasteCube')") == "True"
    maya_ui.text(
        "qt_keys", ref=ref, text="polyCube -n imeCube;",
        method="ime", clear_first=True,
    )  # fmt: skip
    maya_ui.text("qt_keys", ref=ref, keys="Ctrl+Return")
    assert cm(maya_ui, "objExists('imeCube')") == "True"


def test_qt_type_into_script_editor(maya_ui: MayaApp) -> None:
    ref = maya_ui.visible_ref(object_name="cmdScrollFieldExecuter1")
    new_scene(maya_ui)
    maya_ui.text("qt_type", ref=ref, text="polyCube -n typeCube;", clear_first=True)
    maya_ui.text("qt_keys", ref=ref, keys="Ctrl+Return")
    assert cm(maya_ui, "objExists('typeCube')") == "True"


@pytest.mark.parametrize("mode", MODES)
def test_script_editor_history_scroll_to_bottom(maya_ui: MayaApp, mode: str) -> None:
    reporter = maya_ui.visible_ref(object_name="cmdScrollFieldReporter1")
    maya_ui.py_exec("print('\\n'.join('history line %d' % i for i in range(400)))")
    time.sleep(0.5)
    maya_ui.text("qt_scroll", ref=reporter, to="top")
    assert _scroll_value(maya_ui) == 0
    attempt(
        lambda: maya_ui.text("qt_scroll", ref=reporter, dy=5, input_mode=mode),
        lambda: _scroll_value(maya_ui) > 0,
        mode,
    )
    maya_ui.text("qt_scroll", ref=reporter, to="bottom")
    assert _scroll_value(maya_ui) == _scroll_max(maya_ui) > 0


def _scroll_value(maya: MayaApp) -> int:
    return int(maya.py(_REPORTER + ".verticalScrollBar().value()"))


def _scroll_max(maya: MayaApp) -> int:
    return int(maya.py(_REPORTER + ".verticalScrollBar().maximum()"))


_REPORTER = (
    "[w for w in __import__('PySide6.QtWidgets').QtWidgets.QApplication.allWidgets()"
    " if w.objectName() == 'cmdScrollFieldReporter1' and w.isVisible()][0]"
)


# ------------------------------------------------------------------------------ Maya hotkeys
@pytest.mark.parametrize("mode", MODES)
def test_manipulator_hotkeys(maya_ui: MayaApp, mode: str) -> None:
    viewport = viewport_ref(maya_ui)
    expected = {"w": "moveSuperContext", "e": "RotateSuperContext", "r": "scaleSuperContext"}
    for key, context in expected.items():
        maya_ui.mel("setToolTo selectSuperContext")

        def act(key: str = key) -> None:
            if mode == "os":  # real keys go to the focused widget: click the viewport first
                maya_ui.text(
                    "qt_mouse", ref=viewport, action="click", button="left", input_mode="os"
                )
            maya_ui.text("qt_keys", ref=viewport, keys=key, input_mode=mode)

        attempt(act, lambda context=context: cm(maya_ui, "currentCtx()") == context, mode)


# ------------------------------------------------------------------------------- shelf button
@pytest.mark.parametrize("mode", MODES)
def test_shelf_button_creates_object(maya_ui: MayaApp, mode: str) -> None:
    new_scene(maya_ui)
    name = f"qtmcpShelfBtn_{mode}"
    maya_ui.py_exec(
        f"import maya.cmds as c\nif c.shelfButton({name!r}, exists=True):\n    c.deleteUI({name!r})"
    )
    maya_ui.py_exec(
        "import maya.cmds as c, maya.mel as m\n"
        "shelf = m.eval('$g = $gShelfTopLevel')\n"
        "tab = c.tabLayout(shelf, q=True, selectTab=True)\n"
        f"c.shelfButton({name!r}, parent=tab, label='mk', annotation='make cube',\n"
        f"    command=\"import maya.cmds as c; c.polyCube(name='shelfCube_{mode}')\",\n"
        "    sourceType='python')\n"
    )
    time.sleep(1)
    ref = maya_ui.visible_ref(object_name=name)
    attempt(
        lambda: maya_ui.text("qt_mouse", ref=ref, action="click", input_mode=mode),
        lambda: cm(maya_ui, f"objExists('shelfCube_{mode}')") == "True",
        mode,
    )
    # Maya draws shelf annotations itself: the widget's Qt tooltip is empty, so the hint tool
    # answers with an empty text instead of failing.
    assert cm(maya_ui, f"shelfButton({name!r}, q=True, annotation=True)") == "make cube"
    assert '"tooltip": ""' in maya_ui.text("qt_read_hint", kind="tooltip", ref=ref)
    maya_ui.py_exec(f"import maya.cmds as c; c.deleteUI({name!r})")


# ----------------------------------------------------------------------------------- Outliner
@pytest.mark.parametrize("mode", MODES)
def test_outliner_click_selects_node(maya_ui: MayaApp, mode: str) -> None:
    new_scene(maya_ui, "olA", "olB")
    ref = outliner_ref(maya_ui)
    # rows: persp, top, front, side, olA, olB
    attempt(
        lambda: maya_ui.text(
            "qt_mouse", ref=ref, action="click", position=[60, row_y(5)], input_mode=mode
        ),
        lambda: cm(maya_ui, "ls(sl=True)") == "['olB']",
        mode,
    )
    attempt(
        lambda: maya_ui.text(
            "qt_mouse", ref=ref, action="click", position=[60, row_y(4)],
            modifiers=["ctrl"], input_mode=mode,
        ),
        lambda: sorted(eval(cm(maya_ui, "ls(sl=True)"))) == ["olA", "olB"],
        mode,
    )  # fmt: skip


@pytest.mark.parametrize("mode", MODES)
def test_outliner_double_click_renames(maya_ui: MayaApp, mode: str) -> None:
    new_scene(maya_ui, f"renameMe_{mode}")
    ref = outliner_ref(maya_ui)
    new = f"renamed_{mode}"

    def act() -> None:
        maya_ui.text(
            "qt_mouse", ref=ref, action="double_click", position=[60, row_y(4)], input_mode=mode
        )
        time.sleep(0.4)
        maya_ui.text("qt_keys", keys="Ctrl+A", input_mode=mode)
        maya_ui.text("qt_keys", text=new, input_mode=mode)
        maya_ui.text("qt_keys", keys="Return", input_mode=mode)

    attempt(act, lambda: cm(maya_ui, f"objExists('{new}')") == "True", mode)


@pytest.mark.parametrize("mode", MODES)
def test_outliner_drag_parents_node(maya_ui: MayaApp, mode: str) -> None:
    """Drag one Outliner row onto another to parent it (checked with ``listRelatives``).

    Maya's Outliner reparents with a *middle*-button drag. In ``qt`` mode ``qt_drag`` only
    synthesises a MIME drop (never a real gesture, see ``dragdrop.py``): the reply says
    ``accepted=True`` but Maya's custom view does nothing with it. ``mode="mouse"`` with the
    middle button wedges Maya's GUI thread (a synthetic release cannot end its native drag).
    Real OS input is the only way, and it needs a quiet desktop.
    """
    ref = outliner_ref(maya_ui)
    # rows: persp, top, front, side, dragChild, dragParent
    source = {"ref": ref, "position": [60, row_y(4)]}
    target = {"ref": ref, "position": [60, row_y(5)]}
    new_scene(maya_ui, "dragChild", "dragParent")
    if mode == "qt":
        reply = maya_ui.text("qt_drag", source=source, target=target, button="middle")
        time.sleep(0.5)
        assert "synthetic-drop" in reply
        assert cm(maya_ui, "listRelatives('dragChild', p=True)") == "None"
        return
    for _ in range(4):
        new_scene(maya_ui, "dragChild", "dragParent")
        maya_ui.text(
            "qt_drag", source=source, target=target, button="middle", input_mode="os",
            steps=30, hold_ms=400,
        )  # fmt: skip
        time.sleep(0.6)
        if cm(maya_ui, "listRelatives('dragChild', p=True)") == "['dragParent']":
            return
    pytest.xfail(
        "NOT VERIFIED: the real middle-button drag never reparented in this run. It did once "
        "from an external script, but not again, and not when driven from inside Maya"
    )


@pytest.mark.parametrize("mode", MODES)
def test_outliner_scroll(maya_ui: MayaApp, mode: str) -> None:
    """The Outliner is a custom-painted widget, not a ``QAbstractScrollArea``.

    ``qt_scroll`` with ``to=`` refuses it clearly. A wheel notch is delivered (the reply says so)
    but nothing readable changes in Maya (its scroll bar value stays 0, even for a real wheel
    from an external script), so the effect of the wheel is not verified here.
    """
    new_scene(maya_ui)
    maya_ui.py_exec(
        "import maya.cmds as c\n"
        "for i in range(80):\n"
        "    c.group(empty=True, name='scrollGrp%03d' % i)"
    )
    time.sleep(1)
    ref = outliner_ref(maya_ui)
    refused = maya_ui.call("qt_scroll", ref=ref, to="bottom")
    assert refused.is_error
    assert "not inside a scroll area" in text_of(refused)
    assert "scrolled" in maya_ui.text("qt_scroll", ref=ref, dy=3, input_mode=mode)


# ----------------------------------------------------------------------------------- viewport
@pytest.mark.parametrize("mode", MODES)
def test_viewport_click_picks_object(maya_ui: MayaApp, mode: str) -> None:
    """A click on the 3D viewport (a GL child of ``modelPanel4``) picks the cube under it."""
    new_scene(maya_ui)
    maya_ui.mel("polyCube -n vpCube -w 8 -h 8 -d 8; select -cl; setToolTo selectSuperContext")
    maya_ui.mel("select vpCube; viewFit; select -cl")  # the cube then fills the view centre
    time.sleep(1)
    viewport = viewport_ref(maya_ui)
    attempt(
        lambda: maya_ui.text("qt_mouse", ref=viewport, action="click", input_mode=mode),
        lambda: cm(maya_ui, "ls(sl=True)") == "['vpCube']",
        mode,
    )
    # click-drag in an empty corner is a marquee: it must not select the cube
    maya_ui.mel("select -cl")
    maya_ui.text(
        "qt_drag", source={"ref": viewport, "position": [20, 20]}, delta=[40, 40],
        mode="mouse" if mode == "qt" else "auto", input_mode=mode,
    )  # fmt: skip
    assert cm(maya_ui, "ls(sl=True)") in ("[]", "None")
