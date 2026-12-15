"""``qt_close`` and a plain exit end an attached Maya cleanly, with QML open.

Each test launches its own Maya (``zz``: runs last, and never touches the session's Maya, so a
``QTPY_MCP_MAYA_REUSE`` Maya from the other tests survives). After the exit it checks the exit
code and the ``faulthandler`` file the probe-attached Maya wrote, which stays empty unless Maya
crashed.
"""

from __future__ import annotations

import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from qtpy_mcp import registry
from tests.maya.conftest import (
    MayaApp,
    attach_when_ready,
    clean_environment,
    close_start_up_boxes,
    maya_executable,
    wait_for_start_up_end,
    wait_for_window,
)
from tests.real.conftest import Harness, text_of

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "maya"
QML = (FIXTURES / "qml" / "lifecycle.qml").as_posix()
pytestmark = pytest.mark.timeout(900)


def _launch(harness: Harness, tmp_path: Path) -> tuple[MayaApp, float]:
    """Start a Maya of our own, attach the probe, return it and the first attach's seconds."""
    diagnostics = tmp_path / "host"
    diagnostics.mkdir()
    app_dir = tmp_path / "app"
    app_dir.mkdir()
    with (
        (diagnostics / "stdout.txt").open("wb") as stdout,
        (diagnostics / "stderr.txt").open("wb") as stderr,
    ):
        proc = subprocess.Popen(
            [str(maya_executable())],
            env=clean_environment(registry.registry_dir(), app_dir),
            stdout=stdout,
            stderr=stderr,
        )
    app = MayaApp(harness, proc, diagnostics)
    wait_for_window(app, r"Maya")
    time.sleep(15)
    started = time.monotonic()
    attach_when_ready(app)
    attach_seconds = time.monotonic() - started
    wait_for_start_up_end(app)
    app.mel("appHome -e -v off")
    wait_for_window(app, r"Autodesk Maya")
    deadline = time.monotonic() + 60
    while not any(i.pid == app.pid for i in registry.list_instances()):
        assert time.monotonic() < deadline, "the attached probe never registered"
        time.sleep(1)
    close_start_up_boxes(app)
    fault = diagnostics / "faulthandler.txt"
    app.py_exec(
        "import faulthandler, __main__; "
        f"__main__._qtmcp_fault = open({fault.as_posix()!r}, 'w'); "
        "faulthandler.enable(__main__._qtmcp_fault, all_threads=True)"
    )
    return app, attach_seconds


@pytest.fixture
def own_maya(harness: Harness, tmp_path: Path) -> Iterator[tuple[MayaApp, float]]:
    app, seconds = _launch(harness, tmp_path)
    try:
        yield app, seconds
    finally:
        app.stop()  # only this PID (and its children); a no-op once Maya has exited


def _open_qml(app: MayaApp) -> None:
    app.py_exec((FIXTURES / "scripts" / "lifecycle_qml_host.py").read_text(encoding="utf-8"))
    assert app.py(f"__import__('__main__').lc_open_qml({QML!r})") == ""
    found = app.text("qt_find_widget", object_name="lcQmlRoot", visible_only=False)
    assert "lcQmlRoot" in found, found


def _wait_exit(app: MayaApp, seconds: float) -> int:
    deadline = time.monotonic() + seconds
    while app.alive() and time.monotonic() < deadline:
        time.sleep(0.5)
    assert not app.alive(), "Maya is still running"
    assert app.proc.returncode is not None
    return int(app.proc.returncode)


def _assert_no_crash(app: MayaApp, code: int) -> None:
    assert app.diagnostics is not None
    fault = (app.diagnostics / "faulthandler.txt").read_text(encoding="utf-8")
    stderr = (app.diagnostics / "stderr.txt").read_text(encoding="utf-8", errors="replace")
    assert fault.strip() == "", f"faulthandler wrote:\n{fault}"
    assert "Fatal Python error" not in stderr, stderr[-2000:]
    assert code == 0, f"exit code {code}; stderr tail:\n{stderr[-1500:]}"


def test_first_attach_time_is_reported_and_bounded(
    own_maya: tuple[MayaApp, float],
) -> None:
    app, seconds = own_maya
    print(f"first attach (qt_attach until registered): {seconds:.1f}s")
    assert seconds < 120, f"the first attach took {seconds:.1f}s"
    assert app.mel("about -version")


def test_plain_exit_with_the_probe_attached_and_qml_open(
    own_maya: tuple[MayaApp, float],
) -> None:
    app, _ = own_maya
    _open_qml(app)
    app.mel("file -f -new")

    # ``quit -force`` ends the process from inside; the reply may never arrive.
    app.call("qt_host", action="run", command="quit -force")

    _assert_no_crash(app, _wait_exit(app, 90))


def test_qt_close_quits_an_attached_maya_with_qml_open(
    own_maya: tuple[MayaApp, float],
) -> None:
    app, _ = own_maya
    _open_qml(app)
    app.mel("file -f -new")

    result = app.call("qt_close", timeout=90.0)

    assert not result.is_error, text_of(result)
    _assert_no_crash(app, _wait_exit(app, 90))
    assert not any(i.pid == app.pid for i in registry.list_instances())
