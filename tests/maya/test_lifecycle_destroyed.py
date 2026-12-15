"""Refs to Maya widgets that Maya deletes must fail with a clear message and never crash Maya."""

from __future__ import annotations

import time
from pathlib import Path

from tests.maya.conftest import MayaApp
from tests.real.conftest import text_of

SCRIPTS = Path(__file__).resolve().parents[1] / "fixtures" / "maya" / "scripts"
CLEAR = ("no longer exists", "not found", "expired", "destroyed", "deleted")


def _dead_ref_calls(ref: str) -> list[tuple[str, dict[str, object]]]:
    return [
        ("qt_widget_details", {"ref": ref}),
        ("qt_get_text", {"ref": ref}),
        ("qt_click", {"ref": ref}),
        ("qt_check_visible", {"ref": ref}),
        ("qt_screenshot", {"ref": ref}),
        ("qt_describe_layout", {"ref": ref}),
        ("qt_neighbors", {"ref": ref}),
        ("qt_generate_locator", {"ref": ref}),
        ("qt_set_property", {"ref": ref, "property_name": "enabled", "value": False}),
        ("qt_type", {"ref": ref, "text": "x"}),
        ("qt_object_tree", {"root_ref": ref}),
    ]


def _assert_all_report_destroyed(maya: MayaApp, ref: str) -> None:
    for tool, args in _dead_ref_calls(ref):
        result = maya.call(tool, **args)
        message = text_of(result).lower()
        assert result.is_error, f"{tool} answered a dead ref: {message[:200]}"
        assert any(word in message for word in CLEAR), f"{tool}: {message[:300]}"
        assert "traceback" not in message, f"{tool} leaked a traceback: {message[:400]}"
    assert maya.mel("about -version"), "Maya stopped answering after the dead-ref calls"


def _wait_gone(maya: MayaApp, expression: str) -> None:
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if maya.py(expression) == "False":
            return
        time.sleep(0.2)
    raise AssertionError(f"{expression} stayed true")


def test_closed_cmds_window_gives_a_destroyed_error(maya: MayaApp) -> None:
    maya.run_script(SCRIPTS / "lifecycle_window.py", NAME="lcWinA")
    button = maya.visible_ref(object_name="lcWinAButton")
    field = maya.visible_ref(object_name="lcWinAField")
    assert "hello" in maya.text("qt_get_text", ref=field)
    window_ref = maya.visible_ref(object_name="lcWinA")

    maya.mel("deleteUI lcWinA")
    _wait_gone(maya, "__import__('maya.cmds').cmds.window('lcWinA', exists=True)")

    for ref in (button, field, window_ref):
        _assert_all_report_destroyed(maya, ref)
    # A fresh find works and does not return the dead widgets.
    result = maya.call("qt_find_widget", object_name="lcWinAButton", visible_only=False)
    assert "lcWinAButton" not in text_of(result) or result.is_error


def test_selection_change_rebuilds_the_attribute_editor(maya: MayaApp) -> None:
    maya.mel("file -f -new")
    maya.mel("polyCube -n lcAeCube; polySphere -n lcAeSphere; select lcAeCube; openAEWindow")
    deadline = time.monotonic() + 20
    ref = ""
    while time.monotonic() < deadline and not ref:
        found = maya.call("qt_find_widget", object_name="AEnodeNameField", visible_only=False)
        if not found.is_error and "[ref=" in text_of(found):
            ref = text_of(found).split("[ref=")[1].split("]")[0]
        time.sleep(0.5)
    assert ref, "the Attribute Editor never showed its node name field"
    assert "lcAeCube" in maya.text("qt_get_text", ref=ref)

    # Rebuild the editor many times, calling tools while it happens.
    for index in range(12):
        maya.mel("select lcAeSphere" if index % 2 == 0 else "select lcAeCube")
        result = maya.call("qt_get_text", ref=ref)
        message = text_of(result).lower()
        assert result.is_error is False or any(w in message for w in CLEAR), message
        assert "traceback" not in message, message
    maya.mel("select lcAeSphere")
    time.sleep(1)
    after = maya.call("qt_get_text", ref=ref)
    # Maya either reuses the field (new text) or replaces it (clear error); both are fine.
    if after.is_error:
        assert any(w in text_of(after).lower() for w in CLEAR), text_of(after)
    else:
        assert "lcAeSphere" in text_of(after)
    fresh = maya.text("qt_find_widget", object_name="AEnodeNameField", visible_only=False)
    assert "AEnodeNameField" in fresh
    assert maya.mel("about -version")


def test_deleted_workspace_control_gives_a_destroyed_error(maya: MayaApp) -> None:
    maya.run_script(SCRIPTS / "lifecycle_workspace.py", NAME="lcWorkA")
    deadline = time.monotonic() + 20
    button = ""
    while time.monotonic() < deadline and not button:
        found = maya.call("qt_find_widget", object_name="lcWorkAButton", visible_only=False)
        if not found.is_error and "[ref=" in text_of(found):
            button = text_of(found).split("[ref=")[1].split("]")[0]
        time.sleep(0.5)
    assert button, "the workspace control never built its button"
    field = maya.ref(object_name="lcWorkAField")

    maya.mel("deleteUI -control lcWorkA")
    _wait_gone(maya, "__import__('maya.cmds').cmds.workspaceControl('lcWorkA', exists=True)")

    for ref in (button, field):
        _assert_all_report_destroyed(maya, ref)
