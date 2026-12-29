"""A modal Qt dialog opened inside Houdini is found and answered with the Qt tools.

Houdini's own message boxes (``hou.ui.displayMessage``) are drawn by Houdini and are not Qt
widgets: their buttons cannot be clicked, but the window takes key events (Return picks the
default button, Escape the close choice) and the probe stays responsive while one is open.
"""

from __future__ import annotations

import re
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from tests.houdini.conftest import FIXTURES, HoudiniApp
from tests.real.conftest import text_of

YES_BUTTON_RESULT = 16384  # QMessageBox.Yes


def wait_for(check: Callable[[], bool], seconds: float = 10.0) -> bool:
    """Poll ``check`` until it is true or the time runs out."""
    deadline = time.monotonic() + seconds

    while time.monotonic() < deadline:
        if check():
            return True

        time.sleep(0.2)

    return False


def _dialog_is_open(houdini: HoudiniApp) -> bool:
    """Return whether the Qt test dialog is visible."""
    result = houdini.call("qt_find_widget", object_name="houdiniQtDialog", visible_only=True)

    return not result.is_error and "Found" in text_of(result)


def test_modal_qt_dialog_is_answered_with_a_click(houdini: HoudiniApp) -> None:
    """Modal Qt dialog is answered with a click."""
    houdini.run_script(FIXTURES / "scripts" / "open_qt_dialog.py")
    assert wait_for(lambda: _dialog_is_open(houdini)), "the dialog never appeared"

    houdini.text("qt_click", ref=houdini.ref(class_name="QPushButton", text="Yes"))

    assert wait_for(lambda: not _dialog_is_open(houdini)), "the dialog stayed open"
    assert stored_answer(houdini) == str(YES_BUTTON_RESULT)


def stored_answer(houdini: HoudiniApp) -> str:
    """The dialog's result, which the opening script stored on the application."""
    out = Path(tempfile.mkdtemp()) / "answer.txt"
    houdini.hscript(f"setenv QTPY_OUT = {out.as_posix()}")
    houdini.run_script(FIXTURES / "scripts" / "read_dialog_answer.py")

    return out.read_text(encoding="utf-8")


def _houdini_box(houdini: HoudiniApp) -> str | None:
    """Ref of the small ``RE_Window`` that is Houdini's message box, if one is open."""
    found = houdini.text("qt_find_widget", object_name="RE_Window", visible_only=True)

    for ref, width, height in re.findall(r"\[ref=([^\]]+)\] (\d+)x(\d+)", found):
        if int(width) < 400 and int(height) < 300:
            return str(ref)

    return None


def open_houdini_box(houdini: HoudiniApp) -> Path:
    """Open Houdini's message box and return the file that receives the answer."""
    answer = Path(tempfile.mkdtemp()) / "answer.txt"
    houdini.hscript(f"setenv QTPY_OUT = {answer.as_posix()}")
    houdini.run_script(FIXTURES / "scripts" / "open_houdini_message.py")
    assert wait_for(lambda: _houdini_box(houdini) is not None), "Houdini's box never appeared"

    return answer


def press_until_answered(houdini: HoudiniApp, answer: Path, keys: str) -> bool:
    """Send ``keys`` to Houdini's box until it answers (it ignores keys while still opening)."""
    deadline = time.monotonic() + 15

    while time.monotonic() < deadline:
        if answer.exists():
            return True

        box = _houdini_box(houdini)

        if box is not None:
            houdini.call("qt_keys", ref=box, keys=keys)

        time.sleep(0.7)

    return answer.exists()


def test_houdinis_own_message_box_takes_return_for_its_default(houdini: HoudiniApp) -> None:
    """Houdini's own message box takes return for its default."""
    answer = open_houdini_box(houdini)

    assert press_until_answered(houdini, answer, "Return"), "the box was not answered"
    assert "0" == answer.read_text(encoding="utf-8")


def test_houdinis_own_message_box_takes_escape_for_its_close_choice(houdini: HoudiniApp) -> None:
    """Houdini's own message box takes escape for its close choice."""
    answer = open_houdini_box(houdini)

    assert press_until_answered(houdini, answer, "Escape"), "the box was not answered"
    assert "1" == answer.read_text(encoding="utf-8")
