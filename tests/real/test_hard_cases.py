"""Hard cases against a real process: modal dialogs, a stuck GUI thread, the app dying."""

from __future__ import annotations

import threading
import time
from dataclasses import replace

import pytest
from mcp.types import CallToolResult

from qtpy_mcp.server import config
from tests.real.conftest import RealApp, text_of

pytestmark = [pytest.mark.real, pytest.mark.requires_socket]


def _status(app: RealApp) -> str:
    return app.text("qt_get_text", ref=app.ref("statusLabel")).rsplit("\n", 1)[-1]


def test_modal_dialog_open_during_tool_calls(fresh_app: RealApp) -> None:
    """The click's own handler runs the dialog's event loop; tools must not hang on it."""
    started = time.monotonic()
    clicker = threading.Thread(
        target=lambda: fresh_app.call("qt_click", ref=fresh_app.ref("modalButton")), daemon=True
    )
    clicker.start()
    detected = ""
    deadline = time.monotonic() + 15

    while time.monotonic() < deadline and "Really do it?" not in detected:
        time.sleep(0.3)
        detected = text_of(fresh_app.call("qt_dialog", action="detect"))

    assert "Really do it?" in detected, detected
    # Other tools keep working while the dialog is open.
    assert fresh_app.text("qt_list_windows")
    fresh_app.text("qt_dialog", action="accept", button="OK")
    clicker.join(timeout=15)
    assert not clicker.is_alive(), "qt_click never returned after the dialog closed"
    assert time.monotonic() - started < 40
    assert "confirmed" == _status(fresh_app)


def test_modal_dialog_can_be_cancelled(fresh_app: RealApp) -> None:
    """Modal dialog can be cancelled."""
    clicker = threading.Thread(
        target=lambda: fresh_app.call("qt_click", ref=fresh_app.ref("modalButton")), daemon=True
    )
    clicker.start()
    time.sleep(1.5)
    fresh_app.text("qt_dialog", action="reject")
    clicker.join(timeout=15)
    assert "cancelled" == _status(fresh_app)


def test_blocked_gui_thread_gives_a_clear_error_and_recovers(
    fresh_app: RealApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A hung GUI thread must surface as a readable tool error, not corrupt the next call."""
    button = fresh_app.ref("blockButton")
    counter = fresh_app.ref("counterLabel")
    monkeypatch.setattr(config, "_current", replace(config.current(), action_timeout=0.7))
    clicker = threading.Thread(target=lambda: fresh_app.call("qt_click", ref=button), daemon=True)
    clicker.start()
    time.sleep(0.4)  # the handler is now sleeping on the GUI thread for ~2 s
    stuck = fresh_app.call("qt_get_text", ref=counter)
    assert stuck.is_error
    message = text_of(stuck).lower()
    assert "did not answer" in message and "gui thread" in message, message
    clicker.join(timeout=15)
    time.sleep(1.5)  # let the app finish and answer the abandoned requests
    monkeypatch.undo()
    # The late replies of the abandoned calls must not be read as answers to new calls.
    label = fresh_app.text("qt_get_text", ref=fresh_app.ref("counterLabel"))
    assert label.rsplit("\n", 1)[-1].startswith("Count:"), label
    assert fresh_app.text("qt_get_text", ref=fresh_app.ref("statusLabel")).endswith("unblocked")


def _assert_prompt_error(result: CallToolResult, started: float) -> None:
    """The call failed with a message within 20 s."""
    assert result.is_error
    assert time.monotonic() - started < 20
    assert text_of(result).strip() != ""


def test_app_exit_mid_call_is_an_error_not_a_hang(fresh_app: RealApp) -> None:
    """App exit mid call is an error not a hang."""
    started = time.monotonic()
    result = fresh_app.call("qt_click", ref=fresh_app.ref("dieButton"))
    _assert_prompt_error(result, started)
    fresh_app.proc.wait(timeout=10)
    assert 7 == fresh_app.proc.returncode
    after = fresh_app.call("qt_snapshot")
    assert after.is_error
    listing = text_of(fresh_app.harness.drive("qt_list_instances", {}))
    assert str(fresh_app.pid) not in listing
