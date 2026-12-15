"""Many calls, several clients, a busy Maya and a modal dialog: Maya keeps answering."""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from qtpy_mcp.client import QtClient
from tests.maya.conftest import MayaApp
from tests.real.conftest import text_of

SCRIPTS = Path(__file__).resolve().parents[1] / "fixtures" / "maya" / "scripts"
pytestmark = pytest.mark.timeout(600)


def test_many_sequential_calls(maya: MayaApp) -> None:
    ref = maya.ref(object_name="MayaWindow")
    calls: list[tuple[str, dict[str, object]]] = [
        ("qt_widget_details", {"ref": ref}),
        ("qt_list_windows", {}),
        ("qt_find_widget", {"object_name": "MayaWindow"}),
    ]
    started = time.monotonic()
    for index in range(300):
        tool, args = calls[index % len(calls)]
        result = maya.call(tool, **args)
        assert not result.is_error, f"call {index} {tool}: {text_of(result)[:200]}"
    print(f"300 sequential calls in {time.monotonic() - started:.1f}s")
    assert maya.mel("about -version")


def test_concurrent_calls_from_several_threads(maya: MayaApp) -> None:
    ref = maya.ref(object_name="MayaWindow")

    def worker(index: int) -> list[str]:
        failures: list[str] = []
        for round_ in range(15):
            for tool, args in (
                ("qt_widget_details", {"ref": ref}),
                ("qt_find_widget", {"object_name": "MayaWindow"}),
                ("qt_list_windows", {}),
                ("qt_screenshot", {"ref": ref, "max_width": 200}),
            ):
                result = maya.call(tool, **args)
                if result.is_error:
                    failures.append(f"t{index} r{round_} {tool}: {text_of(result)[:160]}")
        return failures

    with ThreadPoolExecutor(max_workers=8) as pool:
        outcomes = list(pool.map(worker, range(8)))

    assert [f for failures in outcomes for f in failures] == []
    assert maya.mel("about -version")


def test_several_clients_on_their_own_connections(maya: MayaApp) -> None:
    errors: list[str] = []

    def client(index: int) -> None:
        try:
            with QtClient.connect(maya.pid) as qt:
                for _ in range(20):
                    found = qt.find_widget(object_name="MayaWindow", visible_only=False)
                    assert found["widgets"], found
                    qt.widget_details(found["widgets"][0]["ref"])
                    qt.list_windows()
                    qt.qt_messages("debug")
        except Exception as exc:
            errors.append(f"client {index}: {type(exc).__name__}: {exc}")

    threads = [threading.Thread(target=client, args=(i,)) for i in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=300)

    assert errors == []
    assert maya.mel("about -version")


def test_second_client_deletes_the_window_while_the_first_waits(maya: MayaApp) -> None:
    maya.run_script(SCRIPTS / "lifecycle_window.py", NAME="lcWaitWin")
    ref = maya.visible_ref(object_name="lcWaitWinButton")
    outcome: dict[str, object] = {}

    def waiter() -> None:
        outcome["result"] = maya.call(
            "qt_wait_for",
            condition="property",
            ref=ref,
            property_name="text",
            value="never this",
            timeout_ms=8000,
        )

    thread = threading.Thread(target=waiter)
    thread.start()
    time.sleep(1.5)
    maya.mel("deleteUI lcWaitWin")
    thread.join(timeout=60)

    assert not thread.is_alive(), "qt_wait_for never returned after its target was deleted"
    result = outcome["result"]
    message = text_of(result).lower()
    assert getattr(result, "is_error", False), message
    assert "traceback" not in message
    assert maya.mel("about -version")


def test_tools_while_playback_runs(maya: MayaApp) -> None:
    maya.py_exec((SCRIPTS / "lifecycle_busy.py").read_text(encoding="utf-8"))
    maya.py_exec("__main__.lc_start_playback()")
    try:
        time.sleep(1)
        assert maya.py("__import__('maya.cmds').cmds.play(q=True, state=True)") == "True"
        for _ in range(20):
            for tool, args in (
                ("qt_list_windows", {}),
                ("qt_find_widget", {"object_name": "MayaWindow"}),
                ("qt_snapshot", {"max_depth": 2}),
            ):
                result = maya.call(tool, **args)
                assert not result.is_error, f"{tool} during playback: {text_of(result)[:200]}"
        shot = maya.call("qt_screenshot", full_window=True, max_width=600)
        assert not shot.is_error, text_of(shot)[:200]
    finally:
        maya.py_exec("__main__.lc_stop_playback()")
    assert maya.mel("about -version")


def test_calls_queue_behind_a_long_refresh_and_are_answered(maya: MayaApp) -> None:
    maya.py_exec((SCRIPTS / "lifecycle_busy.py").read_text(encoding="utf-8"))
    maya.py_exec("__main__.lc_refresh_done = False")
    maya.mel('evalDeferred "python(\\"__import__(\'__main__\').lc_long_refresh(8)\\")"')
    started = time.monotonic()
    slowest = 0.0
    answered = 0
    while time.monotonic() - started < 90:
        call_started = time.monotonic()
        result = maya.call("qt_list_windows")
        slowest = max(slowest, time.monotonic() - call_started)
        assert not result.is_error, text_of(result)[:200]
        answered += 1
        if maya.py("__import__('__main__').lc_refresh_done") == "True":
            break
    assert maya.py("__import__('__main__').lc_refresh_done") == "True"
    print(f"{answered} calls answered, slowest {slowest:.1f}s (8 s refresh)")


def test_modal_dialog_from_a_click_blocks_only_the_click(maya: MayaApp) -> None:
    """The click returns when the dialog closes (a nested event loop); other calls answer."""
    maya.run_script(SCRIPTS / "lifecycle_modal.py")
    button = maya.visible_ref(object_name="lcModalButton")
    click_result: list[object] = []
    clicker = threading.Thread(
        target=lambda: click_result.append(maya.call("qt_click", ref=button)), daemon=True
    )
    clicker.start()

    detected_text = ""
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline and "Proceed?" not in detected_text:
        detected_text = text_of(maya.call("qt_dialog", action="detect"))
        time.sleep(0.3)
    assert "Proceed?" in detected_text, detected_text
    # The next calls are answered while the dialog is open.
    for tool in ("qt_list_windows", "qt_snapshot"):
        assert not maya.call(tool).is_error
    assert clicker.is_alive(), "the click returned before the dialog was answered"

    accepted = maya.call("qt_dialog", action="accept", button="Yes")
    assert not accepted.is_error, text_of(accepted)
    clicker.join(timeout=30)
    assert not clicker.is_alive(), "the click never returned after the dialog closed"
    assert not getattr(click_result[0], "is_error", True), text_of(click_result[0])
    assert maya.py("__import__('__main__').lc_modal['answer']") == "Yes"
    maya.mel("deleteUI lcModalWin")
    assert maya.mel("about -version")


def test_modal_dialog_opened_by_evaldeferred(maya: MayaApp) -> None:
    maya.py_exec("__import__('__main__').lc_deferred = None")
    maya.mel(
        'evalDeferred "python(\\"import __main__, maya.cmds as c; '
        "__main__.lc_deferred = c.confirmDialog(title='lcDeferred', message='Deferred?', "
        "button=['OK', 'Cancel'], dismissString='Cancel')\\\")\""
    )
    deadline = time.monotonic() + 20
    detected_text = ""
    while time.monotonic() < deadline and "Deferred?" not in detected_text:
        detected = maya.call("qt_dialog", action="detect")
        detected_text = text_of(detected)
        time.sleep(0.5)
    assert "Deferred?" in detected_text, detected_text

    assert not maya.call("qt_list_windows").is_error
    accepted = maya.call("qt_dialog", action="accept", button="OK")
    assert not accepted.is_error, text_of(accepted)
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline and maya.py("__import__('__main__').lc_deferred") != "OK":
        time.sleep(0.3)
    assert maya.py("__import__('__main__').lc_deferred") == "OK"
