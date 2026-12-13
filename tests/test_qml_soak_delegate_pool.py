"""Use Qt Quick's actual reuse pool to test logical record identity."""

import time
from collections.abc import Callable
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


def _wait(app: QtWidgets.QApplication, condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 3
    while not condition():
        assert time.monotonic() < deadline, "Quick delegate never reached the expected state"
        app.processEvents()
        time.sleep(0.001)


def test_recycled_delegate_requires_reacquiring_the_record_key(
    qapp: QtWidgets.QApplication,
) -> None:
    view = native("QtQuick").QQuickView()
    path = Path(__file__).resolve().parent / "fixtures" / "qml" / "soak_delegate_pool.qml"
    view.setSource(QtCore.QUrl.fromLocalFile(str(path)))
    view.show()
    refs = RefRegistry()
    finder = SemanticFinder(refs)
    actor = Interactor(refs)
    root = view.rootObject()
    assert root is not None, view.errors()
    root_ref = refs.register(root)

    def ref_for_key(key: int) -> str:
        matches = finder.find(object_name=f"record_{key}", min_score=1.0)["widgets"]
        assert len(matches) == 1, matches
        return matches[0]["ref"]

    try:
        _wait(qapp, lambda: finder.find(object_name="record_10001", min_score=1.0)["count"] == 1)
        old_ref = ref_for_key(10001)
        delegate = refs.resolve_or_raise(old_ref)
        assert isinstance(delegate, QtCore.QObject)
        birth = delegate.property("birth")
        assert isinstance(birth, int) and birth > 0
        actor.invoke_slot(old_ref, "activate")
        assert root.property("activatedKey") == 10001

        for row in range(10, 60):
            actor.invoke_slot(root_ref, "scrollTo", [row])
            qapp.processEvents()
            if delegate.property("reused") > 0:
                break
        assert delegate.property("pooled") > 0
        assert delegate.property("reused") > 0
        assert delegate.property("birth") == birth
        assert refs.resolve_or_raise(old_ref) is delegate
        rebound_key = delegate.property("modelKey")
        assert isinstance(rebound_key, int) and rebound_key != 10001
        assert root.property("activationCount") == 1
        actor.invoke_slot(old_ref, "activate")
        assert root.property("activatedKey") == rebound_key
        assert root.property("activationCount") == 2

        actor.invoke_slot(root_ref, "scrollTo", [0])
        _wait(qapp, lambda: finder.find(object_name="record_10001", min_score=1.0)["count"] == 1)
        current_ref = ref_for_key(10001)
        actor.invoke_slot(current_ref, "activate")
        assert root.property("activatedKey") == 10001
        assert root.property("activationCount") == 3
    finally:
        refs.clear()
        view.close()
        view.deleteLater()
        qapp.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
