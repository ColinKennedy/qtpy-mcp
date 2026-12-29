"""Houdini itself: the pieces that are Qt, and the host tools for everything that is not.

Houdini draws most of its interface with its own toolkit (OpenGL windows), so the probe sees
only a few dozen Qt widgets there. Native Houdini is reached through ``qt_host`` (hscript).
"""

from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path

from tests.houdini.conftest import FIXTURES, HoudiniApp


def test_host_is_houdini(houdini: HoudiniApp) -> None:
    """Host is Houdini."""
    reply = json.loads(houdini.text("qt_host", action="info"))

    assert reply == {"host": "houdini"}


def test_hscript_round_trip(houdini: HoudiniApp) -> None:
    """Hscript round trip."""
    assert houdini.hscript("echo hello").strip() == "hello"


def test_hscript_error_comes_back_as_an_error(houdini: HoudiniApp) -> None:
    """Hscript error comes back as an error."""
    reply = json.loads(houdini.text("qt_host", action="run", command="no_such_command_xyz"))

    assert reply["error"]


def test_houdini_selection_is_readable(houdini: HoudiniApp) -> None:
    """Houdini selection is readable."""
    houdini.run_script(FIXTURES / "scripts" / "select_node.py")

    reply = json.loads(houdini.text("qt_host", action="selection"))

    assert reply["selection"] == ["/obj/qml_demo"]


def test_houdini_gl_windows_are_qt_windows(houdini: HoudiniApp) -> None:
    """Houdini GL windows are Qt windows."""
    windows = houdini.text("qt_list_windows")

    assert "RE_Window" in windows


def test_snapshot_describes_the_qt_part_of_houdini(houdini: HoudiniApp) -> None:
    """Snapshot describes the Qt part of Houdini."""
    snapshot = houdini.text("qt_snapshot", max_depth=3)

    assert snapshot.startswith("Widgets:")
    assert "RE_GLDrawable" in snapshot


def test_find_anywhere_reaches_houdini_widgets(houdini: HoudiniApp) -> None:
    """Find anywhere reaches Houdini widgets."""
    out = houdini.text("qt_find_widget", object_name="RE_Window", visible_only=False)

    assert "RE_Window" in out


def test_event_loop_answers_while_houdini_redraws(houdini: HoudiniApp) -> None:
    """Houdini never goes idle, but a probe call must still be answered promptly."""
    started = time.monotonic()
    houdini.text("qt_list_windows")

    assert time.monotonic() - started < 5


def test_qt_messages_are_collected(houdini: HoudiniApp) -> None:
    """Qt messages are collected."""
    houdini.run_script(FIXTURES / "scripts" / "emit_qt_warning.py")

    out = houdini.text("qt_messages")

    assert "qtpy-mcp-test-marker" in out


def test_probe_runs_on_houdinis_gui_thread(houdini: HoudiniApp) -> None:
    """Probe runs on Houdini's GUI thread."""
    out = houdini.text("qt_thread_check")

    assert "main" in out.lower() or "gui" in out.lower()


def test_open_panel_through_the_host(houdini: HoudiniApp) -> None:
    """Open panel through the host."""
    before = len(floating_panels(houdini))

    houdini.text("qt_host", action="open_panel", name="TreeView")

    try:
        deadline = time.monotonic() + 8

        while len(floating_panels(houdini)) <= before and time.monotonic() < deadline:
            time.sleep(0.5)

        assert len(floating_panels(houdini)) == before + 1
    finally:
        houdini.run_script(FIXTURES / "scripts" / "close_floating.py")


def floating_panels(houdini: HoudiniApp) -> list[str]:
    """Names of Houdini's floating panels, read through a script that writes them to a file."""
    out = Path(tempfile.mkdtemp()) / "panels.txt"
    houdini.hscript(f"setenv QTPY_OUT = {out.as_posix()}")
    houdini.run_script(FIXTURES / "scripts" / "list_floating.py")

    return out.read_text(encoding="utf-8").split()
