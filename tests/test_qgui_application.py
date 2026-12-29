"""QTMCP-007: the probe works in a pure Qt Quick host that runs a ``QGuiApplication``.

``QGuiApplication`` has no ``activeWindow``/``topLevelWidgets``/``allWidgets``. The pytest process
owns a ``QApplication`` (Qt allows one application object), so these tests start
``tests/fixtures/qgui_app.py`` in a separate process, once with ``QGuiApplication`` and once with
``QApplication`` as a control, and assert on the JSON it prints.
"""

from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
from pathlib import Path
from subprocess import CompletedProcess

import pytest
import Qt

from qtpy_mcp.probe import _qt
from qtpy_mcp.probe._qt import QtWidgets

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "qgui_app.py"
SRC = Path(__file__).resolve().parents[1] / "src"
MARKER = "QGUI_RESULT "


def _quick_missing_reason() -> str | None:
    binding = str(Qt.__binding__)

    try:
        importlib.import_module(f"{binding}.QtQuick")
        importlib.import_module(f"{binding}.QtQml")
    except ImportError as exc:
        return f"{binding} has no QtQuick: {exc}"

    return None


def _run_offscreen_fixture(args: tuple[str, ...]) -> CompletedProcess[str]:
    """Run offscreen fixture."""
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["PYTHONPATH"] = os.pathsep.join([str(SRC), env.get("PYTHONPATH", "")])

    return subprocess.run(
        [sys.executable, str(FIXTURE), *args],
        capture_output=True,
        text=True,
        timeout=90,
        env=env,
        check=False,
    )


def _run(*args: str) -> dict[str, dict[str, object]]:
    done = _run_offscreen_fixture(args)
    lines = [line for line in done.stdout.splitlines() if line.startswith(MARKER)]
    assert lines, f"no result line (rc={done.returncode}):\n{done.stdout}\n{done.stderr}"

    return json.loads(lines[-1][len(MARKER) :])  # type: ignore[no-any-return]


def _result(out: dict[str, dict[str, object]], key: str) -> dict[str, object]:
    reply = out[key]
    assert reply["ok"], f"{key} failed: {reply.get('error')}"
    result = reply["result"]
    assert isinstance(result, dict)

    return result


@pytest.fixture(scope="module", params=["QGuiApplication", "QApplication"])
def host(request: pytest.FixtureRequest) -> dict[str, dict[str, object]]:
    """The window hosting the QML scene under test."""
    reason = _quick_missing_reason()

    if reason is not None:
        pytest.skip(reason)

    out = _run("--widgets") if request.param == "QApplication" else _run()
    assert out["application"] == request.param

    return out


def test_instance_info_lists_quick_window(host: dict[str, dict[str, object]]) -> None:
    """Instance info lists quick window."""
    info = _result(host, "instance_info")
    assert "QGuiApplication fixture" in str(info["windows"])


def test_list_windows_and_snapshot_find_named_controls(host: dict[str, dict[str, object]]) -> None:
    """List windows and snapshot find named controls."""
    windows = _result(host, "list_windows")["windows"]
    assert isinstance(windows, list)
    assert ["quick_window"] == [w["kind"] for w in windows]
    tree = str(_result(host, "snapshot")["tree"])
    assert "#entry" in tree
    assert '"button"' in tree


def test_find_widget_returns_quick_items(host: dict[str, dict[str, object]]) -> None:
    """Find widget returns quick items."""
    entry = _result(host, "find_entry")["widgets"]
    assert isinstance(entry, list)
    assert entry[0]["class"] in {"QQuickTextInput", "QQuickPre64TextInput"}  # Qt >= 6.12 renames it


def _expect_typed_and_clicked(host: dict[str, dict[str, object]]) -> None:
    """Expect typed and clicked."""
    assert _result(host, "type")["ok"] is True
    assert "MCP typed" == _result(host, "text_after_type")["text"]
    assert _result(host, "click")["ok"] is True


def test_type_then_click_change_native_text(host: dict[str, dict[str, object]]) -> None:
    """Type then click change native text."""
    _expect_typed_and_clicked(host)
    assert "Clicked" == _result(host, "text_after_click")["text"]


def test_screenshots_default_and_by_ref(host: dict[str, dict[str, object]]) -> None:
    """Screenshots default and by ref."""
    whole = _result(host, "screenshot")
    assert (whole["width"], whole["height"]) == (640, 320)
    item = _result(host, "screenshot_ref")
    assert 0 < int(str(item["width"])) <= 640


def test_active_popup_reports_nothing_open(host: dict[str, dict[str, object]]) -> None:
    """Active popup reports nothing open."""
    popup = _result(host, "active_popup")
    assert popup["popup"] is None
    assert popup["modal"] is None


def _expect_no_top_level_widgets() -> None:
    """Expect no top level widgets."""
    assert [] == _qt.top_level_widgets(None)
    assert [] == _qt.all_widgets(None)
    assert _qt.active_window(None) is None


def _expect_no_focus_or_popup_widgets() -> None:
    """Expect no focus or popup widgets."""
    assert _qt.active_popup_widget(None) is None
    assert _qt.active_modal_widget(None) is None
    assert _qt.focus_widget(None) is None


def test_widget_helpers_are_empty_without_a_widget_application() -> None:
    """The helpers degrade to "nothing" for ``None`` or a non-widget application."""
    _expect_no_top_level_widgets()
    _expect_no_focus_or_popup_widgets()


def test_widget_helpers_enumerate_with_a_widget_application(qapp: QtWidgets.QApplication) -> None:
    """Widget helpers enumerate with a widget application."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    window = QtWidgets.QWidget()
    window.show()

    try:
        assert window in _qt.top_level_widgets(qapp)
        assert window in _qt.all_widgets(qapp)
    finally:
        window.close()
        window.deleteLater()
