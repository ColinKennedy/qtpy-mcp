"""Launching headless: the pytest fixture and ``qt_launch`` use the offscreen Qt platform."""

from __future__ import annotations

import pytest

from qtpy_mcp.client.launcher import headless_default, headless_env
from qtpy_mcp.server.lifecycle import build_env


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("QTPY_MCP_HEADLESS", raising=False)
    monkeypatch.delenv("QT_QPA_PLATFORM", raising=False)


def test_headless_sets_the_offscreen_platform() -> None:
    assert headless_env(True) == {"QT_QPA_PLATFORM": "offscreen"}
    assert headless_env(False) == {}


def test_an_explicit_platform_is_respected(monkeypatch: pytest.MonkeyPatch) -> None:
    assert headless_env(True, {"QT_QPA_PLATFORM": "xcb"}) == {"QT_QPA_PLATFORM": "xcb"}
    monkeypatch.setenv("QT_QPA_PLATFORM", "wayland")
    assert headless_env(True) == {}


@pytest.mark.parametrize(
    ("value", "expected"),
    [("1", True), ("true", True), ("YES", True), ("0", False), ("off", False), ("", False)],
)
def test_env_switch_overrides_the_fallback(
    monkeypatch: pytest.MonkeyPatch, value: str, expected: bool
) -> None:
    monkeypatch.setenv("QTPY_MCP_HEADLESS", value)
    assert headless_default(not expected) is expected


def test_unset_env_uses_the_fallback() -> None:
    assert headless_default(True) is True
    assert headless_default(False) is False


def test_qt_launch_keeps_windows_unless_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    assert "QT_QPA_PLATFORM" not in build_env(None, None, False)
    assert build_env(None, None, True)["QT_QPA_PLATFORM"] == "offscreen"
    monkeypatch.setenv("QTPY_MCP_HEADLESS", "1")
    assert build_env(None, None, False)["QT_QPA_PLATFORM"] == "offscreen"
    # an explicit offscreen=True beats QTPY_MCP_HEADLESS=0
    monkeypatch.setenv("QTPY_MCP_HEADLESS", "0")
    assert build_env(None, None, True)["QT_QPA_PLATFORM"] == "offscreen"
