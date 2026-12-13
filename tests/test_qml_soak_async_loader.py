"""Verify Loader cancellation before a replacement editor becomes discoverable."""

import time
from pathlib import Path

import pytest

from qtpy_mcp.probe._qt import QT_BINDING, QtCore, QtWidgets, native
from qtpy_mcp.probe.finder import SemanticFinder
from qtpy_mcp.probe.interactor import Interactor
from qtpy_mcp.probe.ref_registry import RefRegistry
from tests.qml_core_support import has_quick

pytestmark = [
    pytest.mark.qt,
    pytest.mark.skipif(QT_BINDING != "PySide6" or not has_quick(), reason="requires PySide6 Quick"),
]


def test_cancelled_async_loader_editor_does_not_supply_a_ref(qapp: QtWidgets.QApplication) -> None:
    view = native("QtQuick").QQuickView()
    controller = native("QtQml").QQmlIncubationController()
    view.engine().setIncubationController(controller)
    path = Path(__file__).resolve().parent / "fixtures" / "qml" / "soak_async_loader.qml"
    view.setSource(QtCore.QUrl.fromLocalFile(str(path)))
    view.show()
    root = view.rootObject()
    assert root is not None, view.errors()
    refs = RefRegistry()
    actor = Interactor(refs)
    finder = SemanticFinder(refs)
    panel = refs.register(root)

    def load(key: str, fail: bool = False) -> None:
        actor.invoke_slot(panel, "loadEditor", [key, fail])

    def await_incubation() -> None:
        deadline = time.monotonic() + 5
        while controller.incubatingObjectCount() == 0:
            assert time.monotonic() < deadline, "async compilation never reached incubation"
            qapp.processEvents()
            time.sleep(0.001)
        assert root.property("statusCode") == 2
        assert controller.incubatingObjectCount() == 1

    def drain() -> None:
        deadline = time.monotonic() + 5
        while root.property("statusCode") == 2:
            assert time.monotonic() < deadline, "Loader did not leave Loading"
            controller.incubateFor(25)
            qapp.processEvents()
            time.sleep(0.001)

    def read_editor() -> tuple[str, QtCore.QObject]:
        hits = finder.find(object_name="asyncEditor", min_score=1.0, root_ref=panel)["widgets"]
        assert len(hits) == 1, hits
        ref = hits[0]["ref"]
        editor = refs.resolve_or_raise(ref)
        assert isinstance(editor, QtCore.QObject)
        return ref, editor

    try:
        load("A")
        await_incubation()
        load("B")
        await_incubation()
        actor.invoke_slot(panel, "unloadEditor")
        assert root.property("statusCode") == 0
        assert controller.incubatingObjectCount() == 0
        assert root.property("loadedKeys") == ""

        load("A")
        drain()
        assert root.property("statusCode") == 1
        old_ref, editor = read_editor()
        assert editor.property("modelKey") == "A"
        assert editor.property("birth") == 3

        load("broken", fail=True)
        drain()
        assert root.property("statusCode") == 3
        qapp.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        with pytest.raises(ValueError, match="no longer exists"):
            refs.resolve_or_raise(old_ref)
        assert finder.find(object_name="asyncEditor", min_score=1.0, root_ref=panel)["count"] == 0

        load("B")
        drain()
        assert root.property("statusCode") == 1
        assert root.property("loadedKeys") == "A;B;"
        new_ref, replacement = read_editor()
        assert new_ref != old_ref
        assert replacement.property("modelKey") == "B"
        assert replacement.property("birth") == 5
    finally:
        refs.clear()
        view.close()
        view.deleteLater()
        qapp.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
