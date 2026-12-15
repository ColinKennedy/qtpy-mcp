"""Interactive input on Maya's Qt: plain widgets in both input modes, effects read back by value."""

from __future__ import annotations

import ast
import os
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from qtpy_mcp.server import os_input
from tests.maya.conftest import MayaApp

SCRIPT = Path(__file__).resolve().parents[1] / "fixtures" / "maya" / "scripts" / "input_window.py"
# QTPY_MCP_MAYA_NO_OS_INPUT=1 leaves out the real-OS-input runs (they move the real cursor).
MODES = ["qt"] if os.environ.get("QTPY_MCP_MAYA_NO_OS_INPUT") else ["qt", "os"]
STATE = "__import__('__main__').qtmcp_in"


@pytest.fixture(scope="module", autouse=True)
def _os_input_on() -> Iterator[None]:
    os_input.set_policy("on")
    yield
    os_input.set_policy(os_input.DEFAULT_OS_INPUT)


@pytest.fixture(scope="module")
def win(maya: MayaApp) -> MayaApp:
    maya.run_script(SCRIPT)
    time.sleep(1)
    return maya


def events(maya: MayaApp) -> list[tuple[object, ...]]:
    return list(ast.literal_eval(maya.py(f"{STATE}['events']")))


def clear_events(maya: MayaApp) -> None:
    maya.py_exec(f"{STATE}['events'].clear()")


def kinds(maya: MayaApp) -> list[str]:
    return [str(e[0]) for e in events(maya)]


def read(maya: MayaApp, name: str) -> str:
    """A value (or the result of a callable) kept in the window script's state dict."""
    return maya.py(f"(lambda v: v() if callable(v) else v)({STATE}[{name!r}])")


def attempt(
    maya: MayaApp, mode: str, action: Callable[[], object], done: Callable[[], bool]
) -> None:
    """Run ``action()`` until ``done()`` holds.

    Real OS input shares the desktop's single cursor. Another program (or another test run) can
    move it between the tool's move and its press, so an OS attempt is repeated up to six times.
    The synthetic mode gets exactly one attempt.
    """
    for _ in range(6 if mode == "os" else 1):
        action()
        time.sleep(0.4)
        if done():
            return
    pytest.fail(f"no effect after the {mode} input; the observed state was not the expected one")


@pytest.mark.parametrize("mode", MODES)
def test_click_buttons(win: MayaApp, mode: str) -> None:
    ref = win.visible_ref(object_name="qtmcpRecorder")
    for button in ("left", "right", "middle"):

        def act(button: str = button) -> None:
            clear_events(win)
            win.text("qt_mouse", ref=ref, action="click", button=button, input_mode=mode)

        def done(button: str = button) -> bool:
            got = [e for e in events(win) if e[0] in ("press", "release")]
            return [e[0] for e in got] == ["press", "release"] and str(
                got[0][1]
            ).lower().startswith(button)

        attempt(win, mode, act, done)


@pytest.mark.parametrize("mode", MODES)
def test_context_menu(win: MayaApp, mode: str) -> None:
    ref = win.visible_ref(object_name="qtmcpRecorder")

    def act() -> None:
        clear_events(win)
        win.text("qt_mouse", ref=ref, action="context_menu", input_mode=mode)

    attempt(win, mode, act, lambda: ("context",) in events(win))
    assert "Alpha action" in win.text("qt_menu_items", ref=win.ref(object_name="qtmcpRecorderMenu"))
    assert "QMenu" in win.text("qt_active_popup")
    win.text("qt_keys", keys="Escape")


def test_qt_click_tool(win: MayaApp) -> None:
    ref = win.visible_ref(object_name="qtmcpRecorder")
    clear_events(win)
    win.text("qt_click", ref=ref, button="left", modifiers=["ctrl"])
    press = next(e for e in events(win) if e[0] == "press")
    assert int(press[2]) & 0x04000000, press


@pytest.mark.parametrize("mode", MODES)
def test_double_click_and_modifiers(win: MayaApp, mode: str) -> None:
    ref = win.visible_ref(object_name="qtmcpRecorder")

    def dbl() -> None:
        clear_events(win)
        win.text("qt_mouse", ref=ref, action="double_click", input_mode=mode)

    attempt(win, mode, dbl, lambda: "double" in kinds(win))

    def mod() -> None:
        clear_events(win)
        win.text("qt_mouse", ref=ref, action="click", modifiers=["ctrl", "shift"], input_mode=mode)

    attempt(win, mode, mod, lambda: any(e[0] == "press" for e in events(win)))
    press = next(e for e in events(win) if e[0] == "press")
    assert int(press[2]) & 0x04000000 and int(press[2]) & 0x02000000, press  # ctrl and shift


@pytest.mark.parametrize("mode", MODES)
def test_press_move_release_and_hover_tooltip(win: MayaApp, mode: str) -> None:
    ref = win.visible_ref(object_name="qtmcpRecorder")

    def seq() -> None:
        clear_events(win)
        win.text("qt_mouse", ref=ref, action="press", position=[20, 20], input_mode=mode)
        win.text("qt_mouse", ref=ref, action="move", position=[60, 30], input_mode=mode)
        win.text("qt_mouse", ref=ref, action="release", position=[60, 30], input_mode=mode)

    def done() -> bool:
        k = kinds(win)
        return "press" in k and "release" in k and k.index("press") < k.index("release")

    attempt(win, mode, seq, done)
    ev = events(win)
    press = next(e for e in ev if e[0] == "press")
    release = next(e for e in ev if e[0] == "release")
    assert (press[3], press[4]) == (20, 20) and (release[3], release[4]) == (60, 30), ev
    assert any(e[0] == "move" for e in ev), ev
    win.text("qt_mouse", ref=ref, action="hover", input_mode=mode)
    assert "recorder tooltip" in win.text("qt_read_hint", kind="tooltip", ref=ref)


@pytest.mark.parametrize("mode", MODES)
def test_drag_slider_handle(win: MayaApp, mode: str) -> None:
    ref = win.visible_ref(object_name="qtmcpHSlider")
    win.py_exec(f"{STATE}['slider_reset']()")
    assert read(win, "slider_value") == "0"

    def drag() -> None:
        handle_x = int(read(win, "handle_x"))
        # kind=drag with mode=auto never runs a real gesture in qt mode (by design, see
        # dragdrop.py), so a slider needs mode="mouse".
        win.text(
            "qt_drag", source={"ref": ref, "position": [handle_x, 7]}, delta=[150, 0],
            input_mode=mode, mode="mouse" if mode == "qt" else "auto",
        )  # fmt: skip

    attempt(win, mode, drag, lambda: int(read(win, "slider_value")) > 20)


@pytest.mark.parametrize("mode", MODES)
def test_drag_reorders_list_widget(win: MayaApp, mode: str) -> None:
    ref = win.visible_ref(object_name="qtmcpReorder")
    win.py_exec(f"{STATE}['list_reset']()")

    def drag() -> None:
        win.text(
            "qt_drag", source={"ref": ref, "row": 0}, target={"ref": ref, "row": 3},
            drop_position="after", input_mode=mode,
        )  # fmt: skip

    attempt(win, mode, drag, lambda: read(win, "list_items") == "['two', 'three', 'four', 'one']")


def test_drop_files_and_text(win: MayaApp, tmp_path: Path) -> None:
    """``qt_drop`` has no ``input_mode``: an external drop is always delivered as Qt events."""
    ref = win.visible_ref(object_name="qtmcpDrop")
    target = tmp_path / "dropped.txt"
    target.write_text("x", encoding="utf-8")
    win.py_exec(f"{STATE}['drops'].clear()")
    assert "accepted" in win.text("qt_drop", target=ref, files=[str(target)])
    assert "accepted" in win.text("qt_drop", target=ref, text="hello from drop")
    drops = ast.literal_eval(read(win, "drops"))
    assert drops[0]["urls"][0].replace("\\", "/").endswith("dropped.txt"), drops
    assert drops[1]["text"] == "hello from drop", drops


@pytest.mark.parametrize("mode", MODES)
def test_scroll_area_wheel_and_bottom(win: MayaApp, mode: str) -> None:
    ref = win.visible_ref(object_name="qtmcpScroll")
    win.text("qt_scroll", ref=ref, to="top")
    assert read(win, "scroll") == "0"

    attempt(
        win, mode, lambda: win.text("qt_scroll", ref=ref, dy=3, input_mode=mode),
        lambda: int(read(win, "scroll")) > 0,
    )  # fmt: skip
    win.text("qt_scroll", ref=ref, to="bottom")
    assert read(win, "scroll") == read(win, "scroll_max") != "0"


@pytest.mark.parametrize("mode", MODES)
def test_keys_type_return_shortcut_ime(win: MayaApp, mode: str) -> None:
    ref = win.visible_ref(object_name="qtmcpLine")
    win.text("qt_focus", action="set", ref=ref)

    attempt(
        win, mode,
        lambda: win.text("qt_keys", ref=ref, text="abc", clear_first=True, input_mode=mode),
        lambda: read(win, "line") == "abc",
    )  # fmt: skip

    before = int(read(win, "enter"))
    attempt(
        win, mode, lambda: win.text("qt_keys", ref=ref, keys="Return", input_mode=mode),
        lambda: int(read(win, "enter")) > before,
    )  # fmt: skip
    before = int(read(win, "shortcut"))
    attempt(
        win, mode, lambda: win.text("qt_keys", ref=ref, keys="Ctrl+Shift+K", input_mode=mode),
        lambda: int(read(win, "shortcut")) > before,
    )  # fmt: skip
    if mode == "qt":
        word = "h\u00e9llo \u65e5\u672c"
        win.text("qt_keys", ref=ref, text=word, method="ime", clear_first=True)
        # MEL output is not Unicode-safe, so compare code points.
        assert read(win, "line_codes") == str([ord(c) for c in word])
        win.text("qt_type", ref=ref, text="plain", clear_first=True)
        assert read(win, "line") == "plain"
