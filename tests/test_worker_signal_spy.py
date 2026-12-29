"""Verify signal spy callbacks and bounded retention for worker-thread senders."""

import threading
import time
from collections.abc import Iterator

import pytest

from qtpy_mcp.json_types import JSON
from qtpy_mcp.probe import app_control
from qtpy_mcp.probe._qt import QtCore, QtWidgets
from qtpy_mcp.probe.app_control import _SPY_MAX_EVENTS, AppControl
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.reply_types import SpyReadReply

pytestmark = pytest.mark.qt


class Emitter(QtCore.QObject):
    """Emits values from a worker thread."""

    value = QtCore.Signal(int)
    finished = QtCore.Signal()

    @QtCore.Slot()
    def emit_values(self) -> None:
        """Emit more values than the spy keeps."""
        for index in range(_SPY_MAX_EVENTS + 100):
            self.value.emit(index)

        self.finished.emit()


@pytest.fixture
def emitter(qapp: QtWidgets.QApplication) -> Iterator[Emitter]:
    """An emitter living on a worker thread."""
    worker = Emitter()
    thread = QtCore.QThread()
    worker.moveToThread(thread)
    thread.finished.connect(worker.deleteLater)
    thread.start()

    try:
        yield worker
    finally:
        thread.quit()
        assert thread.wait(3000), "signal sender thread failed to stop"


def _expect_bounded_events(captured: SpyReadReply) -> None:
    """Expect bounded events."""
    assert 100 == captured["dropped"]
    assert len(captured["events"]) == _SPY_MAX_EVENTS
    assert [100] == captured["events"][0]["args"]


def test_worker_signal_spy_records_on_gui_thread_and_disconnects(
    qapp: QtWidgets.QApplication, emitter: Emitter, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Worker signal spy records on GUI thread and disconnects."""
    callback_threads: list[bool] = []
    original = app_control._plain

    def record(value: object) -> JSON:
        """Note the call, then run the original."""
        callback_threads.append(QtCore.QThread.currentThread() == qapp.thread())

        return original(value)

    monkeypatch.setattr(app_control, "_plain", record)
    completed = threading.Event()
    emitter.finished.connect(completed.set, QtCore.Qt.ConnectionType.DirectConnection)
    registry = RefRegistry()
    ref = registry.register(emitter)
    control = AppControl(registry)
    spy_id = control.spy_start(ref, "value")["spy_id"]
    QtCore.QMetaObject.invokeMethod(
        emitter, "emit_values", QtCore.Qt.ConnectionType.QueuedConnection
    )
    deadline = time.monotonic() + 5

    while len(callback_threads) < _SPY_MAX_EVENTS + 100 and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.001)

    assert len(callback_threads) == _SPY_MAX_EVENTS + 100
    assert all(callback_threads), "spy mutated its event buffer from a worker thread"
    captured = control.spy_read(spy_id)
    _expect_bounded_events(captured)
    assert [_SPY_MAX_EVENTS + 99] == captured["events"][-1]["args"]
    assert control.spy_stop(spy_id) == captured
    before = len(callback_threads)
    completed.clear()
    QtCore.QMetaObject.invokeMethod(
        emitter, "emit_values", QtCore.Qt.ConnectionType.QueuedConnection
    )
    assert completed.wait(3), "worker did not finish after the spy stopped"
    qapp.processEvents()
    assert len(callback_threads) == before
    registry.clear()


def test_stopping_spy_discards_queued_worker_events(
    qapp: QtWidgets.QApplication, emitter: Emitter, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stopping spy discards queued worker events."""
    recorded: list[object] = []
    original = app_control._plain

    def record(value: object) -> JSON:
        """Note the call, then run the original."""
        recorded.append(value)

        return original(value)

    monkeypatch.setattr(app_control, "_plain", record)
    completed = threading.Event()
    emitter.finished.connect(completed.set, QtCore.Qt.ConnectionType.DirectConnection)
    registry = RefRegistry()
    control = AppControl(registry)
    spy_id = control.spy_start(registry.register(emitter), "value")["spy_id"]
    QtCore.QMetaObject.invokeMethod(
        emitter, "emit_values", QtCore.Qt.ConnectionType.QueuedConnection
    )
    assert completed.wait(3), "worker did not finish emitting"
    assert [] == recorded
    assert [] == control.spy_stop(spy_id)["events"]
    qapp.processEvents()
    assert [] == recorded, "stopped spy recorded a queued callback"
    registry.clear()
