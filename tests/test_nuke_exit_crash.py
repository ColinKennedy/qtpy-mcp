r"""Regression test: Nuke must exit cleanly with the qtpy-mcp probe installed.

With the probe loaded, quitting Nuke 17.1 once crashed it (ACCESS_VIOLATION reading 0x10 in
Nuke's ``python311.dll``): the probe's Python Qt message handler was still installed while
Python shut down. ``Probe.shutdown`` now gives Qt its previous handler back on ``aboutToQuit``.

This test launches a real Nuke, so it is opt-in and skipped when:

* it is not selected with ``-m nuke`` (``addopts`` deselects the ``nuke`` marker, so CI never
  runs it);
* no Nuke executable is found (``QTPY_MCP_NUKE_EXE``, ``QTPY_MCP_NUKE``, a standard
  ``C:\Program Files\Nuke*`` install or ``nuke`` on ``PATH``);
* no Qt.py is installed here (the probe needs one and Nuke ships none);
* Nuke cannot start with the chosen licence mode (``QTPY_MCP_NUKE_ARGS``, default
  ``--nukex --nc``): it exits before showing a window.

Run it with::

    pytest tests/test_nuke_exit_crash.py -m nuke

Only the Nuke this test starts is ever killed (its own PID tree), and only on failure or timeout.
"""

from __future__ import annotations

import asyncio
import ctypes
import logging
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from qtpy_mcp import attach, registry
from qtpy_mcp.server.probe_client import ProbeClient
from tests.nuke.conftest import _windows, clean_environment

logger = logging.getLogger(__name__)

pytestmark = [
    pytest.mark.nuke,
    pytest.mark.skipif(sys.platform != "win32", reason="Nuke exit test drives Windows windows"),
]

WINDOW_TIMEOUT = 240.0
EXIT_TIMEOUT = 120.0
# QTPY_MCP_NUKE_SRC points the probe at another checkout (to prove the test fails on old code).
SRC = Path(os.environ.get("QTPY_MCP_NUKE_SRC") or Path(__file__).resolve().parents[1] / "src")
CRASH_FEEDBACK = "nukeCrashFeedback.exe"


Snapshot = dict[str, tuple[float, int]]


STARTUP = """import sys
import traceback
sys.path.insert(0, {src!r})
sys.path.append({qt_py!r})
try:
    from qtpy_mcp import probe

    outcome = "installed" if probe.install(name="nuke-exit-test") is not None else "failed"
except Exception:  # report to the test through the marker file
    outcome = "failed: " + traceback.format_exc()
with open({marker!r}, "w") as handle:
    handle.write(outcome)
"""


def _nuke_search_roots() -> list[Path]:
    """Return the folders that may hold a Nuke install."""
    roots: list[Path] = []
    install = os.environ.get("QTPY_MCP_NUKE")

    if install:
        roots.append(Path(install))

    program_files = os.environ.get("PROGRAMFILES", r"C:\Program Files")
    roots.extend(sorted(Path(program_files).glob("Nuke*"), reverse=True))

    return roots


def find_nuke_executable() -> Path | None:
    """The Nuke GUI executable, or ``None`` when this machine has none."""
    explicit = os.environ.get("QTPY_MCP_NUKE_EXE")

    if explicit:
        return Path(explicit) if Path(explicit).is_file() else None

    roots = _nuke_search_roots()

    for root in roots:
        found = sorted(root.glob("Nuke[0-9]*.exe"))

        if found:
            return found[-1]

    on_path = shutil.which("nuke")

    return Path(on_path) if on_path else None


def _is_fatal_event(path: Path) -> bool:
    try:
        return b'"fatal"' in path.read_bytes()
    except OSError as exc:
        logger.debug("could not read sentry event '%s': '%s'", path, exc)

        return False


def crash_evidence() -> Snapshot:
    """``(mtime, size)`` of every file in Nuke's ``sentry-db`` that a crash would touch.

    That is ``reports/*.dmp``, ``last_crash``, ``metadata``, ``attachments/*`` and any other
    file, except the ``*.run.lock`` and ``settings.dat`` files a normal start-up rewrites. Files
    of a live ``*.run`` folder count only when its ``__sentry-event`` says ``fatal``.
    """
    out: Snapshot = {}
    quiet = ("settings.dat",)

    for directory in sorted((Path.home() / "Documents" / "nuke").glob("*/sentry-db")):
        for path in directory.rglob("*"):
            if not path.is_file() or path.name in quiet or path.name.endswith(".run.lock"):
                continue

            run = next((p for p in path.parents if p.name.endswith(".run")), None)

            if run is not None and not _is_fatal_event(run / "__sentry-event"):
                continue

            stat = path.stat()
            out[str(path)] = (stat.st_mtime, stat.st_size)

    return out


def process_ids(image: str) -> set[int]:
    """PIDs of running processes with this image name (a read-only look)."""
    done = subprocess.run(
        ["tasklist", "/FI", f"IMAGENAME eq {image}", "/FO", "CSV", "/NH"],
        check=False,
        capture_output=True,
        text=True,
    )

    return {int(m.group(1)) for m in re.finditer(r'^"[^"]+","(\d+)"', done.stdout, re.MULTILINE)}


def _kill_tree(proc: subprocess.Popen[bytes]) -> None:
    """Kill this test's own Nuke and its children; never anything addressed by image name."""
    if proc.poll() is not None:
        return

    subprocess.run(
        ["taskkill", "/PID", str(proc.pid), "/T", "/F"], check=False, capture_output=True
    )

    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        logger.debug("taskkill did not end PID '%s'; killing it directly", proc.pid)
        proc.kill()
        proc.wait(timeout=15)


def _press_return_on_notice(pid: int) -> None:
    user32 = ctypes.windll.user32  # type: ignore[attr-defined,unused-ignore]

    for hwnd, title in _windows(pid):
        if title == "Nuke":  # the modal "non-commercial" box shown by --nc
            user32.PostMessageW(hwnd, 0x0100, 0x0D, 0)
            user32.PostMessageW(hwnd, 0x0101, 0x0D, 0xC0000001)


def clear_start_up_boxes(pid: int) -> None:
    """Dismiss the ``--nc`` notice until no ``Nuke`` box has been open for 8 seconds.

    The notice can appear after the main window does, and while it is open Nuke ignores a close.
    """
    quiet_since = time.monotonic()
    deadline = quiet_since + 60

    while time.monotonic() < deadline and time.monotonic() - quiet_since < 8:
        if any(title == "Nuke" for _, title in _windows(pid)):
            _press_return_on_notice(pid)
            quiet_since = time.monotonic()

        time.sleep(1)


async def _call_probe(
    instance: registry.InstanceInfo, method: str, params: dict[str, object]
) -> None:
    client = ProbeClient(instance.host, instance.port, instance.token)
    await client.connect()

    try:
        await client.call(method, params, timeout=20)
    finally:
        await client.close()


def quit_nuke(pid: int) -> None:
    """Quit Nuke the scripted way, ``nuke.scriptExit()``, through the probe's ``host_run``.

    (A window close would leave the ``--nc`` notice open.) Nuke may drop the connection as it
    exits, so a connection error here is expected and logged, not a failure.
    """
    instance = next(i for i in registry.list_instances() if i.pid == pid)
    params: dict[str, object] = {
        # This process owns a disposable test script. Avoid the save-changes prompt
        # vetoing shutdown before the probe's exit callbacks can be exercised.
        "command": "python -exec {nuke.root().setModified(False); nuke.scriptExit()}",
        "host": None,
        "kwargs": {},
    }

    try:
        asyncio.run(_call_probe(instance, "host_run", params))
    except (ToolError, OSError, TimeoutError) as exc:
        logger.debug("scriptExit call ended: '%s'", exc)


def _main_window(pid: int) -> int | None:
    for hwnd, title in _windows(pid):
        if " - Nuke" in title:
            return hwnd

    return None


@pytest.fixture
def nuke_exe() -> Path:
    """Return the Nuke executable, or skip when there is none."""
    exe = find_nuke_executable()

    if exe is None:
        pytest.skip(
            "no Nuke found: set QTPY_MCP_NUKE_EXE (or QTPY_MCP_NUKE), install under "
            r"C:\Program Files\Nuke*, or put nuke on PATH"
        )

    return exe


def launch_nuke(
    tmp_path: Path, exe: Path, announce: Callable[[str], None] = lambda _text: None
) -> tuple[subprocess.Popen[bytes], Path, Snapshot]:
    """Start Nuke with the probe installed by a ``menu.py``; ``announce`` hears of it first.

    Sets the registry directory in this process too, so the test can find the probe.
    """
    qt_py_dir = attach._stage_qt_py(tmp_path / "qt_py")

    if qt_py_dir is None:
        pytest.skip("Qt.py is not installed here; the probe cannot start inside Nuke without it")

    plugin_dir = tmp_path / "nuke_path"
    plugin_dir.mkdir()
    marker = tmp_path / "probe.marker"
    (plugin_dir / "menu.py").write_text(
        STARTUP.format(src=str(SRC), qt_py=str(qt_py_dir), marker=str(marker)), encoding="utf-8"
    )
    registry_dir = tmp_path / "registry"
    registry_dir.mkdir()
    os.environ[registry._ENV_DIR] = str(registry_dir)
    env = clean_environment(registry_dir, plugin_dir)
    args = shlex.split(os.environ.get("QTPY_MCP_NUKE_ARGS", "--nukex --nc"), posix=False)
    before = crash_evidence()  # taken before Nuke exists
    announce(f"ABOUT TO LAUNCH {exe} {args} probe_src={SRC} work={tmp_path}")
    proc = subprocess.Popen(
        [str(exe), *args],
        env=env,
        cwd=tmp_path,
        stdout=(tmp_path / "nuke.out").open("wb"),
        stderr=subprocess.STDOUT,
    )
    announce(f"PID={proc.pid}")

    return proc, marker, before


@pytest.fixture
def nuke_process(
    tmp_path: Path, nuke_exe: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[subprocess.Popen[bytes], Path, Snapshot]]:
    """Launch Nuke with the probe for one test."""
    monkeypatch.setenv(registry._ENV_DIR, "")  # restored afterwards; launch_nuke sets the real one
    proc, marker, before = launch_nuke(tmp_path, nuke_exe)

    try:
        yield proc, marker, before
    finally:
        _kill_tree(proc)


def wait_for_main_window(proc: subprocess.Popen[bytes]) -> int:
    """Wait until the Nuke process shows its main window."""
    deadline = time.monotonic() + WINDOW_TIMEOUT

    while time.monotonic() < deadline:
        if proc.poll() is not None:
            pytest.skip(
                f"Nuke exited with {proc.returncode} before showing a window; "
                "its licence mode is probably not usable here (see QTPY_MCP_NUKE_ARGS)"
            )

        _press_return_on_notice(proc.pid)
        hwnd = _main_window(proc.pid)

        if hwnd is not None:
            return hwnd

        time.sleep(1)

    pytest.fail(f"Nuke showed no main window within {WINDOW_TIMEOUT}s")


@pytest.mark.timeout(WINDOW_TIMEOUT + EXIT_TIMEOUT + 120)
def test_nuke_exits_cleanly_with_probe(
    nuke_process: tuple[subprocess.Popen[bytes], Path, Snapshot],
) -> None:
    """Nuke exits without crashing while the probe is loaded."""
    exercise_exit(*nuke_process)


def exercise_exit(proc: subprocess.Popen[bytes], marker: Path, crashes_before: Snapshot) -> None:
    """Quit the running Nuke through ``nuke.scriptExit()`` and check it ends cleanly."""
    feedback_before = process_ids(CRASH_FEEDBACK)

    wait_for_main_window(proc)
    deadline = time.monotonic() + 60

    while not marker.exists() and time.monotonic() < deadline:
        _press_return_on_notice(proc.pid)
        time.sleep(1)

    assert marker.exists(), "the start-up script never ran inside Nuke"
    assert "installed" == marker.read_text(encoding="utf-8"), (
        f"the probe did not install: {marker.read_text(encoding='utf-8')}"
    )
    assert any(i.pid == proc.pid for i in registry.list_instances()), "probe never registered"
    clear_start_up_boxes(proc.pid)

    quit_nuke(proc.pid)

    spawned: set[int] = set()
    deadline = time.monotonic() + EXIT_TIMEOUT

    while proc.poll() is None and time.monotonic() < deadline:
        spawned |= process_ids(CRASH_FEEDBACK) - feedback_before
        time.sleep(0.5)

    spawned |= process_ids(CRASH_FEEDBACK) - feedback_before
    settle = time.monotonic() + 4  # a crash reporter starts and writes slightly after the exit

    while time.monotonic() < settle:
        spawned |= process_ids(CRASH_FEEDBACK) - feedback_before
        time.sleep(0.5)

    try:
        _check_exit(proc, spawned, crashes_before)
    finally:
        for pid in spawned:  # only the crash helpers this run started
            subprocess.run(["taskkill", "/PID", str(pid), "/F"], check=False, capture_output=True)


def _check_exit(proc: subprocess.Popen[bytes], spawned: set[int], crashes_before: Snapshot) -> None:
    if proc.poll() is None:
        titles = [title for _, title in _windows(proc.pid)]
        _kill_tree(proc)
        pytest.fail(
            f"Nuke did not exit within {EXIT_TIMEOUT}s of being asked to close; windows: {titles}"
        )

    assert 0 == proc.returncode, f"Nuke exit code {proc.returncode:#x}"
    assert not spawned, f"{CRASH_FEEDBACK} was started (PIDs {sorted(spawned)})"
    after = crash_evidence()
    changed = sorted(k for k in after if crashes_before.get(k) != after[k])
    assert not changed, f"Nuke wrote or changed crash files under sentry-db: {changed}"
