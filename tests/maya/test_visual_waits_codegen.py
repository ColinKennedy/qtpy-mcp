"""Waits, expectations, locators and code generation against Maya's widgets."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

import pytest

from qtpy_mcp.client import QtClient
from qtpy_mcp.client.codegen import locate
from tests.maya.conftest import FIXTURES, MayaApp
from tests.real.conftest import text_of

SCRIPTS = FIXTURES / "scripts"
TEST_NAME = "test_recorded_in_maya"
SHOW_LATER = (
    "from PySide6 import QtCore, QtWidgets\n"
    "import __main__\n"
    "def _later():\n"
    "    w = QtWidgets.QWidget()\n"
    "    w.setObjectName('qtmcpLate')\n"
    "    w.setWindowTitle('qtmcp late window')\n"
    "    w.show()\n"
    "    __main__.qtmcp_late = w\n"
    "QtCore.QTimer.singleShot(1200, _later)\n"
)


@pytest.fixture(scope="module")
def swatch(maya: MayaApp) -> MayaApp:
    maya.run_script(SCRIPTS / "visual_widget.py")
    time.sleep(1.5)
    return maya


def reset_shot(app: MayaApp) -> None:
    app.py_exec(
        "import __main__\n"
        "__main__.qtmcp_shot.update(clicks=0, text='', check=False)\n"
        "from maya import cmds\n"
        "cmds.textField('qtmcpShotText', edit=True, text='')\n"
    )


def close_late(app: MayaApp) -> None:
    app.py_exec(
        "import __main__\n"
        "w = getattr(__main__, 'qtmcp_late', None)\n"
        "if w is not None:\n"
        "    w.close(); w.deleteLater(); __main__.qtmcp_late = None\n"
    )


def test_expect_property_text_visible_enabled(swatch: MayaApp) -> None:
    window = swatch.visible_ref(object_name="qtmcpSwatch")
    button = swatch.visible_ref(object_name="qtmcpShotButton")

    for kind, args in (
        ("property", {"property_name": "windowTitle", "expected": "qtmcp swatch"}),
        ("visible", {}),
        ("enabled", {}),
    ):
        target = window if kind == "property" else button
        out = swatch.text("qt_expect", ref=target, kind=kind, **args)
        assert out.startswith("OK"), out
    text = swatch.text("qt_expect", ref=button, kind="text", expected="Shot", mode="contains")
    assert text.startswith("OK")


def test_expect_mismatch_reports_a_diff(swatch: MayaApp) -> None:
    window = swatch.visible_ref(object_name="qtmcpSwatch")

    result = swatch.call(
        "qt_expect", ref=window, kind="property", property_name="windowTitle", expected="nope"
    )

    assert result.is_error
    assert "qtmcp swatch" in text_of(result)
    assert "nope" in text_of(result)


def test_expect_negate_and_geometry(swatch: MayaApp) -> None:
    red = swatch.visible_ref(object_name="qtmcpRed")

    geo = swatch.text("qt_expect", ref=red, kind="geometry", expected={"width": 100, "height": 120})
    neg = swatch.text(
        "qt_expect", ref=red, kind="property", property_name="objectName", expected="x", negate=True
    )

    assert geo.startswith("OK")
    assert neg.startswith("OK")


def test_expect_timeout_waits_for_a_late_change(swatch: MayaApp) -> None:
    window = swatch.visible_ref(object_name="qtmcpSwatch")
    swatch.py_exec(
        "from PySide6 import QtCore\n"
        "import __main__\n"
        "__main__.qtmcp_swatch.setWindowTitle('qtmcp swatch')\n"
        "QtCore.QTimer.singleShot(\n"
        "    800, lambda: __main__.qtmcp_swatch.setWindowTitle('late title'))\n"
    )

    out = swatch.text(
        "qt_expect",
        ref=window,
        kind="property",
        property_name="windowTitle",
        expected="late title",
        timeout_ms=4000,
    )

    assert out.startswith("OK")
    swatch.py_exec("__import__('__main__').qtmcp_swatch.setWindowTitle('qtmcp swatch')")


def test_wait_for_widget_visible_and_property(swatch: MayaApp) -> None:
    close_late(swatch)
    swatch.py_exec(SHOW_LATER)

    visible = swatch.text(
        "qt_wait_for", condition="widget_visible", object_name="qtmcpLate", timeout_ms=6000
    )
    late = swatch.visible_ref(object_name="qtmcpLate")
    prop = swatch.text(
        "qt_wait_for",
        condition="property_equals",
        ref=late,
        property_name="windowTitle",
        value="qtmcp late window",
        timeout_ms=3000,
    )

    assert "Condition met" in visible
    assert prop
    close_late(swatch)


def test_wait_for_window_count_changed(swatch: MayaApp) -> None:
    close_late(swatch)
    swatch.py_exec(SHOW_LATER)

    out = swatch.text("qt_wait_for", condition="window_count_changed", timeout_ms=6000)

    print("WINDOWCOUNT", out)
    assert out
    close_late(swatch)


def test_wait_for_times_out_clearly(swatch: MayaApp) -> None:
    result = swatch.call(
        "qt_wait_for", condition="widget_visible", object_name="qtmcpNeverExists", timeout_ms=600
    )

    assert result.is_error
    assert "qtmcpNeverExists" in text_of(result) or "timed out" in text_of(result).lower()


def test_wait_until_window_appears_and_closes(swatch: MayaApp) -> None:
    close_late(swatch)
    swatch.py_exec(SHOW_LATER)

    appeared = swatch.text(
        "qt_wait_until",
        condition="window_appears",
        window_title="qtmcp late window",
        timeout_ms=6000,
    )
    swatch.py_exec(
        "from PySide6 import QtCore\nimport __main__\n"
        "QtCore.QTimer.singleShot(800, lambda: __main__.qtmcp_late.close())\n"
    )
    closed = swatch.text(
        "qt_wait_until",
        condition="window_closes",
        window_title="qtmcp late window",
        timeout_ms=6000,
    )

    print("WINDOW", appeared, "|", closed)
    assert appeared and closed
    close_late(swatch)


def test_wait_until_dialog_appears(swatch: MayaApp) -> None:
    swatch.py_exec(
        "from PySide6 import QtCore, QtWidgets\nimport __main__\n"
        "def _dlg():\n"
        "    d = QtWidgets.QDialog(); d.setWindowTitle('qtmcp late dialog'); d.show()\n"
        "    __main__.qtmcp_ldlg = d\n"
        "QtCore.QTimer.singleShot(1000, _dlg)\n"
    )

    out = swatch.text(
        "qt_wait_until",
        condition="dialog_appears",
        window_title="qtmcp late dialog",
        timeout_ms=6000,
    )

    assert out
    swatch.py("(__import__('__main__').qtmcp_ldlg.close(), True)[1]")


def test_wait_until_event_loop_idle(swatch: MayaApp) -> None:
    assert swatch.text("qt_wait_until", condition="event_loop_idle", timeout_ms=5000, idle_ms=100)


def test_wait_until_animation_finished_on_a_widget_animation(swatch: MayaApp) -> None:
    swatch.py_exec(
        "import __main__\n__main__.qtmcp_anim.stop()\n"
        "__main__.qtmcp_anim.setDuration(1500)\n__main__.qtmcp_anim.start()"
    )
    found = swatch.call("qt_find_widget", class_name="QPropertyAnimation", visible_only=False)
    print("ANIMFIND", text_of(found))
    ref_match = re.search(r"\[ref=([^\]]+)\]", text_of(found))
    if ref_match is None:
        refused = swatch.call("qt_wait_until", condition="animation_finished", timeout_ms=500)
        assert refused.is_error
        assert "ref is required" in text_of(refused)
        return
    done = swatch.text(
        "qt_wait_until", condition="animation_finished", ref=ref_match.group(1), timeout_ms=8000
    )
    assert done


def test_wait_until_times_out_clearly(swatch: MayaApp) -> None:
    result = swatch.call(
        "qt_wait_until", condition="window_appears", window_title="never-there-xyz", timeout_ms=500
    )

    assert result.is_error
    assert text_of(result)


def test_generate_locator_round_trips(swatch: MayaApp) -> None:
    ref = swatch.visible_ref(object_name="qtmcpShotButton")

    out = swatch.text("qt_generate_locator", ref=ref)
    locator = json.loads(out[out.index("{") : out.index("\n\nOther strategies")])

    client = QtClient.connect(swatch.pid)
    try:
        found = locate(client, locator)
        details = client.call("widget_details", ref=found)
    finally:
        client.close()
    assert "qtmcpShotButton" in json.dumps(details)


def record_session(app: MayaApp, saved: Path) -> str:
    app.text("qt_codegen", action="start")
    try:
        app.text("qt_click", ref=app.visible_ref(object_name="qtmcpShotButton"))
        app.text("qt_click", ref=app.visible_ref(object_name="qtmcpShotButton"))
        app.text("qt_type", ref=app.visible_ref(object_name="qtmcpShotText"), text="recorded")
        app.text("qt_expect", ref=app.visible_ref(object_name="qtmcpShotButton"), kind="visible")
    finally:
        out = app.text("qt_codegen", action="stop", test_name=TEST_NAME, path=str(saved))
    assert "Recorded" in out
    return saved.read_text(encoding="utf-8")


def test_codegen_script_compiles(swatch: MayaApp, tmp_path: Path) -> None:
    reset_shot(swatch)

    script = record_session(swatch, tmp_path / "test_recorded.py")

    print(script)
    assert f"def {TEST_NAME}" in script
    assert "recorded" in script
    compile(script, "<recorded>", "exec")
    assert swatch.py("__import__('__main__').qtmcp_shot['clicks']") == "2"


def test_codegen_script_replays_against_live_maya(swatch: MayaApp, tmp_path: Path) -> None:
    saved = tmp_path / "test_recorded.py"
    script = record_session(swatch, saved)
    reset_shot(swatch)
    namespace: dict[str, object] = {}
    exec(compile(script, str(saved), "exec"), namespace)  # our own generated output
    client = QtClient.connect(swatch.pid)

    try:
        replay = namespace[TEST_NAME]
        assert callable(replay)
        replay(lambda _command: client)
    finally:
        client.close()

    assert swatch.py("__import__('__main__').qtmcp_shot['clicks']") == "2"
    assert re.search(
        "recorded",
        swatch.py("__import__('maya.cmds').cmds.textField('qtmcpShotText', q=True, text=True)"),
    )
