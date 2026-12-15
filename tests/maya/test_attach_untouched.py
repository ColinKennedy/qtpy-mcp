"""Attach to a Maya that has never heard of qtpy-mcp."""

from __future__ import annotations

import os
from pathlib import Path

from qtpy_mcp import registry
from tests.maya.conftest import ENV_VAR, MayaApp
from tests.real.conftest import text_of


def test_maya_install_has_no_qtpy_mcp() -> None:
    root = Path(os.environ[ENV_VAR])

    assert not list((root / "Python").rglob("qtpy_mcp"))


def test_attach_registers_maya(maya: MayaApp) -> None:
    assert any(instance.pid == maya.pid for instance in registry.list_instances())
    assert str(maya.pid) in text_of(maya.harness.drive("qt_list_instances", {}))


def test_host_is_maya_and_mel_runs(maya: MayaApp) -> None:
    assert '"maya"' in maya.text("qt_host", action="info")
    assert maya.mel("about -version")
    assert maya.py("__import__('maya.cmds').cmds.about(version=True)")


def test_visible_only_search_survives_cpp_created_quick_widgets(maya: MayaApp) -> None:
    """Maya's Home window and Variant Editor hold QQuickWidgets that C++ created.

    A visible-only search used to fail with "C++ object already deleted" for every query.
    """
    result = maya.call("qt_find_widget", class_name="QMenuBar", visible_only=True)

    assert not result.is_error, text_of(result)
    assert "QMenuBar" in text_of(result)
