"""Check expired and destroyed refs independently of scene timing."""

from pathlib import Path

import pytest

from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._qt import QtCore, QtWidgets, native
from qtpy_mcp.probe._quick_protocols import QtObjectLike
from qtpy_mcp.probe.interactor import Interactor
from qtpy_mcp.probe.introspector import Introspector
from qtpy_mcp.probe.ref_registry import RefRegistry
from tests.qml_core_support import LoadedView, has_quick

pytestmark = [
    pytest.mark.qt,
    pytest.mark.skipif(not has_quick(), reason="Qt Quick is unavailable"),
]


def test_loader_replacement_keeps_expired_and_destroyed_refs_distinct(
    qapp: QtWidgets.QApplication,
) -> None:
    """Loader replacement keeps expired and destroyed refs distinct."""
    view: LoadedView = native("QtQuick").QQuickView()
    source = Path(__file__).parent / "fixtures" / "qml" / "lifetime.qml"
    view.setSource(QtCore.QUrl.fromLocalFile(str(source.resolve())))
    root = view.rootObject()
    assert root is not None, view.errors()

    registry = RefRegistry()
    first = _quick.as_qobject(root).findChild(QtCore.QObject, "loadedChild")
    assert first is not None
    assert 1 == first.property("modelKey")
    expired = registry.register(first)
    registry.clear()
    generation = registry.generation
    doomed = registry.register(first)
    assert expired != doomed

    with pytest.raises(ValueError, match="expired"):
        registry.resolve_or_raise(expired)

    destroyed: list[bool] = []
    first.destroyed.connect(lambda: destroyed.append(True))
    assert root.setProperty("generation", 0)
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    qapp.processEvents()
    assert [True] == destroyed
    assert registry.generation == generation
    assert 1 == root.property("destroyedCount")

    with pytest.raises(ValueError, match="no longer exists"):
        registry.resolve_or_raise(doomed)

    assert root.setProperty("generation", 2)
    replacement = _quick.as_qobject(root).findChild(QtCore.QObject, "loadedChild")
    assert replacement is not None
    assert 2 == replacement.property("modelKey")
    fresh = registry.register(replacement)
    assert fresh not in (expired, doomed)
    assert registry.resolve_or_raise(fresh) is replacement
    assert 0 == root.property("lastActivated")
    registry.clear()
    view.close()


def _expect_second_ref_alive(
    registry: RefRegistry, second: QtCore.QObject, second_ref: str
) -> None:
    """Expect second ref alive."""
    assert registry.resolve_or_raise(second_ref) is second
    assert isinstance(second, QtCore.QObject)
    assert second.setProperty("generation", 3)


def test_late_engines_with_duplicate_names_keep_independent_refs(
    qapp: QtWidgets.QApplication,
) -> None:
    """Late engines with duplicate names keep independent refs."""
    registry = RefRegistry()
    inspector = Introspector(registry)
    source = Path(__file__).parent / "fixtures" / "qml" / "lifetime.qml"
    url = QtCore.QUrl.fromLocalFile(str(source.resolve()))
    assert 0 == inspector.find_widget(object_name="loadedChild", visible_only=False)["count"]
    first_engine = native("QtQml").QQmlEngine()
    first_view = native("QtQuick").QQuickView(first_engine, None)
    first_view.setSource(url)
    first = first_view.rootObject()
    assert first is not None, first_view.errors()
    first_view.show()
    qapp.processEvents()
    first_ref = registry.register(first)

    second_engine = native("QtQml").QQmlEngine()
    second_view = native("QtQuick").QQuickView(second_engine, None)
    second_view.setSource(url)
    second = second_view.rootObject()
    assert second is not None, second_view.errors()
    second_view.show()
    qapp.processEvents()
    second_ref = registry.register(second)
    found = inspector.find_widget(object_name="loadedChild", visible_only=False)
    assert 2 == found["count"]

    for root_ref in (first_ref, second_ref):
        scoped = inspector.find_widget(
            object_name="loadedChild", visible_only=False, root_ref=root_ref
        )
        assert 1 == scoped["count"]

    assert first.setProperty("generation", 0)
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    qapp.processEvents()
    assert 1 == inspector.find_widget(object_name="loadedChild", visible_only=False)["count"]
    assert 1 == second.property("generation")

    first_view.close()
    first_view.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    first_engine.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)

    with pytest.raises(ValueError, match="no longer exists"):
        registry.resolve_or_raise(first_ref)

    _expect_second_ref_alive(registry, second, second_ref)
    child = second.findChild(QtCore.QObject, "loadedChild")
    assert child is not None
    assert 3 == child.property("modelKey")
    second_view.close()
    second_view.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    second_engine.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    registry.clear()


def _show_lifetime_view() -> LoadedView:
    """Show lifetime view."""
    view: LoadedView = native("QtQuick").QQuickView()
    source = Path(__file__).parent / "fixtures" / "qml" / "lifetime.qml"
    view.setSource(QtCore.QUrl.fromLocalFile(str(source.resolve())))
    view.show()

    return view


def _expect_old_delegate_identity(delegate: object, root: QtObjectLike) -> None:
    """Expect old delegate identity."""
    assert isinstance(delegate, QtCore.QObject)
    assert 22 == delegate.property("modelKey")
    assert 11 == root.property("lastActivated")


def _expect_same_delegate(current: object, delegate: QtCore.QObject) -> None:
    """Expect same delegate."""
    assert current is delegate
    assert isinstance(current, QtCore.QObject)
    assert 22 == current.property("modelKey")


def test_live_delegate_ref_reports_changed_model_identity(qapp: QtWidgets.QApplication) -> None:
    """Live delegate ref reports changed model identity."""
    view = _show_lifetime_view()
    qapp.processEvents()
    root = view.rootObject()
    assert root is not None, view.errors()
    visual_list = _quick.as_qobject(root).findChild(QtCore.QObject, "identityList")
    assert visual_list is not None
    delegate = visual_list.property("currentItem")
    assert delegate is not None
    registry = RefRegistry()
    actor = Interactor(registry)
    ref = registry.register(delegate)
    root_ref = registry.register(root)
    assert 11 == delegate.property("modelKey")
    actor.invoke_slot(ref, "activate")
    assert 11 == root.property("lastActivated")
    actor.invoke_slot(root_ref, "changeRowKey", [22])
    qapp.processEvents()
    assert registry.resolve_or_raise(ref) is delegate
    _expect_old_delegate_identity(delegate, root)
    # Resolve the current row by its key before issuing the next action.
    current = visual_list.property("currentItem")
    _expect_same_delegate(current, delegate)
    actor.invoke_slot(registry.register(current), "activate")
    assert 22 == root.property("lastActivated")
    registry.clear()
    view.close()
    view.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


@pytest.mark.slow
def test_one_hundred_view_lifecycles_expire_their_refs(qapp: QtWidgets.QApplication) -> None:
    """One hundred view lifecycles expire their refs."""
    source = Path(__file__).parent / "fixtures" / "qml" / "lifetime.qml"
    url = QtCore.QUrl.fromLocalFile(str(source.resolve()))
    registry = RefRegistry()
    destroyed: list[bool] = []

    for cycle in range(100):
        view = native("QtQuick").QQuickView()
        view.setSource(url)
        root = view.rootObject()
        assert root is not None, (cycle, view.errors())
        root.destroyed.connect(lambda: destroyed.append(True))
        ref = registry.register(root)
        assert root.setProperty("lastActivated", cycle)
        assert root.property("lastActivated") == cycle
        view.show()
        qapp.processEvents()
        view.close()
        view.deleteLater()
        QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        qapp.processEvents()

        with pytest.raises(ValueError, match="no longer exists"):
            registry.resolve_or_raise(ref)

        registry.clear()
        assert 0 == len(registry)
        assert len(destroyed) == cycle + 1
