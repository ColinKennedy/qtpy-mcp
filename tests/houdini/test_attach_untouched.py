"""Attaching to a Houdini that has never heard of qtpy-mcp."""

from __future__ import annotations

from tests.houdini.conftest import HoudiniApp, houdini_root
from tests.real.conftest import text_of


def test_houdini_install_has_no_qtpy_mcp() -> None:
    """The premise of the suite: nothing of qtpy-mcp lives inside Houdini's own Python."""
    root = houdini_root()
    assert not list(root.glob("python*/lib/site-packages*/qtpy_mcp*"))
    assert not list(root.glob("houdini/python*libs/qtpy_mcp*"))


def test_attach_registers_a_pyside2_houdini(houdini: HoudiniApp) -> None:
    """Attach registers a PySide2 Houdini."""
    from qtpy_mcp import registry

    info = next(i for i in registry.list_instances() if i.pid == houdini.pid)

    assert info.binding == "PySide2"
    assert info.python.startswith("3.11")
    assert info.exe.lower().endswith("happrentice.exe")
    assert info.qt_version.startswith("5.15")


def test_list_instances_tool_shows_houdini(houdini: HoudiniApp) -> None:
    """List instances tool shows Houdini."""
    out = text_of(houdini.harness.drive("qt_list_instances", {}))

    assert str(houdini.pid) in out
    assert "PySide2" in out


def test_attach_twice_is_safe(houdini: HoudiniApp) -> None:
    """Attach twice is safe."""
    from qtpy_mcp import registry

    result = houdini.harness.drive("qt_attach", {"pid": houdini.pid, "timeout": 20})

    assert houdini.alive()
    assert len([i for i in registry.list_instances() if i.pid == houdini.pid]) == 1, text_of(result)
    windows = text_of(houdini.harness.drive("qt_list_windows", {"instance": houdini.pid}))
    assert "RE_Window" in windows


def test_attach_to_a_missing_pid_reports_why(harness) -> None:  # type: ignore[no-untyped-def]
    """Attach to a missing PID reports why."""
    result = harness.drive("qt_attach", {"pid": 999999, "timeout": 5})

    assert result.is_error
    assert "999999" in text_of(result)
