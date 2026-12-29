"""Synchronous mutation must respect QObject affinity."""

from collections.abc import Callable

import pytest

from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._qt import QtCore, QtWidgets
from qtpy_mcp.probe.interactor import Interactor
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.slots import invoke

pytestmark = pytest.mark.qt


class Worker(QtCore.QObject):
    """A QObject that can be renamed through a slot."""

    @QtCore.Slot(str)
    def rename(self, name: str) -> None:
        """Set the object name."""
        self.setObjectName(name)


def _assert_refused(call: Callable[[], object]) -> None:
    with pytest.raises(ValueError, match="owning Qt thread"):
        call()


@pytest.mark.parametrize("operation", ["set_property", "invoke_slot", "qml_property", "invoke"])
def test_worker_object_rejects_mutation_from_gui_thread(
    qapp: QtWidgets.QApplication, operation: str
) -> None:
    """Worker object rejects mutation from GUI thread."""
    worker = Worker()
    thread = QtCore.QThread()
    worker.moveToThread(thread)
    thread.finished.connect(worker.deleteLater)
    thread.start()
    registry = RefRegistry()
    ref = registry.register(worker)
    actor = Interactor(registry)
    calls: dict[str, Callable[[], object]] = {
        "set_property": lambda: actor.set_property(ref, "objectName", "changed"),
        "invoke_slot": lambda: actor.invoke_slot(ref, "rename", ["changed"]),
        "qml_property": lambda: _quick.write_property(worker, "objectName", "changed"),
        "invoke": lambda: invoke(worker, "rename", ["changed"]),
    }

    try:
        _assert_refused(calls[operation])
    finally:
        thread.quit()
        assert thread.wait(2000), "worker thread failed to stop"
        registry.clear()


def test_gui_thread_object_remains_mutable(qapp: QtWidgets.QApplication) -> None:
    """GUI thread object remains mutable."""
    worker = Worker()
    registry = RefRegistry()
    ref = registry.register(worker)
    actor = Interactor(registry)
    assert actor.set_property(ref, "objectName", "first")["ok"]
    actor.invoke_slot(ref, "rename", ["second"])
    assert "second" == worker.objectName()
    assert "third" == _quick.write_property(worker, "objectName", "third")
