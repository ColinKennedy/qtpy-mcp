"""A ``QQuickWidget`` in a ``workspaceControl`` opened and closed 20 times with refs held."""

from __future__ import annotations

import re
import time
from pathlib import Path

import pytest

from tests.maya.conftest import MayaApp
from tests.real.conftest import text_of

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "maya"
QML = (FIXTURES / "qml" / "lifecycle.qml").as_posix()
CLEAR = ("no longer exists", "not found", "expired", "destroyed", "deleted")
LOOPS = 20
pytestmark = pytest.mark.timeout(900)


def _ref_of(maya: MayaApp, name: str) -> str:
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        found = maya.call("qt_find_widget", object_name=name, visible_only=False)
        match = re.search(r"\[ref=([^\]]+)\]", text_of(found))
        if not found.is_error and match:
            return match.group(1)
        time.sleep(0.3)
    pytest.fail(f"{name} never appeared")


def _assert_dead(maya: MayaApp, ref: str, context: str) -> None:
    for tool, args in (
        ("qt_widget_details", {"ref": ref}),
        ("qt_click", {"ref": ref}),
        ("qt_get_text", {"ref": ref}),
        ("qt_screenshot", {"ref": ref}),
    ):
        result = maya.call(tool, **args)
        message = text_of(result).lower()
        assert result.is_error, f"{context}: {tool} answered a dead ref {ref}"
        assert any(w in message for w in CLEAR), f"{context}: {tool}: {message[:200]}"
        assert "traceback" not in message, f"{context}: {tool}: {message[:300]}"


def test_quick_widget_in_workspace_control_open_close_loop(maya: MayaApp) -> None:
    maya.py_exec((FIXTURES / "scripts" / "lifecycle_qml_host.py").read_text(encoding="utf-8"))
    held: list[tuple[int, str, str]] = []
    started = time.monotonic()

    for index in range(LOOPS):
        errors = maya.py(f"__import__('__main__').lc_open_qml({QML!r})")
        assert errors == "", f"loop {index}: QML errors: {errors}"
        root = _ref_of(maya, "lcQmlRoot")
        widget = _ref_of(maya, "lcQmlWidget")
        held.append((index, root, widget))
        assert root not in {r for _, r, _ in held[:-1]}, "a new item reused an old ref"

        # No qt_click: Maya's PySide6 ships no QtTest, which QML input needs (other suite).
        changed = maya.call("qt_set_property", ref=root, property_name="clicks", value=1)
        assert not changed.is_error, f"loop {index}: {text_of(changed)}"
        label = _ref_of(maya, "lcQmlLabel")
        assert "clicks 1" in text_of(maya.call("qt_get_text", ref=label)), f"loop {index}"
        shot = maya.call("qt_screenshot", ref=widget, max_width=200)
        assert not shot.is_error, f"loop {index}: {text_of(shot)[:200]}"

        maya.py_exec("__import__('__main__').lc_close_qml()")
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if (
                maya.py("__import__('maya.cmds').cmds.workspaceControl('lcQmlWC', exists=True)")
                == "False"
            ):
                break
            time.sleep(0.2)
        # The refs held from this loop are dead now; the freshly closed ones must say so.
        _assert_dead(maya, root, f"loop {index} just closed")
        _assert_dead(maya, label, f"loop {index} just closed")
        _assert_dead(maya, widget, f"loop {index} just closed")

    # Every ref held from every earlier loop still fails cleanly, none was recycled.
    for index, root, widget in held:
        _assert_dead(maya, root, f"held ref of loop {index}")
        _assert_dead(maya, widget, f"held ref of loop {index}")
    print(f"{LOOPS} open/close loops in {time.monotonic() - started:.1f}s")
    assert maya.mel("about -version")
    fault = (maya.diagnostics / "faulthandler.txt") if maya.diagnostics else None
    if fault is not None and fault.exists():
        assert fault.read_text(encoding="utf-8").strip() == ""
