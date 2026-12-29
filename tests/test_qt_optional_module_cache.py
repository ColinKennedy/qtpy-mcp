"""A missing optional module must be looked up once, not on every wrapper check.

A failed import re-scans every ``sys.path`` entry; in Houdini that cost ~10 ms per Qt object,
so one ``qt_find_widget`` over a 1000-item QML scene stalled the GUI thread for 30 s.
"""

from __future__ import annotations

import importlib

import pytest

from qtpy_mcp.probe import _qt


def test_missing_module_is_imported_only_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """Missing module is imported only once."""
    calls: list[str] = []
    real = importlib.import_module

    def counting(name: str, package: str | None = None) -> object:
        """Count the call, then run the real function."""
        calls.append(name)

        return real(name, package)

    _qt._optional_module.cache_clear()
    monkeypatch.setattr(importlib, "import_module", counting)

    for _ in range(50):
        assert _qt._optional_module("qtpy_mcp_no_such_module") is None

    assert ["qtpy_mcp_no_such_module"] == calls
    _qt._optional_module.cache_clear()
