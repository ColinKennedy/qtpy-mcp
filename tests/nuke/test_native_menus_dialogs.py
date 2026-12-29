"""Nuke's menu bar and its dialogs (message boxes, questions, input) through the tools."""

from __future__ import annotations

import json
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


def _menu_items(app: NukeApp, path: str = "") -> dict[str, bool]:
    """Map each entry of a menu to whether it is enabled."""
    result = app.call("qt_menu", path=path, action="list")
    assert not result.is_error, text_of(result)

    return {item["text"]: item["enabled"] for item in json.loads(text_of(result))["items"]}


@pytest.fixture
def three_nodes(nuke: NukeApp) -> Iterator[None]:
    """Replace the Blur and Grade nodes with three fresh ones."""
    nuke.py_exec(
        "[nuke.delete(n) for n in nuke.allNodes() if n.Class() in ('Blur', 'Grade')]; "
        "a = nuke.nodes.Blur(); a.setName('menu_blur'); "
        "b = nuke.nodes.Grade(); b.setName('menu_grade'); "
        "[n.setSelected(False) for n in nuke.allNodes()]"
    )

    yield
    nuke.py_exec("[nuke.delete(n) for n in nuke.allNodes() if n.Class() in ('Blur', 'Grade')]")


def _selected(app: NukeApp) -> str:
    """Return the names of the selected nodes."""
    return app.py("sorted(n.name() for n in nuke.selectedNodes())")


def test_menu_bar_lists_nukes_menus(nuke: NukeApp) -> None:
    """Menu bar lists Nuke's menus."""
    root = _menu_items(nuke)

    for name in ("File", "Edit", "Render", "Help"):
        assert name in root


def test_nested_menu_lists_actions_and_state(nuke: NukeApp) -> None:
    """Nested menu lists actions and state."""
    items = _menu_items(nuke, "Edit > Node")

    assert items["Disable/Enable"] is True


def test_trigger_select_all_selects_the_nodes(nuke: NukeApp, three_nodes: None) -> None:
    """Trigger select all selects the nodes."""
    result = nuke.call("qt_menu", path="Edit > Select All", action="trigger")
    assert not result.is_error, text_of(result)

    assert eventually(lambda: "menu_blur" in _selected(nuke) and "menu_grade" in _selected(nuke))


def test_trigger_disable_toggles_the_selected_node(nuke: NukeApp, three_nodes: None) -> None:
    """Trigger disable toggles the selected node."""
    nuke.py("nuke.toNode('menu_blur').setSelected(True)")

    nuke.text("qt_menu", path="Edit > Node > Disable/Enable", action="trigger")

    assert eventually(lambda: nuke.py("nuke.toNode('menu_blur')['disable'].value()") == "True")


def test_trigger_delete_removes_the_selected_node(nuke: NukeApp, three_nodes: None) -> None:
    """Trigger delete removes the selected node."""
    nuke.py("nuke.toNode('menu_grade').setSelected(True)")

    nuke.text("qt_menu", path="Edit > Delete", action="trigger")

    assert eventually(lambda: nuke.py("nuke.toNode('menu_grade') is None") == "True")


def test_menu_actions_are_found_by_qt_trigger_action(nuke: NukeApp, three_nodes: None) -> None:
    """Menu actions are found by Qt trigger action."""
    bar = nuke.ref(class_name="QMenuBar")

    nuke.text("qt_trigger_action", ref=bar, action_text="Edit")
    nuke.text("qt_menu", path="Edit > Select All", action="trigger")

    assert eventually(lambda: "menu_blur" in _selected(nuke))


def show_later(app: NukeApp, statements: str) -> None:
    """Run ``statements`` on a Qt timer: a modal dialog then blocks the timer, not this call."""
    app.py_exec(
        "import __main__; __main__.qtpy_dialog_result = None\n"
        "def _go():\n"
        f"    __main__.qtpy_dialog_result = {statements}\n"
        "from " + _qt_module(app) + " import QtCore\n"
        "QtCore.QTimer.singleShot(0, _go)"
    )


def _qt_module(app: NukeApp) -> str:
    return (
        "PySide6"
        if app.py("__import__('importlib.util').util.find_spec('PySide6') is not None") == "True"
        else "PySide2"
    )


def _dialog_result(app: NukeApp) -> str:
    """Return the answer the Nuke dialog recorded."""
    return app.py("__import__('__main__').qtpy_dialog_result")


def test_message_box_is_detected_and_accepted(nuke: NukeApp) -> None:
    """Message box is detected and accepted."""
    show_later(nuke, "nuke.message('hello from the test')")

    assert eventually(lambda: "hello from the test" in nuke.text("qt_dialog", action="detect"))
    nuke.text("qt_dialog", action="accept")

    assert eventually(lambda: nuke.call("qt_dialog", action="detect").is_error)
    assert "None" == _dialog_result(nuke)


def test_question_answer_reaches_nuke(nuke: NukeApp) -> None:
    """Question answer reaches Nuke."""
    show_later(nuke, "nuke.ask('keep going?')")
    assert eventually(lambda: "keep going?" in nuke.text("qt_dialog", action="detect"))

    nuke.text("qt_dialog", action="accept", button="Yes")

    assert eventually(lambda: _dialog_result(nuke) == "True")


def test_question_can_be_refused(nuke: NukeApp) -> None:
    """Question can be refused."""
    show_later(nuke, "nuke.ask('really?')")
    assert eventually(lambda: "really?" in nuke.text("qt_dialog", action="detect"))

    nuke.text("qt_dialog", action="accept", button="No")

    assert eventually(lambda: _dialog_result(nuke) == "False")


def test_getinput_dialog_is_a_plain_dialog_driven_by_widget_tools(nuke: NukeApp) -> None:
    """``nuke.getInput`` is a QDialog with a QLineEdit, not Qt's QInputDialog: use the widgets."""
    show_later(nuke, "nuke.getInput('name?', 'default')")
    assert eventually(lambda: '"modal": true' in nuke.text("qt_dialog", action="detect"))
    field = nuke.ref(class_name="QLineEdit", text="default")

    nuke.text("qt_type", ref=field, text="typed through the tool", clear_first=True)
    nuke.text("qt_dialog", action="accept")

    assert eventually(lambda: _dialog_result(nuke) == "typed through the tool")
