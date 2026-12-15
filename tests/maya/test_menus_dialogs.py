"""``qt_dialog`` and ``qt_stub`` against Maya dialogs; the answer is read back in Python."""

# ruff: noqa: E501  (long Maya script and MEL strings)

from __future__ import annotations

import json
import re
import time
from collections.abc import Iterator

import pytest

from tests.maya.conftest import MayaApp
from tests.real.conftest import text_of


def _wait_dialog(maya: MayaApp) -> str:
    deadline = time.monotonic() + 20
    out = ""
    while time.monotonic() < deadline:
        result = maya.call("qt_dialog", action="detect")
        out = text_of(result)
        if not result.is_error and "No " not in out[:12]:
            return out
        time.sleep(0.5)
    raise AssertionError(f"no dialog appeared: {out}")


@pytest.fixture(autouse=True)
def _no_dialog_left_open(maya: MayaApp) -> Iterator[None]:
    """A failed test must not leave a modal dialog that blocks every later test."""
    yield
    for _ in range(10):
        if maya.call("qt_dialog", action="reject").is_error:
            return


def _defer(maya: MayaApp, statements: str) -> None:
    """Run ``statements`` from a deferred call so the RPC that started it returns at once."""
    maya.py_exec(
        "import __main__\n"
        "from PySide6 import QtCore\n"
        "def _qtmcp_deferred():\n"
        + "".join(f"    {line}\n" for line in statements.strip().splitlines())
        + "QtCore.QTimer.singleShot(200, _qtmcp_deferred)\n"
    )


def _answer(maya: MayaApp) -> str:
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        value = maya.py("__import__('__main__').__dict__.get('qtmcp_answer', '<none>')")
        if value != "<none>":
            return value
        time.sleep(0.5)
    raise AssertionError("the dialog never returned")


def _reset(maya: MayaApp) -> None:
    maya.py_exec("__import__('__main__').__dict__.pop('qtmcp_answer', None)")


def test_confirm_dialog_buttons_are_read_and_the_answer_reaches_python(maya: MayaApp) -> None:
    _reset(maya)
    _defer(
        maya,
        "import maya.cmds as cmds\n"
        "__main__.qtmcp_answer = cmds.confirmDialog(title='qtmcp confirm', message='Proceed?',"
        " button=['Yes', 'No'], defaultButton='Yes', cancelButton='No', dismissString='No')",
    )

    detected = _wait_dialog(maya)
    maya.text("qt_dialog", action="accept", button="No")

    assert "Proceed?" in detected and "Yes" in detected and "No" in detected
    assert _answer(maya) == "No"


def test_confirm_dialog_reject_returns_the_dismiss_string(maya: MayaApp) -> None:
    _reset(maya)
    _defer(
        maya,
        "import maya.cmds as cmds\n"
        "__main__.qtmcp_answer = cmds.confirmDialog(title='qtmcp confirm', message='Sure?',"
        " button=['OK', 'Cancel'], defaultButton='OK', cancelButton='Cancel', dismissString='Cancel')",
    )
    _wait_dialog(maya)

    maya.text("qt_dialog", action="reject")

    assert _answer(maya) == "Cancel"


def test_prompt_dialog_text_is_typed_and_read_back(maya: MayaApp) -> None:
    _reset(maya)
    _defer(
        maya,
        "import maya.cmds as cmds\n"
        "button = cmds.promptDialog(title='qtmcp prompt', message='Name', button=['OK', 'Cancel'],"
        " defaultButton='OK', cancelButton='Cancel', dismissString='Cancel')\n"
        "__main__.qtmcp_answer = button + ':' + (cmds.promptDialog(q=True, text=True) if button == 'OK' else '')",
    )
    detected = _wait_dialog(maya)
    # Maya's prompt dialog is its own QDialog, not a QInputDialog: ``fill`` refuses it clearly
    # and the field is typed into like any other line edit.
    refused = maya.call("qt_dialog", action="fill", value="hello maya")
    dialog_ref = json.loads(detected)["ref"]
    tree = maya.text("qt_object_tree", ref=dialog_ref)
    fields = re.findall(r"QLineEdit[^\n]*\[ref=([^\]]+)\]", tree)
    assert fields, tree
    typed = [
        maya.call("qt_type", ref=field, text="hello maya", clear_first=True) for field in fields
    ]
    assert any(not result.is_error for result in typed)  # the others are hidden helper fields
    maya.text("qt_dialog", action="accept", button="OK")

    assert "qtmcp prompt" in detected
    assert refused.is_error and "input dialogs" in text_of(refused)
    assert _answer(maya) == "OK:hello maya"


def test_qmessagebox_parented_to_the_main_window(maya: MayaApp) -> None:
    _reset(maya)
    _defer(
        maya,
        "from PySide6 import QtWidgets\n"
        "main = [w for w in QtWidgets.QApplication.topLevelWidgets() if w.objectName() == 'MayaWindow'][0]\n"
        "box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Question, 'qtmcp box', 'Discard it?',"
        " QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No, main)\n"
        "__main__.qtmcp_answer = 'Yes' if box.exec() == QtWidgets.QMessageBox.StandardButton.Yes else 'No'",
    )

    detected = _wait_dialog(maya)
    maya.text("qt_dialog", action="accept", button="Yes")

    assert "Discard it?" in detected
    assert _answer(maya) == "Yes"


def test_qinputdialog_value_is_filled_and_returned(maya: MayaApp) -> None:
    _reset(maya)
    _defer(
        maya,
        "from PySide6 import QtWidgets\n"
        "main = [w for w in QtWidgets.QApplication.topLevelWidgets() if w.objectName() == 'MayaWindow'][0]\n"
        "text, ok = QtWidgets.QInputDialog.getText(main, 'qtmcp input', 'Label:')\n"
        "__main__.qtmcp_answer = f'{ok}:{text}'",
    )
    _wait_dialog(maya)

    maya.text("qt_dialog", action="fill", value="from the agent")
    maya.text("qt_dialog", action="accept")

    assert _answer(maya) == "True:from the agent"


def test_next_call_is_answered_while_a_modal_is_open(maya: MayaApp) -> None:
    _reset(maya)
    _defer(
        maya,
        "from PySide6 import QtWidgets\n"
        "__main__.qtmcp_answer = str(QtWidgets.QMessageBox.information(None, 'qtmcp modal', 'blocking'))",
    )
    _wait_dialog(maya)

    assert '"maya"' in maya.text("qt_host", action="info")
    assert "Modal: QMessageBox" in text_of(maya.call("qt_active_popup"))
    maya.text("qt_dialog", action="accept")
    _answer(maya)


def test_stub_file_dialog_answers_a_python_qfiledialog_static(
    maya: MayaApp, tmp_path_factory: pytest.TempPathFactory
) -> None:
    target = (tmp_path_factory.mktemp("stub") / "scene.ma").as_posix()
    maya.text("qt_stub", action="file_dialogs", open_files=[target], save_file=target)
    try:
        opened = maya.py(
            "__import__('PySide6.QtWidgets', fromlist=['x']).QFileDialog.getOpenFileName(None, 'x')"
        )
        saved = maya.py(
            "__import__('PySide6.QtWidgets', fromlist=['x']).QFileDialog.getSaveFileName(None, 'y')"
        )
        calls = maya.text("qt_stub", action="calls")
    finally:
        maya.text("qt_stub", action="off")

    assert target in opened
    assert target in saved
    assert '"kind": "open"' in calls and '"kind": "save"' in calls


def test_cmds_filedialog2_is_answered_through_qt_dialog(
    maya: MayaApp, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """``cmds.fileDialog2`` builds a C++ ``QFileDialog``, which a Python-level stub cannot reach.

    ``qt_stub`` therefore does not apply to it; ``qt_dialog`` answers the real dialog instead.
    """
    folder = tmp_path_factory.mktemp("filedialog")
    target = folder / "scene.ma"
    target.write_text("//Maya ASCII\n", encoding="utf-8")
    _reset(maya)
    _defer(
        maya,
        "import maya.cmds as cmds\n"
        "__main__.qtmcp_answer = str(cmds.fileDialog2(fileMode=1, caption='qtmcp file'))",
    )

    detected = _wait_dialog(maya)
    maya.text("qt_dialog", action="accept", path=str(target))

    assert '"kind": "file"' in detected
    assert _answer(maya) == str([target.as_posix()])


def test_stub_network_answers_a_request_from_maya(maya: MayaApp) -> None:
    maya.text(
        "qt_stub",
        action="network",
        network_rules=[{"url_contains": "qtmcp.invalid", "status": 200, "body": "stubbed-body"}],
    )
    try:
        maya.py_exec(
            "from PySide6 import QtCore, QtNetwork\n"
            "import __main__\n"
            "__main__.qtmcp_net = QtNetwork.QNetworkAccessManager()\n"
            "__main__.qtmcp_reply = __main__.qtmcp_net.get(QtNetwork.QNetworkRequest(QtCore.QUrl('http://qtmcp.invalid/x')))\n"
            "__main__.qtmcp_body = []\n"
            "__main__.qtmcp_reply.finished.connect(lambda: __main__.qtmcp_body.append(bytes(__main__.qtmcp_reply.readAll()).decode()))"
        )
        deadline = time.monotonic() + 10
        body = "[]"
        while time.monotonic() < deadline and body == "[]":
            time.sleep(0.5)
            body = maya.py("__import__('__main__').qtmcp_body")
    finally:
        maya.text("qt_stub", action="off")

    assert body == "['stubbed-body']"
