"""Wrapper-validity helpers use the shiboken of the selected binding, not any that imports.

A PySide2 host (Maya up to 2024) whose Python can also see a pip-installed PySide6 has both
``shiboken2`` and ``shiboken6`` importable. ``shiboken6.isValid`` calls every PySide2 wrapper
valid, so a deleted object passed the check, and ``shiboken6.ownedByPython`` raises ``TypeError``
for it. Fake shiboken modules stand in for both, so this runs on any binding.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from types import ModuleType

import pytest

from qtpy_mcp.probe import _qt


class _FakeShiboken(ModuleType):
    def __init__(self, name: str, *, valid: bool, owned: bool) -> None:
        """Store the fake's state."""
        super().__init__(name)
        self._valid = valid
        self._owned = owned
        self.invalidated: list[object] = []

    def isValid(self, obj: object) -> bool:
        """Return the configured validity."""
        return self._valid

    def ownedByPython(self, obj: object) -> bool:
        """Return the configured ownership."""
        return self._owned

    def invalidate(self, obj: object) -> None:
        """Record the invalidated object."""
        self.invalidated.append(obj)


@pytest.fixture
def both_shibokens(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[tuple[_FakeShiboken, _FakeShiboken]]:
    # ``_optional_module`` caches imports, so a fake must not leak into or out of this test.
    """Fake both shiboken modules."""
    _qt._optional_module.cache_clear()
    shiboken2 = _FakeShiboken("shiboken2", valid=False, owned=False)
    shiboken6 = _FakeShiboken("shiboken6", valid=True, owned=True)
    monkeypatch.setitem(sys.modules, "shiboken2", shiboken2)
    monkeypatch.setitem(sys.modules, "shiboken6", shiboken6)

    yield shiboken2, shiboken6
    _qt._optional_module.cache_clear()


def _expect_dead_wrapper_handled(victim: object) -> None:
    """Expect dead wrapper handled."""
    assert _qt.is_valid_wrapper(victim) is False
    assert _qt.owned_by_python(victim) is False
    assert _qt.invalidate_wrapper(victim) is True


def test_a_pyside2_host_asks_shiboken2_even_when_shiboken6_imports(
    monkeypatch: pytest.MonkeyPatch, both_shibokens: tuple[_FakeShiboken, _FakeShiboken]
) -> None:
    """A PySide2 host asks shiboken2 even when shiboken6 imports."""
    shiboken2, shiboken6 = both_shibokens
    monkeypatch.setattr(_qt, "QT_BINDING", "PySide2")
    victim = object()

    _expect_dead_wrapper_handled(victim)
    assert shiboken2.invalidated == [victim]
    assert shiboken6.invalidated == []


def test_a_pyside6_host_asks_shiboken6(
    monkeypatch: pytest.MonkeyPatch, both_shibokens: tuple[_FakeShiboken, _FakeShiboken]
) -> None:
    """A pyside6 host asks shiboken6."""
    monkeypatch.setattr(_qt, "QT_BINDING", "PySide6")

    assert _qt.is_valid_wrapper(object()) is True
    assert _qt.owned_by_python(object()) is True


def test_a_pyqt_host_ignores_shiboken_entirely(
    monkeypatch: pytest.MonkeyPatch, both_shibokens: tuple[_FakeShiboken, _FakeShiboken]
) -> None:
    """A pyqt host ignores shiboken entirely."""
    monkeypatch.setattr(_qt, "QT_BINDING", "PyQt5")

    assert _qt.is_valid_wrapper(object()) is True
    assert _qt.invalidate_wrapper(object()) is False
