"""Set-up and attach on a real Maya: repeat attach, bad targets, instances, ``qt_host``, eval."""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from qtpy_mcp import registry
from qtpy_mcp.server import capabilities
from tests.maya.conftest import ENV_VAR, MayaApp, clean_environment
from tests.real.conftest import Harness, text_of

QML_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "qml"
# A pid no process has (Windows pids are multiples of four, so an odd one never exists).
MISSING_PID = 4194301


def test_attach_twice_is_safe(maya: MayaApp) -> None:
    before = [i.id for i in registry.list_instances() if i.pid == maya.pid]
    started = time.monotonic()

    again = maya.harness.drive("qt_attach", {"pid": maya.pid, "timeout": 30})

    elapsed = time.monotonic() - started
    after = [i.id for i in registry.list_instances() if i.pid == maya.pid]
    # Either a clear success or a clear refusal is fine; a second probe or a hang is not.
    assert before == after and len(after) == 1, (before, after, text_of(again))
    assert elapsed < 30, f"second attach took {elapsed:.1f}s"
    assert maya.mel("about -version"), "Maya stopped answering after the second attach"


def test_attach_to_a_missing_pid_says_why(harness: Harness) -> None:
    result = harness.drive("qt_attach", {"pid": MISSING_PID, "timeout": 5})

    assert result.is_error
    message = text_of(result)
    assert str(MISSING_PID) in message or "process" in message.lower(), message


def test_attach_to_mayapy_without_a_qapplication_is_a_clear_error(
    harness: Harness, tmp_path: Path
) -> None:
    mayapy = Path(os.environ[ENV_VAR]) / "bin" / "mayapy.exe"
    assert mayapy.is_file()
    env = clean_environment(tmp_path / "registry", tmp_path / "app")
    (tmp_path / "app").mkdir()
    proc = subprocess.Popen(
        [str(mayapy), "-c", "import time; time.sleep(240)"],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        time.sleep(8)  # let the interpreter start
        assert proc.poll() is None, "mayapy exited by itself"
        started = time.monotonic()

        result = harness.drive("qt_attach", {"pid": proc.pid, "timeout": 20})

        elapsed = time.monotonic() - started
        assert result.is_error, text_of(result)
        message = text_of(result)
        assert message.strip(), "empty error"
        assert "no QApplication" in message, message
        assert elapsed < 60, f"{elapsed:.1f}s"
        assert not any(i.pid == proc.pid for i in registry.list_instances())
    finally:
        subprocess.run(
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"], check=False, capture_output=True
        )
        proc.wait(timeout=30)


def test_list_and_select_instance(maya: MayaApp) -> None:
    listing = text_of(maya.harness.drive("qt_list_instances", {}))
    assert str(maya.pid) in listing
    assert re.search(r"PySide6 6\.8", listing), listing
    assert "AUTODESK MAYA" in listing.upper(), listing

    selected = maya.harness.drive("qt_select_instance", {"instance": maya.pid})
    assert not selected.is_error, text_of(selected)
    assert str(maya.pid) in text_of(selected)
    # With the instance selected, a call needs no ``instance`` argument.
    windows = maya.harness.drive("qt_list_windows", {})
    assert not windows.is_error, text_of(windows)

    missing = maya.harness.drive("qt_select_instance", {"instance": "no-such-instance"})
    assert missing.is_error
    assert text_of(missing).strip()


def test_host_info_run_and_selection(maya: MayaApp) -> None:
    info = json.loads(maya.text("qt_host", action="info"))
    assert info["host"] == "maya", info

    assert maya.mel("about -version") == maya.py("__import__('maya.cmds').cmds.about(version=True)")
    maya.mel("file -f -new")
    maya.mel("polyCube -n lcCube1")
    maya.mel("polySphere -n lcSphere1")
    maya.mel("select -r lcCube1 lcSphere1")

    selection = json.loads(maya.text("qt_host", action="selection"))
    assert selection["selection"] == ["lcCube1", "lcSphere1"], selection
    assert selection["selection"] == json.loads(
        maya.py("__import__('json').dumps(__import__('maya.cmds').cmds.ls(sl=True))")
    )

    maya.mel("select -cl")
    assert json.loads(maya.text("qt_host", action="selection"))["selection"] == []

    failing = maya.call("qt_host", action="run", command="thisIsNotAMelCommand -x")
    assert failing.is_error
    assert text_of(failing).strip()
    assert maya.mel("about -version"), "Maya stopped answering after a failing MEL command"


@pytest.mark.parametrize("panel", ["NodeEditorWindow", "Outliner"])
def test_host_open_panel(maya: MayaApp, panel: str) -> None:
    reply = maya.call("qt_host", action="open_panel", name=panel)

    assert not reply.is_error, text_of(reply)
    assert maya.mel("about -version")


def test_host_open_panel_unknown_name_fails_clearly(maya: MayaApp) -> None:
    reply = maya.call("qt_host", action="open_panel", name="NoSuchPanelAnywhere")

    assert reply.is_error
    message = text_of(reply)
    assert "NoSuchPanelAnywhere" in message or "panel" in message.lower(), message
    assert "Traceback" not in message, message


def test_host_run_with_the_wrong_host_is_refused(maya: MayaApp) -> None:
    reply = maya.call("qt_host", action="run", command="print 1", host="houdini")

    assert reply.is_error
    assert text_of(reply).strip()


@pytest.fixture
def eval_enabled(maya: MayaApp) -> Iterator[None]:
    """Turn the ``eval`` capability on in the server and ``QTPY_MCP_ALLOW_EVAL`` on in Maya."""
    maya.py_exec("import os; os.environ['QTPY_MCP_ALLOW_EVAL'] = '1'")
    capabilities.apply(capabilities.CapabilitiesConfig(groups=frozenset(capabilities.GROUPS)))
    try:
        yield
    finally:
        capabilities.apply(capabilities.CapabilitiesConfig(groups=capabilities._ALL_BUT_EVAL))
        maya.py_exec("import os; os.environ.pop('QTPY_MCP_ALLOW_EVAL', None)")


def test_eval_is_refused_without_the_capability(maya: MayaApp) -> None:
    result = maya.harness.drive("qt_eval", {"code": "1+1", "instance": maya.pid})

    assert result.is_error
    assert "eval" in text_of(result).lower()


def test_eval_runs_in_maya_when_enabled(maya: MayaApp, eval_enabled: None) -> None:
    out = maya.text("qt_eval", code="__import__('maya.cmds').cmds.about(version=True)")
    assert out.startswith("Value:") and "2027" in out, out

    statements = maya.call(
        "qt_eval",
        code="import maya.cmds as c\nresult = c.polyCube(name='lcEvalCube')[0]",
    )
    assert not statements.is_error, text_of(statements)
    assert maya.py("__import__('maya.cmds').cmds.objExists('lcEvalCube')") == "True"
    maya.mel("delete lcEvalCube")

    raising = maya.call("qt_eval", code="1/0")
    assert raising.is_error
    assert "ZeroDivisionError" in text_of(raising)


def test_eval_is_refused_by_maya_without_the_env_flag(maya: MayaApp) -> None:
    capabilities.apply(capabilities.CapabilitiesConfig(groups=frozenset(capabilities.GROUPS)))
    try:
        result = maya.call("qt_eval", code="1+1")
    finally:
        capabilities.apply(capabilities.CapabilitiesConfig(groups=capabilities._ALL_BUT_EVAL))

    assert result.is_error
    assert "QTPY_MCP_ALLOW_EVAL" in text_of(result)


def test_qt_launch_of_maya_is_not_applicable_but_a_plain_qml_file_launches(
    maya: MayaApp,
) -> None:
    """Maya is attached, never launched with the probe; ``qt_launch(qml=...)`` still works here."""
    launched = maya.harness.drive(
        "qt_launch",
        {
            "qml": str(QML_DIR / "basic.qml"),
            "mode": "view",
            "offscreen": True,
            "name": "lc-plain-qml",
            "startup_timeout": 60,
            "env": {"QT_QUICK_BACKEND": "software", "PYTHONPATH": str(Path("src").resolve())},
        },
    )
    assert not launched.is_error, text_of(launched)
    match = re.search(r"pid (\d+)", text_of(launched))
    assert match, text_of(launched)
    pid = int(match.group(1))
    try:
        assert pid != maya.pid
        found = maya.harness.drive(
            "qt_find_widget", {"instance": pid, "object_name": "box", "visible_only": False}
        )
        assert not found.is_error, text_of(found)
    finally:
        closed = maya.harness.drive("qt_close", {"instance": pid, "force": True, "timeout": 10})
        assert not closed.is_error, text_of(closed)
    assert any(i.pid == maya.pid for i in registry.list_instances())


def test_qt_settings_read_and_isolate(maya: MayaApp) -> None:
    allsettings = maya.text("qt_settings", action="read")
    assert allsettings.strip()
    json.loads(allsettings)

    isolated = maya.call("qt_settings", action="isolate")
    assert not isolated.is_error, text_of(isolated)

    missing = json.loads(maya.text("qt_settings", action="read", key="lc/no/such/key"))
    assert missing is not None


def test_qt_messages_capture_warnings_emitted_inside_maya(maya: MayaApp) -> None:
    marker = f"lifecycle-marker-{time.monotonic_ns()}"
    maya.py_exec(
        "from PySide6 import QtCore; "
        f"QtCore.qWarning({marker!r}); QtCore.qCritical('crit-' + {marker!r})"
    )

    warnings = maya.text("qt_messages", level="warning")

    assert marker in warnings, warnings
    assert f"crit-{marker}" in warnings, warnings
    # Reading clears the buffer; a second round proves the level filter.
    maya.py_exec(
        "from PySide6 import QtCore; "
        f"QtCore.qWarning({marker!r}); QtCore.qCritical('crit-' + {marker!r})"
    )
    critical = maya.text("qt_messages", level="critical")
    assert f"[CRITICAL] crit-{marker}" in critical, critical
    assert f"[WARNING] {marker}" not in critical
