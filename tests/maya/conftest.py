r"""Opt-in suite that drives a real Maya through the real MCP server.

Run it with ``QTPY_MCP_MAYA`` set to the Maya install directory, for example::

    QTPY_MCP_MAYA="C:\Program Files\Autodesk\Maya2027" pytest tests/maya -m maya

It is skipped when the variable is unset (and in CI). Maya is launched the way an artist would
have it: no ``PYTHONPATH``, no user site-packages, no qtpy-mcp, no ``userSetup`` script and a
throw-away ``MAYA_APP_DIR`` (so the artist's own preferences are never read or written). The
probe is injected afterwards through ``qt_attach``, so a passing run proves the probe works in a
Maya that has never heard of qtpy-mcp.

Maya is mostly Qt (the main window, every editor, the channel box, the outliner and the
Script Editor are widgets), so this suite is the widest of the DCC suites: it exercises every
tool against Maya's own UI and against QML run inside Maya.
"""

from __future__ import annotations

import base64
import ctypes
import json
import logging
import os
import re
import subprocess
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from qtpy_mcp import registry
from qtpy_mcp.server import mcp_server
from qtpy_mcp.server.instances import InstanceManager
from tests.real.conftest import Harness, text_of

logger = logging.getLogger(__name__)

ENV_VAR = "QTPY_MCP_MAYA"
# Development shortcut: ``<pid>:<registry dir>`` of a Maya this suite should reuse instead of
# launching its own (a launch takes minutes). That Maya is never stopped by the suite.
REUSE_VAR = "QTPY_MCP_MAYA_REUSE"
ATTACH_TIMEOUT = 300.0
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "maya"
# Variables that would let Maya see qtpy-mcp, Qt choices or a developer's setup.
_SCRUBBED_PREFIXES = ("PYTHON", "QT_", "QML", "QTPY_MCP_", "MAYA_")


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if "tests/maya" in item.nodeid.replace("\\", "/"):
            item.add_marker(pytest.mark.maya)
            if not os.environ.get(ENV_VAR):
                item.add_marker(pytest.mark.skip(reason=f"set {ENV_VAR} to the Maya install dir"))


def maya_executable() -> Path:
    exe = Path(os.environ[ENV_VAR]) / "bin" / "maya.exe"
    assert exe.is_file(), f"no maya.exe at {exe}"
    return exe


def clean_environment(registry_dir: Path, app_dir: Path) -> dict[str, str]:
    """A production-like environment: nothing that mentions qtpy-mcp reaches Maya."""
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith(_SCRUBBED_PREFIXES)
    }
    env["PYTHONNOUSERSITE"] = "1"
    env["MAYA_APP_DIR"] = str(app_dir)
    env[registry._ENV_DIR] = str(registry_dir)
    return env


class MayaApp:
    """A running Maya plus a way to call MCP tools addressed to it."""

    def __init__(
        self, harness: Harness, proc: subprocess.Popen[bytes], diagnostics: Path | None = None
    ) -> None:
        self.harness = harness
        self.proc = proc
        self.pid = proc.pid
        self.diagnostics = diagnostics

    def call(self, tool: str, **args: Any) -> Any:
        result = self.harness.drive(tool, {**args, "instance": self.pid})
        if result.is_error and self.proc.poll() is not None:
            logger.error(
                "Maya PID %s exited with %s during %s; diagnostics at %s",
                self.pid,
                self.proc.returncode,
                tool,
                self.diagnostics,
            )
        return result

    def text(self, tool: str, **args: Any) -> str:
        result = self.call(tool, **args)
        assert not result.is_error, f"{tool} failed: {text_of(result)}"
        return text_of(result)

    def ref(self, **query: Any) -> str:
        """Ref of the single widget ``qt_find_widget`` finds for ``query``."""
        out = self.text("qt_find_widget", visible_only=False, **query)
        match = re.search(r"\[ref=([^\]]+)\]", out)
        assert match, f"nothing found for {query}: {out}"
        return match.group(1)

    def visible_ref(self, **query: Any) -> str:
        out = self.text("qt_find_widget", visible_only=True, **query)
        match = re.search(r"\[ref=([^\]]+)\]", out)
        assert match, f"nothing visible for {query}: {out}"
        return match.group(1)

    def mel(self, command: str) -> str:
        """Run MEL in Maya through ``qt_host`` and return its output."""
        out = self.text("qt_host", action="run", command=command)
        return str(json.loads(out)["output"])

    def py(self, expression: str) -> str:
        """Evaluate a Python expression in Maya (MEL ``python()``) and return it as a string."""
        encoded = base64.b64encode(expression.encode()).decode()
        code = (
            "str(eval(__import__('base64').b64decode('"
            + encoded
            + "').decode(), __import__('__main__').__dict__))"
        )
        return self.mel('python("' + code + '")')

    def py_exec(self, statements: str) -> None:
        """Run Python statements in Maya's ``__main__`` (so later calls see the names)."""
        encoded = base64.b64encode(statements.encode()).decode()
        code = (
            "exec(__import__('base64').b64decode('"
            + encoded
            + "').decode(), __import__('__main__').__dict__)"
        )
        self.mel('python("' + code + '")')

    def run_script(self, path: Path, **variables: str) -> None:
        """Run a Python file inside Maya with the given string variables set first."""
        assigns = "".join(f"{key}={value!r}\n" for key, value in variables.items())
        source = path.read_text(encoding="utf-8")
        self.py_exec(assigns + source)

    def alive(self) -> bool:
        return self.proc.poll() is None

    def stop(self) -> None:
        """Close this Maya and the helper processes it started (and nothing else)."""
        if self.proc.poll() is None:
            subprocess.run(
                ["taskkill", "/PID", str(self.pid), "/T", "/F"],
                check=False,
                capture_output=True,
            )
            try:
                self.proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=15)


class _ReusedProcess:
    """Just enough of ``subprocess.Popen`` for a Maya somebody else started."""

    def __init__(self, pid: int) -> None:
        self.pid = pid
        self.returncode: int | None = None

    def poll(self) -> int | None:
        listing = subprocess.run(
            ["tasklist", "/FI", f"PID eq {self.pid}", "/NH"],
            check=False,
            capture_output=True,
            text=True,
        ).stdout
        return None if str(self.pid) in listing else 0

    def wait(self, timeout: float | None = None) -> int:
        return 0

    def kill(self) -> None:
        return None


def _reused() -> tuple[int, Path] | None:
    raw = os.environ.get(REUSE_VAR)
    if not raw:
        return None
    pid, _, directory = raw.partition(":")
    return int(pid), Path(directory)


@pytest.fixture(scope="session")
def _registry_dir(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    reused = _reused()
    reg = reused[1] if reused else tmp_path_factory.mktemp("registry")
    old = os.environ.get(registry._ENV_DIR)
    os.environ[registry._ENV_DIR] = str(reg)
    yield reg
    if old is None:
        os.environ.pop(registry._ENV_DIR, None)
    else:
        os.environ[registry._ENV_DIR] = old


@pytest.fixture(scope="session")
def harness(_registry_dir: Path) -> Iterator[Harness]:
    from qtpy_mcp.server import capabilities

    capabilities.apply(capabilities.CapabilitiesConfig(groups=capabilities._ALL_BUT_EVAL))
    mcp_server.instance_manager = InstanceManager()
    h = Harness()
    yield h
    h.close()


@pytest.fixture(scope="session")
def untouched_maya(
    harness: Harness, _registry_dir: Path, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[MayaApp]:
    """Maya started with nothing from qtpy-mcp, before any attach."""
    reused = _reused()
    if reused is not None:
        yield MayaApp(harness, _ReusedProcess(reused[0]))
        return
    diagnostics = tmp_path_factory.mktemp("maya-host")
    app_dir = tmp_path_factory.mktemp("maya-app-dir")
    logger.info("Maya host diagnostics at %s", diagnostics)
    with (
        (diagnostics / "stdout.txt").open("wb") as stdout,
        (diagnostics / "stderr.txt").open("wb") as stderr,
    ):
        proc = subprocess.Popen(
            [str(maya_executable())],
            env=clean_environment(_registry_dir, app_dir),
            stdout=stdout,
            stderr=stderr,
        )
        app = MayaApp(harness, proc, diagnostics)
        try:
            yield app
        finally:
            app.stop()


def _windows(pid: int) -> list[tuple[int, str]]:
    """``(hwnd, title)`` of the visible top-level windows owned by ``pid``."""
    user32 = ctypes.windll.user32  # type: ignore[attr-defined,unused-ignore]
    found: list[tuple[int, str]] = []
    callback_type = ctypes.WINFUNCTYPE(  # type: ignore[attr-defined,unused-ignore]
        ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p
    )

    def visit(hwnd: int, _lparam: int) -> bool:
        owner = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(hwnd):
            buffer = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(hwnd, buffer, 512)
            found.append((hwnd, buffer.value))
        return True

    user32.EnumWindows(callback_type(visit), 0)
    return found


def window_titles(pid: int) -> list[str]:
    return [title for _, title in _windows(pid) if title]


def wait_for_window(app: MayaApp, pattern: str) -> None:
    """Block until Maya shows a window whose title matches ``pattern``."""
    deadline = time.monotonic() + ATTACH_TIMEOUT
    while time.monotonic() < deadline:
        assert app.alive(), "Maya exited during start-up"
        if any(re.search(pattern, title, re.IGNORECASE) for title in window_titles(app.pid)):
            return
        time.sleep(1)
    pytest.fail(
        f"Maya showed no window like {pattern!r} in {ATTACH_TIMEOUT}s: {window_titles(app.pid)}"
    )


def wait_for_start_up_end(app: MayaApp) -> None:
    """Block until Maya's splash screen is gone: its Home screen or main window exists.

    The splash screen is titled ``Maya-2027`` like the Home window, so titles cannot tell them
    apart; the probe's own window list can (it names ``MayaAppHomeWindow`` and ``MayaWindow``).
    """
    deadline = time.monotonic() + ATTACH_TIMEOUT
    while time.monotonic() < deadline:
        assert app.alive(), "Maya exited during start-up"
        listing = app.call("qt_list_windows")
        if not listing.is_error and re.search(r"MayaAppHomeWindow|MayaWindow", text_of(listing)):
            time.sleep(3)
            return
        time.sleep(2)
    pytest.fail("Maya never finished start-up")


def attach_when_ready(app: MayaApp) -> str:
    """Call ``qt_attach`` once Maya shows its first window; returns the tool's answer.

    A fresh Maya profile first shows only its Home screen (a window titled ``Maya-2027``);
    the main window stays hidden until that is dismissed, so that is the earliest moment.
    """
    wait_for_window(app, r"Maya")
    time.sleep(15)  # let start-up scripts settle
    deadline = time.monotonic() + ATTACH_TIMEOUT
    last = ""
    while time.monotonic() < deadline:
        assert app.alive(), "Maya exited before the probe attached"
        result = app.harness.drive("qt_attach", {"pid": app.pid, "timeout": 30})
        last = text_of(result)
        if not result.is_error:
            return last
        logger.debug("qt_attach not yet: %s", last)
        time.sleep(3)
    pytest.fail(f"qt_attach never succeeded within {ATTACH_TIMEOUT}s; last answer:\n{last}")


def close_start_up_boxes(app: MayaApp) -> None:
    """Accept any message box still open once attached (an open modal swallows clicks)."""
    for _ in range(10):
        found = app.call("qt_find_widget", class_name="QMessageBox", visible_only=True)
        if found.is_error or "Found" not in text_of(found):
            return
        app.call("qt_dialog", action="accept")
        time.sleep(1)
    logger.debug("a message box was still open after ten tries")


@pytest.fixture(scope="session")
def maya(untouched_maya: MayaApp) -> MayaApp:
    """The same Maya with the probe attached, its main window up and no start-up box."""
    attach_when_ready(untouched_maya)
    wait_for_start_up_end(untouched_maya)
    untouched_maya.mel("appHome -e -v off")  # a fresh profile's Home screen hides the main window
    wait_for_window(untouched_maya, r"Autodesk Maya")
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if any(i.pid == untouched_maya.pid for i in registry.list_instances()):
            close_start_up_boxes(untouched_maya)
            # Maya's stdout has no file descriptor, so give faulthandler a file of its own.
            fault_log = (
                untouched_maya.diagnostics or Path(tempfile.gettempdir())
            ) / "maya-faulthandler.txt"
            untouched_maya.py_exec(
                "import faulthandler, __main__; "
                f"__main__._qtmcp_fault = open({fault_log.as_posix()!r}, 'w'); "
                "faulthandler.enable(__main__._qtmcp_fault, all_threads=True)"
            )
            return untouched_maya
        time.sleep(1)
    pytest.fail("the attached probe never registered")


# Fixtures of the QML-in-Maya suite (``tests/maya/test_qml_*.py``).
from tests.maya.qml_support import demo, qml_demo, qml_imports  # noqa: F401
