"""Tests for RefRegistry."""

import pytest

from qtpy_mcp.probe.ref_registry import RefRegistry


def test_register_and_resolve():
    reg = RefRegistry()
    obj = object()
    ref = reg.register(obj)
    assert ref == "w1"
    assert reg.resolve(ref) is obj


def test_idempotent_register():
    reg = RefRegistry()
    obj = object()
    ref1 = reg.register(obj)
    ref2 = reg.register(obj)
    assert ref1 == ref2
    assert len(reg) == 1


def test_different_prefix():
    reg = RefRegistry()
    obj = object()
    ref = reg.register(obj, prefix="i")
    assert ref == "i1"


def test_clear():
    reg = RefRegistry()
    reg.register(object())
    reg.register(object())
    assert len(reg) == 2
    reg.clear()
    assert len(reg) == 0


def test_refs_from_before_a_clear_expire_instead_of_naming_new_objects():
    reg = RefRegistry()
    old = reg.register(object())
    reg.clear()
    fresh = reg.register(object())

    assert fresh != old
    assert reg.resolve(old) is None


def test_resolve_unknown():
    reg = RefRegistry()
    assert reg.resolve("w999") is None


def test_sequential_numbering():
    reg = RefRegistry()
    refs = [reg.register(object()) for _ in range(5)]
    assert refs == ["w1", "w2", "w3", "w4", "w5"]


def test_generation_increments_on_clear():
    reg = RefRegistry()
    assert reg.generation == 0
    reg.clear()
    assert reg.generation == 1
    reg.clear()
    assert reg.generation == 2


def test_resolve_or_raise_found():
    reg = RefRegistry()
    obj = object()
    ref = reg.register(obj)
    assert reg.resolve_or_raise(ref) is obj


def test_resolve_or_raise_not_found():
    reg = RefRegistry()

    with pytest.raises(ValueError, match="Ref w999 not found"):
        reg.resolve_or_raise("w999")


def test_repeated_holds_retain_one_reference_until_clear() -> None:
    import weakref

    class Owner:
        pass

    reg = RefRegistry()
    owner = Owner()
    weak = weakref.ref(owner)

    for _ in range(100):
        reg.hold(owner)

    del owner
    assert weak() is not None
    assert len(reg._held) == 1
    reg.clear()
    assert weak() is None


def test_registry_evicts_oldest_refs_past_the_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    from qtpy_mcp.probe import ref_registry

    monkeypatch.setattr(ref_registry, "_PRUNE_FLOOR", 10)
    monkeypatch.setattr(ref_registry, "_MAX_REFS", 20)
    reg = RefRegistry()
    objects = [object() for _ in range(200)]
    refs = [reg.register(obj) for obj in objects]
    assert len(reg) <= 20 + 20  # the next sweep is at most one doubling away
    assert reg.resolve(refs[0]) is None
    assert reg.resolve(refs[-1]) is objects[-1]
    assert len(reg._reverse) == len(reg)

    with pytest.raises(ValueError, match="evicted"):
        reg.resolve_or_raise(refs[0])


@pytest.mark.qt
def test_registry_drops_refs_to_destroyed_objects(monkeypatch: pytest.MonkeyPatch) -> None:
    import importlib

    from qtpy_mcp.probe import ref_registry
    from qtpy_mcp.probe._qt import QT_BINDING, QtCore

    if QT_BINDING not in ("PySide2", "PySide6"):
        pytest.skip("validity of a deleted wrapper is only queryable under PySide")

    shiboken = importlib.import_module("shiboken6" if QT_BINDING == "PySide6" else "shiboken2")
    monkeypatch.setattr(ref_registry, "_PRUNE_FLOOR", 10)
    reg = RefRegistry()
    doomed = [QtCore.QObject() for _ in range(5)]
    doomed_refs = [reg.register(obj) for obj in doomed]

    for obj in doomed:
        shiboken.delete(obj)

    keep = [QtCore.QObject() for _ in range(20)]

    for obj in keep:
        reg.register(obj)

    assert all(reg.resolve(ref) is None for ref in doomed_refs)
    assert len(reg) == 20
    assert len(reg._reverse) == 20
