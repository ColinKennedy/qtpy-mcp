"""Finding Qt.py when a host shadows the top-level ``Qt`` name (Houdini does)."""

from __future__ import annotations

import sys
from types import ModuleType

import pytest

from qtpy_mcp.probe import _qt


def _real_qt_py() -> ModuleType:
    module = ModuleType("hutil.Qt")
    module.__binding__ = "PySide2"  # type: ignore[attr-defined]
    module.QtCore = ModuleType("QtCore")  # type: ignore[attr-defined]

    return module


def test_uses_top_level_qt_when_it_is_qt_py(monkeypatch: pytest.MonkeyPatch) -> None:
    """Uses top level Qt when it is Qt py."""
    real = _real_qt_py()
    monkeypatch.setitem(sys.modules, "Qt", real)

    assert _qt.resolve_qt_py() is real


def test_skips_namespace_qt_and_uses_hutil(monkeypatch: pytest.MonkeyPatch) -> None:
    """Untouched Houdini: ``Qt`` is an empty namespace package, ``hutil.Qt`` is Qt.py."""
    namespace = ModuleType("Qt")  # no __binding__, no QtCore
    real = _real_qt_py()
    monkeypatch.setitem(sys.modules, "Qt", namespace)
    monkeypatch.setitem(sys.modules, "hutil.Qt", real)

    assert _qt.resolve_qt_py() is real


def test_missing_qt_py_error_names_the_fix(monkeypatch: pytest.MonkeyPatch) -> None:
    """Missing Qt py error names the fix."""
    monkeypatch.setitem(sys.modules, "Qt", ModuleType("Qt"))
    monkeypatch.setitem(sys.modules, "hutil.Qt", None)  # None makes the import fail

    with pytest.raises(ImportError, match=r"qtpy-mcp\[qt\]"):
        _qt.resolve_qt_py()
