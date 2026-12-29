r"""Opt-in suite that drives a real Nuke through the real MCP server.

Run it with ``QTPY_MCP_NUKE`` set to the Nuke install directory, for example::

    QTPY_MCP_NUKE="C:\Program Files\Nuke17.1v3" pytest tests/nuke

It is skipped when the variable is unset (and in CI). Nuke is launched the way a compositor
would have it: no ``PYTHONPATH``, no user site-packages, no qtpy-mcp and no start-up script. The
probe is injected afterwards through the ``qt_attach`` tool, so a passing run proves the probe
works in a Nuke that has never heard of qtpy-mcp.

Nothing here is tied to one Nuke version: the executable is found by pattern, the window title
is matched on ``Nuke``, and the Qt binding is whatever the Nuke ships (PySide2 or PySide6).
"""

from __future__ import annotations

import ctypes
import json
import logging
import os
import re
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from mcp.types import CallToolResult

from qtpy_mcp import registry
from qtpy_mcp.server import mcp_server
from qtpy_mcp.server.instances import InstanceManager
from tests.nuke.qml_modules import qml_import_path
from tests.real.conftest import Harness, text_of

logger = logging.getLogger(__name__)

ENV_VAR = "QTPY_MCP_NUKE"
ATTACH_TIMEOUT = 240.0
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "nuke"
# Variables that would let Nuke see qtpy-mcp, Qt choices or a developer's setup.
_SCRUBBED_PREFIXES = ("PYTHON", "QT_", "QTPY_MCP_", "NUKE_", "FOUNDRY_", "HIERO_")


# ----------------------------------------------------------------------------------------- QML

# Every demo runs under both ways a Nuke tool opens QML: a QQuickWidget and a QQuickView window.
VARIANTS = [
    ("demo_controls", "widget"),
    ("demo_controls", "view"),
    ("demo_plain", "widget"),
    ("demo_plain", "view"),
]
SCENE_NODES = ("qml_demo", "Viewer1")


class NukeApp:
    """A running Nuke plus a way to call MCP tools addressed to it."""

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

    def tcl(self, command: str) -> str:
        """Run a Tcl command in Nuke through ``qt_host`` and return its output."""
        out = self.text("qt_host", action="run", command=command)

        return str(json.loads(out)["output"])

    def py(self, expression: str) -> str:
        """Evaluate a Python expression in Nuke (Nuke's Tcl ``python`` command) as a string."""
        return self.tcl("python {" + expression + "}")

    def py_exec(self, statements: str) -> None:
        """Run Python statements in Nuke (Nuke's Tcl ``python -exec``). Braces must balance."""
        self.tcl("python -exec {" + statements + "}")

    # Looking the value up is part of this helper's job.
    def run_script(self, path: Path, **variables: str) -> None:  # colint: ignore[API-002]
        """Run a Python file inside Nuke with the given string variables set first."""
        assigns = "".join(f"{key}={value!r}; " for key, value in variables.items())
        file = path.as_posix()
        self.tcl(
            "python -exec {"
            + assigns
            + f"exec(compile(open({file!r}).read(), {file!r}, 'exec'))"
            + "}"
        )

    def alive(self) -> bool:
        """Return whether the process is still running."""
        return self.proc.poll() is None

    def stop(self) -> None:
        """Close this Nuke and the helper processes it started (and nothing else)."""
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


class QmlDemo:
    """The QML demo open in Nuke, addressed by QML ``objectName``."""

    def __init__(self, app: NukeApp, qml: str, hosting: str) -> None:
        """Store the collaborators and initial state."""
        self.app = app
        self.qml = qml
        self.hosting = hosting

    @property
    def is_controls(self) -> bool:
        """Return whether this is the controls demo."""
        return self.qml == "demo_controls"

    def ref(self, object_name: str, wait_seconds: float = 3.0) -> str:
        """Ref of a QML item; QML creates items asynchronously (popups, delegates), so retry."""
        deadline = time.monotonic() + wait_seconds

        while True:
            out = self.app.text("qt_find_widget", visible_only=False, object_name=object_name)
            match = re.search(r"\[ref=([^\]]+)\]", out)

            if match:
                return match.group(1)

            if time.monotonic() >= deadline:
                pytest.fail(
                    f"no QML item named {object_name!r} in {self.qml} ({self.hosting}): {out}"
                )

            time.sleep(0.2)

    def has(self, object_name: str) -> bool:
        """Whether an item with this objectName exists right now (no waiting)."""
        result = self.app.call("qt_find_widget", visible_only=False, object_name=object_name)

        return not result.is_error and "Found" in text_of(result)

    def call(self, tool: str, **args: object) -> CallToolResult:
        """Call an MCP tool addressed to this app."""
        return self.app.call(tool, **args)

    def text(self, tool: str, **args: object) -> str:
        """Call a tool, assert it succeeded and return its text."""
        return self.app.text(tool, **args)

    def label(self, object_name: str) -> str:
        """The text of a QML label or field, read through ``qt_get_text``."""
        out = self.app.text("qt_get_text", ref=self.ref(object_name))

        return out.split("\n", 2)[-1].strip()

    def show_page(self, tab_name: str) -> None:
        """Click a tab and wait until its page is the current one."""
        index = {"tabControls": 0, "tabNodes": 1, "tabLog": 2}[tab_name]
        self.app.text("qt_click", ref=self.ref(tab_name))

        if self.is_controls:
            self.app.text(
                "qt_expect", ref=self.ref(tab_name), kind="property",
                property_name="checked", expected=True, timeout_ms=3000,
            )  # fmt: skip
        else:
            self.app.text(
                "qt_expect", ref=self.ref("tabs"), kind="property",
                property_name="currentIndex", expected=index, timeout_ms=3000,
            )  # fmt: skip


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Mark this folder's tests and skip them when not enabled."""
    for item in items:
        if "tests/nuke" in item.nodeid.replace("\\", "/"):
            item.add_marker(pytest.mark.nuke)

            if not os.environ.get(ENV_VAR):
                item.add_marker(pytest.mark.skip(reason=f"set {ENV_VAR} to the Nuke install dir"))


def nuke_executable() -> Path:
    """The Nuke GUI executable of the install, whatever its version (``Nuke17.1.exe``...)."""
    root = Path(os.environ[ENV_VAR])
    candidates = sorted(root.glob("Nuke[0-9]*.exe"))
    assert candidates, f"no Nuke<version>.exe under {root}"

    return candidates[-1]


def clean_environment(registry_dir: Path, nuke_path: Path | None = None) -> dict[str, str]:
    """A production-like environment: nothing that mentions qtpy-mcp reaches Nuke.

    ``nuke_path`` is added as ``NUKE_PATH``, Nuke's own way to load site menus and panels.
    """
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith(_SCRUBBED_PREFIXES)
    }
    env["PYTHONNOUSERSITE"] = "1"
    # Only the registry location is shared, so this test run never sees other apps.
    env[registry._ENV_DIR] = str(registry_dir)

    if nuke_path:
        env["NUKE_PATH"] = str(nuke_path)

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
    # NOTE: Qt is optional; this module must load without it.
    from qtpy_mcp.server import capabilities

    # Session fixtures (``qml_imports``) call tools before the per-test autouse fixture runs.
    capabilities.apply(capabilities.CapabilitiesConfig(groups=capabilities._ALL_BUT_EVAL))
    mcp_server.instance_manager = InstanceManager()
    h = Harness()

    yield h
    h.close()


@pytest.fixture(scope="session")
def untouched_nuke(harness: Harness, _registry_dir: Path) -> Iterator[NukeApp]:
    """Nuke started with nothing from qtpy-mcp, before any attach."""
    proc = subprocess.Popen(
        [str(nuke_executable()), "--nukex", "--nc"],  # --nc skips the licensing screen
        env=clean_environment(_registry_dir),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    app = NukeApp(harness, proc)

    yield app

    if app.proc.poll() is None:
        app.stop()


def window_titles(pid: int) -> list[str]:
    """Titles of the visible top-level windows owned by ``pid``."""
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

            if buffer.value:
                found.append(buffer.value)

        return True

    user32.EnumWindows(callback_type(visit), 0)

    return found


def wait_for_main_window(app: NukeApp) -> None:
    """Block until Nuke shows its main window; attaching earlier can crash Frida."""
    deadline = time.monotonic() + ATTACH_TIMEOUT

    while time.monotonic() < deadline:
        assert app.alive(), "Nuke exited during start-up"

        if any(re.search(r" - Nuke", title) for title in window_titles(app.pid)):
            time.sleep(8)  # let start-up scripts and the first layout settle

            return

        time.sleep(1)

    pytest.fail(f"Nuke showed no main window within {ATTACH_TIMEOUT}s: {window_titles(app.pid)}")


def attach_when_ready(app: NukeApp) -> str:
    """Call ``qt_attach`` once Nuke has a main window; returns the tool's answer."""
    wait_for_main_window(app)
    deadline = time.monotonic() + ATTACH_TIMEOUT
    last = ""

    while time.monotonic() < deadline:
        assert app.alive(), "Nuke exited before the probe attached"
        result = app.harness.drive("qt_attach", {"pid": app.pid, "timeout": 30})
        last = text_of(result)

        if not result.is_error:
            return last

        logger.debug("qt_attach not yet: '%s'", last)
        time.sleep(3)

    pytest.fail(f"qt_attach never succeeded within {ATTACH_TIMEOUT}s; last answer:\n{last}")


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


def dismiss_non_commercial_notice(app: NukeApp) -> None:
    """Press Return on the "non-commercial Nuke version" box that ``--nc`` shows at start-up.

    The box is modal and blocks ``qt_attach``, so it is answered from outside Nuke with a key
    message to its window: no script or start-up code goes into Nuke for this.
    """
    user32 = ctypes.windll.user32  # type: ignore[attr-defined,unused-ignore]
    deadline = time.monotonic() + 60

    while time.monotonic() < deadline:
        boxes = [hwnd for hwnd, title in _windows(app.pid) if title == "Nuke"]

        if boxes:
            user32.PostMessageW(boxes[0], 0x0100, 0x0D, 0)  # WM_KEYDOWN, VK_RETURN
            user32.PostMessageW(boxes[0], 0x0101, 0x0D, 0xC0000001)  # WM_KEYUP
            time.sleep(2)

            if not [hwnd for hwnd, title in _windows(app.pid) if title == "Nuke"]:
                return

        time.sleep(1)

    logger.debug("the non-commercial notice never appeared or never closed; carrying on")


def close_start_up_boxes(app: NukeApp) -> None:
    """Accept any message box still open once attached (the notice can outlive its key press).

    An open box is active and modal, so it would swallow every click aimed at a QML window.
    """
    for _ in range(10):
        found = app.call("qt_find_widget", class_name="QMessageBox", visible_only=True)

        if found.is_error or "Found" not in text_of(found):
            return

        app.call("qt_dialog", action="accept")
        time.sleep(1)

    logger.debug("a message box was still open after ten tries")


@pytest.fixture(scope="session")
def nuke(untouched_nuke: NukeApp) -> NukeApp:
    """The same Nuke with the probe attached, its main window up and no start-up box."""
    wait_for_main_window(untouched_nuke)
    dismiss_non_commercial_notice(untouched_nuke)
    attach_when_ready(untouched_nuke)
    deadline = time.monotonic() + 60

    while time.monotonic() < deadline:
        if any(i.pid == untouched_nuke.pid for i in registry.list_instances()):
            close_start_up_boxes(untouched_nuke)

            return untouched_nuke

        time.sleep(1)

    pytest.fail("the attached probe never registered")


def qt_binding_and_version(app: NukeApp) -> tuple[str, str]:
    """The Qt binding of the running Nuke and its version, whichever Nuke it is."""
    for binding in ("PySide6", "PySide2"):
        result = app.call(
            "qt_host", action="run", command=f"python {{__import__('{binding}').__version__}}"
        )

        if not result.is_error:
            return binding, str(json.loads(text_of(result))["output"])

    pytest.fail("this Nuke has neither PySide6 nor PySide2")


@pytest.fixture(scope="session")
def qml_imports(nuke: NukeApp) -> str:
    """A QML import folder (an untouched Nuke ships none), matching the Nuke's own Qt."""
    binding, version = qt_binding_and_version(nuke)

    return qml_import_path(binding, version).as_posix()


def _wait_until_gone(nuke: NukeApp) -> None:
    """Wait up to 15 s for the demo's QML items to leave Nuke."""
    gone = time.monotonic() + 15

    while time.monotonic() < gone:
        found = nuke.call("qt_find_widget", object_name="nameField", visible_only=False)

        if found.is_error or "Found" not in text_of(found):
            break

        time.sleep(0.3)


@pytest.fixture(
    scope="module", params=VARIANTS, ids=lambda v: f"{v[0].removeprefix('demo_')}-{v[1]}"
)
def qml_demo(request: pytest.FixtureRequest, nuke: NukeApp, qml_imports: str) -> Iterator[QmlDemo]:
    """The QML demo opened inside Nuke from outside: no start-up script, no module, no file."""
    qml, hosting = request.param
    wanted = getattr(request.module, "VARIANTS", None)

    if wanted is not None and request.param not in wanted:
        pytest.skip(f"{qml}/{hosting} is not covered by this module")

    file = (FIXTURES / "qml" / f"{qml}.qml").as_posix()
    nuke.run_script(
        FIXTURES / "scripts" / "qml_host.py",
        QML_FILE=file,
        QML_IMPORTS=qml_imports,
        HOSTING=hosting,
    )
    demo = QmlDemo(nuke, qml, hosting)
    deadline = time.monotonic() + 60

    while time.monotonic() < deadline:
        result = nuke.call("qt_find_widget", object_name="nameField", visible_only=False)

        if not result.is_error and "Found" in text_of(result):
            break

        time.sleep(1)
    else:
        pytest.fail(f"the {qml} demo never appeared ({hosting})")

    yield demo
    nuke.run_script(FIXTURES / "scripts" / "close_qml_demo.py", HOSTING=hosting)
    # The next module opens its own copy: a lookup must not see two while this one dies.
    _wait_until_gone(nuke)


@pytest.fixture
def demo(qml_demo: QmlDemo) -> QmlDemo:
    """The QML demo in a known state: first page, no popup, empty name, amount 0, no extra nodes."""
    app = qml_demo.app
    app.text("qt_invoke_slot", ref=qml_demo.ref("demoRoot"), method_name="closeAllPopups")
    qml_demo.show_page("tabControls")
    app.text("qt_set_property", ref=qml_demo.ref("nameField"), property_name="text", value="")
    app.text(
        "qt_set_property", ref=qml_demo.ref("enabledCheck"), property_name="checked", value=True
    )
    keep = ", ".join(repr(name) for name in SCENE_NODES)
    app.py(f"[nuke.delete(n) for n in nuke.allNodes() if n.name() not in ({keep})]")
    app.py("nuke.toNode('qml_demo')['amount'].setValue(0)")
    deadline = time.monotonic() + 5

    while qml_demo.label("amountLabel") != "0" and time.monotonic() < deadline:
        time.sleep(0.2)

    return qml_demo
