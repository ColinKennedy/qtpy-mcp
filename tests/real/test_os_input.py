"""``input_mode="os"`` for real: the actual cursor and keyboard, not synthesized Qt events.

This moves the real mouse pointer and presses real keys, so it only runs where that is
harmless: CI, on a throwaway virtual display (Xvfb on Linux). It needs both
``QTPY_MCP_REAL_OS_INPUT=1`` and a non-offscreen ``QTPY_MCP_REAL_PLATFORM``. On a developer
machine neither is set and every test here is skipped, so nothing touches your desktop.
"""

from __future__ import annotations

import time

import pytest

from tests.real.conftest import RealApp, os_input_allowed, text_of

pytestmark = [
    pytest.mark.real,
    pytest.mark.requires_socket,
    pytest.mark.skipif(
        not os_input_allowed(),
        reason="real OS input only runs in CI on a virtual display "
        "(QTPY_MCP_REAL_OS_INPUT=1 and QTPY_MCP_REAL_PLATFORM=xcb)",
    ),
]


def _text(app: RealApp, name: str) -> str:
    return app.text("qt_get_text", ref=app.ref(name)).rsplit("\n", 1)[-1]


def test_os_mouse_click_reaches_the_app(real_app: RealApp) -> None:
    """OS mouse click reaches the app."""
    real_app.text("qt_window", action="move", ref=real_app.ref("mainWindow"), x=20, y=20)
    before = _text(real_app, "counterLabel")
    result = real_app.call("qt_mouse", ref=real_app.ref("incrementButton"), input_mode="os")
    assert not result.is_error, text_of(result)
    deadline = time.monotonic() + 5

    while time.monotonic() < deadline and _text(real_app, "counterLabel") == before:
        time.sleep(0.1)

    assert _text(real_app, "counterLabel") != before


def test_os_keys_type_into_the_focused_field(real_app: RealApp) -> None:
    """OS keys type into the focused field."""
    real_app.text("qt_mouse", ref=real_app.ref("nameEdit"), input_mode="os")
    result = real_app.call("qt_keys", text="osinput", input_mode="os")
    assert not result.is_error, text_of(result)
    deadline = time.monotonic() + 5

    while time.monotonic() < deadline and _text(real_app, "nameEdit") != "osinput":
        time.sleep(0.1)

    assert _text(real_app, "nameEdit") == "osinput"


def test_os_scroll_moves_a_list(real_app: RealApp) -> None:
    """OS scroll moves a list."""
    result = real_app.call("qt_scroll", ref=real_app.ref("notesEdit"), dy=3, input_mode="os")
    assert not result.is_error, text_of(result)
