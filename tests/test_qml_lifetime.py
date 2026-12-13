"""Check expired and destroyed refs independently of scene timing."""

from pathlib import Path

import pytest

from qtpy_mcp.probe._qt import QtCore, QtWidgets, native
from qtpy_mcp.probe.ref_registry import RefRegistry
from tests.qml_core_support import has_quick

pytestmark = [
    pytest.mark.qt,
    pytest.mark.skipif(not has_quick(), reason="Qt Quick is unavailable"),
]


def test_loader_replacement_keeps_expired_and_destroyed_refs_distinct(
    qapp: QtWidgets.QApplication,
) -> None:
    view = native("QtQuick").QQuickView()
    source = Path(__file__).parent / "fixtures" / "qml" / "lifetime.qml"
    view.setSource(QtCore.QUrl.fromLocalFile(str(source.resolve())))
    root = view.rootObject()
    assert root is not None, view.errors()

    registry = RefRegistry()
    first = root.findChild(QtCore.QObject, "loadedChild")
    assert first is not None
    assert first.property("modelKey") == 1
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
    assert destroyed == [True]
    assert registry.generation == generation
    assert root.property("destroyedCount") == 1
    with pytest.raises(ValueError, match="no longer exists"):
        registry.resolve_or_raise(doomed)

    assert root.setProperty("generation", 2)
    replacement = root.findChild(QtCore.QObject, "loadedChild")
    assert replacement is not None
    assert replacement.property("modelKey") == 2
    fresh = registry.register(replacement)
    assert fresh not in (expired, doomed)
    assert registry.resolve_or_raise(fresh) is replacement
    assert root.property("lastActivated") == 0
    registry.clear()
    view.close()
