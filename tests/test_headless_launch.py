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
    """Asking for headless sets the offscreen platform; not asking adds nothing."""
    assert {"QT_QPA_PLATFORM": "offscreen"} == headless_env(True)
    assert {} == headless_env(False)


def test_an_explicit_platform_is_respected(monkeypatch: pytest.MonkeyPatch) -> None:
    """A platform given by the caller or the environment is never overwritten."""
    assert {"QT_QPA_PLATFORM": "xcb"} == headless_env(True, {"QT_QPA_PLATFORM": "xcb"})
    monkeypatch.setenv("QT_QPA_PLATFORM", "wayland")
    assert {} == headless_env(True)


@pytest.mark.parametrize(
    ("value", "expected"),
    [("1", True), ("true", True), ("YES", True), ("0", False), ("off", False), ("", False)],
)
def test_env_switch_overrides_the_fallback(
    monkeypatch: pytest.MonkeyPatch, value: str, expected: bool
) -> None:
    """``QTPY_MCP_HEADLESS`` wins over the default passed by the caller."""
    monkeypatch.setenv("QTPY_MCP_HEADLESS", value)
    assert headless_default(not expected) is expected


def test_unset_env_uses_the_fallback() -> None:
    """Without the variable, ``headless_default`` returns its argument."""
    assert headless_default(True) is True
    assert headless_default(False) is False


def test_qt_launch_keeps_windows_unless_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    """``build_env`` goes offscreen only when asked, by argument or environment."""
    assert "QT_QPA_PLATFORM" not in build_env(None, None, False)
    assert "offscreen" == build_env(None, None, True)["QT_QPA_PLATFORM"]
    monkeypatch.setenv("QTPY_MCP_HEADLESS", "1")
    assert "offscreen" == build_env(None, None, False)["QT_QPA_PLATFORM"]
    # an explicit offscreen=True beats QTPY_MCP_HEADLESS=0
    monkeypatch.setenv("QTPY_MCP_HEADLESS", "0")
    assert "offscreen" == build_env(None, None, True)["QT_QPA_PLATFORM"]
