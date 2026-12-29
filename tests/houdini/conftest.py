r"""Opt-in suite that drives a real Houdini Apprentice through the real MCP server.

Run it with ``QTPY_MCP_HOUDINI`` set to the Houdini install directory, for example::

    QTPY_MCP_HOUDINI="C:\Program Files\Side Effects Software\Houdini 20.5.654" pytest tests/houdini

It is skipped when the variable is unset (and in CI). Houdini is launched the way a
production artist would have it: no ``PYTHONPATH``, no user site-packages, no qtpy-mcp and no
startup script. The probe is injected afterwards through the ``qt_attach`` tool, so a passing
run proves the probe works in a Houdini that has never heard of qtpy-mcp.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from mcp.types import CallToolResult

from qtpy_mcp import registry
from qtpy_mcp.server import mcp_server
from qtpy_mcp.server.instances import InstanceManager
from tests.real.conftest import Harness, text_of

ENV_VAR = "QTPY_MCP_HOUDINI"
ATTACH_TIMEOUT = 180.0
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "houdini"
# Variables that would let Houdini see qtpy-mcp, Qt choices or a developer's setup.
_SCRUBBED_PREFIXES = ("PYTHON", "QT_", "QTPY_MCP_", "HOUDINI_", "HFS", "HH", "H1_")


class HoudiniApp:
    """A running Houdini plus a way to call MCP tools addressed to it."""

    def __init__(self, harness: Harness, proc: subprocess.Popen[bytes]) -> None:
        """Store the collaborators and initial state."""
        self.harness = harness
        self.proc = proc
        self.pid = proc.pid

    def call(self, tool: str, **args: object) -> CallToolResult:
        """Call an MCP tool addressed to this app."""
        return self.harness.drive(tool, {**args, "instance": self.pid})

    def text(self, tool: str, **args: object) -> str:
        """Call a tool, assert it succeeded and return its text."""
        result = self.call(tool, **args)
        assert not result.is_error, f"{tool} failed: {text_of(result)}"

        return text_of(result)

    def ref(self, **query: object) -> str:
        """Ref of the single widget ``qt_find_widget`` finds for ``query``."""
        out = self.text("qt_find_widget", visible_only=False, **query)
        match = re.search(r"\[ref=([^\]]+)\]", out)
        assert match, f"nothing found for {query}: {out}"

        return match.group(1)

    def hscript(self, command: str) -> str:
        """Run an hscript command in Houdini through ``qt_host`` and return its output."""
        out = self.text("qt_host", action="run", command=command)
        reply = json.loads(out)
        assert not reply["error"], f"hscript {command!r} failed: {reply['error']}"

        return str(reply["output"])

    # Looking the value up is part of this helper's job.
    def run_script(self, path: Path) -> None:  # colint: ignore[API-002]
        """Run a Python file inside Houdini (hscript ``python <file>``)."""
        self.hscript(f"python {path.as_posix()}")

    def parm(self, path: str) -> float:
        """Current value of a Houdini parameter such as ``/obj/qml_demo/tx``."""
        return float(self.hscript(f'echo `ch("{path}")`').strip())

    def children(self, network: str = "/obj") -> list[str]:
        """List the child nodes of a Houdini network."""
        return self.hscript(f"opls {network}").split()

    def alive(self) -> bool:
        """Return whether the process is still running."""
        return self.proc.poll() is None

    def stop(self) -> None:
        """Terminate the process, killing it if it does not exit."""
        self.proc.terminate()

        try:
            self.proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=15)


class QmlPanel:
    """The QML app docked in Houdini, addressed by QML ``objectName``."""

    def __init__(self, app: HoudiniApp) -> None:
        """Store the collaborators and initial state."""
        self.app = app

    def ref(self, object_name: str, wait_seconds: float = 3.0) -> str:
        """Ref of a QML item; QML creates items asynchronously (popups, delegates), so retry."""
        deadline = time.monotonic() + wait_seconds

        while True:
            out = self.app.text("qt_find_widget", visible_only=False, object_name=object_name)
            match = re.search(r"\[ref=([^\]]+)\]", out)

            if match:
                return match.group(1)

            if time.monotonic() >= deadline:
                popup = text_of(self.app.call("qt_active_popup"))
                everything = "\n".join(
                    text_of(self.app.call("qt_find_widget", visible_only=False, **query))
                    for query in (
                        {"class_name": "QQuickPopupItem"},
                        {"text": "Verbose"},
                        {"object_name": "optionsPopup"},
                        {"object_name": "closeOptions"},
                    )
                )
                dump = Path(tempfile.mkdtemp()) / "popup.txt"
                self.app.hscript(f"setenv QTPY_OUT = {dump.as_posix()}")
                self.app.run_script(FIXTURES / "scripts" / "dump_popup.py")
                qml_state = text_of(
                    self.app.call(
                        "qt_invoke_slot",
                        ref=self.ref_unchecked("demoRoot"),
                        method_name="popupState",
                    )
                )
                report = "\n".join(
                    [
                        f"no QML item named {object_name!r}: {out}",
                        f"QML's own view of the popup: {qml_state}",
                        f"active popup: {popup}",
                        f"all items: {everything[:3000]}",
                        f"popup children seen by PySide2 directly:\n{dump.read_text('utf-8')}",
                    ]
                )
                pytest.fail(report)

            time.sleep(0.2)

    def ref_unchecked(self, object_name: str) -> str:
        """Ref of an item that must exist (no retry, no failure report)."""
        out = self.app.text("qt_find_widget", visible_only=False, object_name=object_name)
        match = re.search(r"\[ref=([^\]]+)\]", out)
        assert match, out

        return match.group(1)

    def call(self, tool: str, **args: object) -> CallToolResult:
        """Call an MCP tool addressed to this app."""
        return self.app.call(tool, **args)

    def text(self, tool: str, **args: object) -> str:
        """Call a tool, assert it succeeded and return its text."""
        return self.app.text(tool, **args)

    def label(self, object_name: str) -> str:
        """The text of a QML label, read through ``qt_get_text``."""
        out = self.app.text("qt_get_text", ref=self.ref(object_name))

        return out.split("\n", 2)[-1].strip()

    def show_page(self, tab_name: str) -> None:
        """Click a tab and wait until its page is the current one.

        Houdini redraws continuously, so its event loop never goes idle; wait on a value.
        """
        self.app.text("qt_click", ref=self.ref(tab_name))
        self.app.text(
            "qt_expect",
            ref=self.ref(tab_name),
            kind="property",
            property_name="checked",
            expected=True,
            timeout_ms=3000,
        )


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Mark this folder's tests and skip them when not enabled."""
    for item in items:
        if "tests/houdini" in item.nodeid.replace("\\", "/"):
            item.add_marker(pytest.mark.houdini)

            if not os.environ.get(ENV_VAR):
                item.add_marker(
                    pytest.mark.skip(reason=f"set {ENV_VAR} to the Houdini install dir")
                )


def houdini_root() -> Path:
    """Return the Houdini install folder named by the environment."""
    root = Path(os.environ[ENV_VAR])
    assert (root / "bin" / "happrentice.exe").exists(), f"no happrentice.exe under {root}"

    return root


def make_pipeline(root: Path) -> Path:
    """A site-pipeline folder holding the customer's QML app, as Houdini would find it."""
    for name in ("qml", "python_panels"):
        shutil.copytree(FIXTURES / name, root / name)

    return root


def clean_environment(
    prefs: Path, registry_dir: Path, pipeline: Path | None = None
) -> dict[str, str]:
    """A production-like environment: nothing that mentions qtpy-mcp reaches Houdini.

    ``pipeline`` is added to ``HOUDINI_PATH``, Houdini's own way to load site panels.
    """
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith(_SCRUBBED_PREFIXES)
    }
    env["PYTHONNOUSERSITE"] = "1"
    env["HOUDINI_USER_PREF_DIR"] = str(prefs)
    # Only the registry location is shared, so this test run never sees other apps.
    env[registry._ENV_DIR] = str(registry_dir)

    if pipeline:
        env["HOUDINI_PATH"] = f"{pipeline};&"

    return env


@pytest.fixture(scope="session")
def _registry_dir(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    reg = tmp_path_factory.mktemp("registry")
    old = os.environ.get(registry._ENV_DIR)
    os.environ[registry._ENV_DIR] = str(reg)

    yield reg

    if old is None:
        os.environ.pop(registry._ENV_DIR, None)
    else:
        os.environ[registry._ENV_DIR] = old


@pytest.fixture(scope="session")
def harness(_registry_dir: Path) -> Iterator[Harness]:
    """Provide a harness connected to a fresh instance manager."""
    mcp_server.instance_manager = InstanceManager()
    h = Harness()

    yield h
    h.close()


@pytest.fixture(scope="session")
def untouched_houdini(
    harness: Harness, _registry_dir: Path, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[HoudiniApp]:
    """Houdini started with nothing from qtpy-mcp, before any attach."""
    prefs = tmp_path_factory.mktemp("houdini-prefs")
    pipeline = make_pipeline(tmp_path_factory.mktemp("pipeline") / "site")
    proc = subprocess.Popen(
        [str(houdini_root() / "bin" / "happrentice.exe")],
        env=clean_environment(prefs, _registry_dir, pipeline),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    app = HoudiniApp(harness, proc)

    yield app

    if app.proc.poll() is None:
        app.stop()


def main_window_title(pid: int) -> str:
    """Title of the visible top-level window owned by ``pid`` ('' when it has none yet)."""
    user32 = ctypes.windll.user32  # type: ignore[attr-defined,unused-ignore]
    found: list[str] = []
    callback_type = ctypes.WINFUNCTYPE(  # type: ignore[attr-defined,unused-ignore]
        ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p
    )

    def visit(hwnd: int, _lparam: int) -> bool:
        owner = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))

        if owner.value == pid and user32.IsWindowVisible(hwnd):
            buffer = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(hwnd, buffer, 512)

            if "Houdini" in buffer.value:
                found.append(buffer.value)

        return True

    user32.EnumWindows(callback_type(visit), 0)

    return found[0] if found else ""


def wait_for_main_window(app: HoudiniApp) -> None:
    """Block until Houdini shows its main window; attaching earlier can crash Frida."""
    deadline = time.monotonic() + ATTACH_TIMEOUT

    while time.monotonic() < deadline:
        assert app.alive(), "Houdini exited during start-up"

        if main_window_title(app.pid):
            time.sleep(5)  # let start-up scripts and the first layout settle

            return

        time.sleep(1)

    pytest.fail(f"Houdini showed no main window within {ATTACH_TIMEOUT}s")


def attach_when_ready(app: HoudiniApp) -> str:
    """Call ``qt_attach`` once Houdini has a main window; returns the tool's answer."""
    wait_for_main_window(app)
    deadline = time.monotonic() + ATTACH_TIMEOUT
    last = ""

    while time.monotonic() < deadline:
        assert app.alive(), "Houdini exited before the probe attached"
        result = app.harness.drive("qt_attach", {"pid": app.pid, "timeout": 20})
        last = text_of(result)

        if not result.is_error:
            return last

        time.sleep(3)

    pytest.fail(f"qt_attach never succeeded within {ATTACH_TIMEOUT}s; last answer:\n{last}")


@pytest.fixture(scope="session")
def houdini(untouched_houdini: HoudiniApp) -> HoudiniApp:
    """The same Houdini with the probe attached and its main window up."""
    attach_when_ready(untouched_houdini)
    deadline = time.monotonic() + 60

    while time.monotonic() < deadline:
        if any(i.pid == untouched_houdini.pid for i in registry.list_instances()):
            return untouched_houdini

        time.sleep(1)

    pytest.fail("the attached probe never registered")


@pytest.fixture(scope="session")
def qml_panel(houdini: HoudiniApp) -> QmlPanel:
    """The QML demo app, docked into Houdini's layout, with its scene node created."""
    houdini.run_script(FIXTURES / "scripts" / "dock_panel.py")
    deadline = time.monotonic() + 60

    while time.monotonic() < deadline:
        result = houdini.call("qt_find_widget", object_name="nameField", visible_only=False)

        if not result.is_error and "TextField" in text_of(result):
            return QmlPanel(houdini)

        time.sleep(1)

    pytest.fail("the docked QML panel never appeared")


def _close_options_popup(qml_panel: QmlPanel) -> HoudiniApp:
    """Close the options popup if a failed test left it open; return the app."""
    app = qml_panel.app
    popup = text_of(app.call("qt_active_popup"))

    if "optionsPopup" in popup:
        # Not a click: a failed test can leave the modal's content unreachable.
        app.text("qt_invoke_slot", ref=qml_panel.ref("demoRoot"), method_name="closeAllPopups")
        deadline = time.monotonic() + 3

        while (
            "optionsPopup" in text_of(app.call("qt_active_popup")) and time.monotonic() < deadline
        ):
            time.sleep(0.2)

    return app


def _reset_panel(qml_panel: QmlPanel) -> HoudiniApp:
    """Close popups, reset the controls tab and delete nodes the last test made."""
    app = _close_options_popup(qml_panel)

    app.text("qt_click", ref=qml_panel.ref("tabControls"))
    app.text("qt_set_property", ref=qml_panel.ref("nameField"), property_name="text", value="")
    app.text(
        "qt_set_property", ref=qml_panel.ref("enabledCheck"), property_name="checked", value=True
    )

    for name in app.children():
        if name != "qml_demo":
            app.hscript(f"oprm /obj/{name}")

    return app


@pytest.fixture
def panel(qml_panel: QmlPanel) -> QmlPanel:
    """The QML panel in a known state: Controls page, no popup, empty name, tx = 0."""
    app = _reset_panel(qml_panel)

    app.hscript("opparm /obj/qml_demo tx 0")
    deadline = time.monotonic() + 5

    while qml_panel.label("amountLabel") != "0" and time.monotonic() < deadline:
        time.sleep(0.2)

    return qml_panel
