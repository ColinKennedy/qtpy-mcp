"""``qt_launch(qml=...)``: a bare .qml file started with no Python wrapper.

Runs real, separate Qt processes against the files in ``tests/fixtures/qml``. Skipped with a
reason when the selected binding has no QtQuick. The other tools' support for QML items
(find, click, ...) comes from separate branches; these tests only need the probe to register.
"""

from __future__ import annotations

import importlib
import json
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest
import Qt

from qtpy_mcp import registry
from qtpy_mcp.client.errors import QtClientError
from qtpy_mcp.client.launcher import launch_qml_and_wait, qml_command, terminate
from qtpy_mcp.server import lifecycle, mcp_server
from qtpy_mcp.server.instances import InstanceManager
from tests.fakes import call, run

QML_DIR = Path(__file__).resolve().parent / "fixtures" / "qml"
STARTUP = 30.0


def _quick_missing_reason() -> str | None:
    binding = str(Qt.__binding__)

    try:
        importlib.import_module(f"{binding}.QtQuick")
        importlib.import_module(f"{binding}.QtQml")
    except ImportError as exc:
        return f"{binding} has no QtQuick: {exc}"

    return None


# Uses, or must run after, a definition above it, so it cannot move up.
_NO_QUICK = _quick_missing_reason()  # colint: ignore[STY-004]
needs_quick = pytest.mark.skipif(  # colint: ignore[STY-004]
    _NO_QUICK is not None, reason=_NO_QUICK or ""
)


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv(registry._ENV_DIR, str(tmp_path / "reg"))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("QT_QUICK_BACKEND", "software")  # CI runners have no OpenGL
    monkeypatch.delenv("QTPY_MCP_PORT", raising=False)
    monkeypatch.delenv("QTPY_MCP_TOKEN", raising=False)
    monkeypatch.setattr(mcp_server, "instance_manager", InstanceManager())

    yield
    lifecycle.stop_all()


# ------------------------------------------------------------ command building (no Qt)


def _assert_launcher_options(argv: list[str], extra: dict[str, str]) -> None:
    """Assert the launcher options and extra environment."""
    assert {"label": "x"} == json.loads(argv[argv.index("--initial") + 1])
    assert "Theme=theme.qml" == argv[argv.index("--context") + 1]
    assert (
        {
            "QTPY_MCP_PROBE": "0",
            "QT_FORCE_STDERR_LOGGING": "1",
            "QT_QUICK_CONTROLS_STYLE": "Basic",
        }
    ) == extra


def _assert_launcher_argv(argv: list[str]) -> None:
    """Assert the launcher module, mode and QML file."""
    assert [sys.executable, "-m", "qtpy_mcp._qml_launcher"] == argv[:3]
    assert "view" == argv[3]
    assert Path(argv[4]) == QML_DIR / "app.qml"


def test_qml_command_builds_launcher_argv_and_disables_the_auto_hook() -> None:
    """QML command builds launcher argv and disables the auto hook."""
    argv, extra = qml_command(
        "app.qml",
        mode="view",
        initial={"label": "x"},
        style="Basic",
        context=["Theme=theme.qml"],
        cwd=str(QML_DIR),
    )
    _assert_launcher_argv(argv)
    _assert_launcher_options(argv, extra)


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"qml": "missing.qml"}, "QML file not found"),
        ({"qml": "app.qml", "mode": "window"}, "mode must be"),
        ({"qml": "app.qml", "initial": "{oops"}, "not valid JSON"),
        ({"qml": "app.qml", "initial": "[1]"}, "must be a JSON object"),
        ({"qml": "app.qml", "context": ["Theme"]}, "Name=file.qml"),
        ({"qml": "app.qml", "context": ["Theme=nope.qml"]}, "not found"),
    ],
)
def test_qml_command_rejects_bad_arguments(
    kwargs: dict[str, str | list[str]], message: str
) -> None:
    """Invalid option combinations raise with a specific message."""
    with pytest.raises(QtClientError, match=message):
        qml_command(cwd=str(QML_DIR), **kwargs)


# ------------------------------------------------------------ tool argument rules (no Qt)


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ({"command": [sys.executable], "qml": "app.qml"}, "exactly one of"),
        ({}, "exactly one of"),
        ({"qml": "app.qml", "args": ["x"]}, "only for `command`"),
        ({"command": [sys.executable], "style": "Basic"}, "need `qml`"),
        ({"command": [sys.executable], "mode": "view"}, "need `qml`"),
        ({"command": [sys.executable], "initial": "{}"}, "need `qml`"),
    ],
)
def test_qt_launch_command_and_qml_are_mutually_exclusive(
    args: dict[str, str | list[str]], message: str
) -> None:
    """``qt_launch`` refuses both ``command`` and ``qml`` and starts nothing."""

    async def main() -> tuple[str, bool]:
        return await call("qt_launch", args)

    text, is_error = run(main)
    assert is_error
    assert message in text
    assert lifecycle.launched("anything") is None


def test_qt_launch_reports_a_missing_qml_file() -> None:
    """A missing QML file is reported by ``qt_launch``."""

    async def main() -> tuple[str, bool]:
        return await call("qt_launch", {"qml": "nope.qml", "cwd": str(QML_DIR)})

    text, is_error = run(main)
    assert is_error
    assert "QML file not found" in text


def test_launcher_reports_missing_quicktype_with_a_clear_message(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without QtQuick the launcher exits with its own code and a message."""
    # NOTE: Qt is optional; this module must load without it.
    from qtpy_mcp import _qml_launcher

    real_import = importlib.import_module

    def fake_import(name: str, package: str | None = None) -> ModuleType:
        if name.endswith(".QtQuick"):
            raise ImportError(f"No module named {name!r}")

        return real_import(name, package)

    monkeypatch.setattr(importlib, "import_module", fake_import)
    code = _qml_launcher.main(["engine", str(QML_DIR / "app.qml")])
    assert code == _qml_launcher.EXIT_NO_QUICK
    assert "QtQuick is not installed" in capsys.readouterr().err


def test_launcher_rejects_a_missing_file_and_bad_initial(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A missing file or a non-object ``--initial`` is a usage error."""
    # NOTE: Qt is optional; this module must load without it.
    from qtpy_mcp import _qml_launcher

    assert _qml_launcher.main(["engine", str(QML_DIR / "nope.qml")]) == _qml_launcher.EXIT_USAGE
    assert "QML file not found" in capsys.readouterr().err
    code = _qml_launcher.main(["engine", str(QML_DIR / "app.qml"), "--initial", "[1]"])
    assert code == _qml_launcher.EXIT_USAGE
    assert "JSON object" in capsys.readouterr().err


# ------------------------------------------------------------ real processes


@pytest.mark.requires_socket
@pytest.mark.qt
@needs_quick
def test_engine_mode_launch_through_the_tool_then_close() -> None:
    """A QML file launched by the tool is listed, then closed and unlisted."""

    async def main() -> tuple[str, str, str, str]:
        started, err = await call(
            "qt_launch", {"qml": "app.qml", "cwd": str(QML_DIR), "startup_timeout": STARTUP}
        )
        assert not err, started
        listed, _ = await call("qt_list_instances")
        closed, err = await call("qt_close", {"instance": started.split()[1]})
        assert not err, closed
        after, _ = await call("qt_list_instances")

        return started, listed, closed, after

    started, listed, closed, after = run(main)
    instance_id = started.split()[1]
    assert instance_id in listed
    assert "engine-loaded" in closed  # the QML's console.log, from the launcher's output
    assert instance_id not in after


@pytest.mark.requires_socket
@pytest.mark.qt
@needs_quick
def test_view_mode_with_initial_properties_and_style() -> None:
    """View mode passes initial properties and the style to the root item."""
    result = launch_qml_and_wait(
        "view.qml",
        mode="view",
        initial={"label": "set-by-initial"},
        style="Basic",
        cwd=str(QML_DIR),
        timeout=STARTUP,
    )

    try:
        assert result.instance.pid > 0
    finally:
        terminate(result.process)

    assert "label=set-by-initial" in result.output.tail()


@pytest.mark.requires_socket
@pytest.mark.qt
@needs_quick
def test_context_singleton_file_is_exposed_to_the_qml() -> None:
    """A ``context`` QML file is visible to the loaded QML."""
    result = launch_qml_and_wait(
        "context_app.qml", context=["Theme=theme.qml"], cwd=str(QML_DIR), timeout=STARTUP
    )

    try:
        assert result.instance.pid > 0
    finally:
        terminate(result.process)

    assert "title=from-context" in result.output.tail()


@pytest.mark.requires_socket
@pytest.mark.qt
@needs_quick
def test_qml_load_error_fails_the_tool_with_the_qml_message_and_no_instance() -> None:
    """A broken QML file fails the tool with Qt's message and leaves no app."""

    async def main() -> tuple[str, bool, str]:
        text, is_error = await call(
            "qt_launch", {"qml": "broken.qml", "cwd": str(QML_DIR), "startup_timeout": STARTUP}
        )
        listed, _ = await call("qt_list_instances")

        return text, is_error, listed

    text, is_error, listed = run(main)
    assert is_error
    assert "exited (code 3)" in text
    assert "QML load failed" in text
    assert "NoSuchTypeAnywhere" in text
    assert "No running Qt app" in listed


@pytest.mark.requires_socket
@pytest.mark.qt
@needs_quick
def test_view_mode_load_error_names_the_file() -> None:
    """A view-mode load error names the broken file."""
    with pytest.raises(QtClientError, match=r"QML load failed.*broken\.qml"):
        launch_qml_and_wait("broken.qml", mode="view", cwd=str(QML_DIR), timeout=STARTUP)


@pytest.mark.requires_socket
@pytest.mark.qt
@needs_quick
def test_bad_context_file_exits_with_load_error() -> None:
    """A broken context file is reported as a load error."""
    with pytest.raises(QtClientError, match=r"context object Broken"):
        launch_qml_and_wait(
            "app.qml", context=["Broken=broken.qml"], cwd=str(QML_DIR), timeout=STARTUP
        )


@pytest.mark.requires_socket
@pytest.mark.qt
@needs_quick
def test_first_find_right_after_launch_sees_the_items() -> None:
    """PySide dropped the window wrapper between calls, so the first find saw nothing."""

    async def main() -> tuple[str, str]:
        started, err = await call(
            "qt_launch",
            {"qml": "input_basic.qml", "cwd": str(QML_DIR), "startup_timeout": STARTUP},
        )
        assert not err, started
        found, _ = await call("qt_find_widget", {"object_name": "button"})
        await call("qt_close", {"instance": started.split()[1]})

        return started, found

    _, found = run(main)
    assert "Found 1 widget" in found, found
