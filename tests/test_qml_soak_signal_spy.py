"""Bound signal storage when a QML signal is shadowed by a Python method."""

import pytest

from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._qt import QT_BINDING, QtCore, QtWidgets, is_valid_wrapper
from qtpy_mcp.probe.app_control import _SPY_MAX_EVENTS, AppControl, _QmlSpy, _signal_of
from qtpy_mcp.probe.interactor import Interactor
from qtpy_mcp.probe.ref_registry import RefRegistry
from tests.qml_core_support import has_quick, load_view

pytestmark = [
    pytest.mark.qt,
    pytest.mark.skipif(QT_BINDING != "PySide6" or not has_quick(), reason="requires PySide6 Quick"),
]


def test_qml_spy_bounds_storage_and_stops_after_sender_destruction(
    qapp: QtWidgets.QApplication,
) -> None:
    """QML spy bounds storage and stops after sender destruction."""
    view = load_view("soak_signal_spy.qml")
    root = view.rootObject()
    assert root is not None, view.errors()
    emitter = _quick.as_qobject(root).findChild(QtCore.QObject, "emitter")
    assert emitter is not None
    name = "dumpObjectTree"
    assert _signal_of(emitter, name) is None
    refs = RefRegistry()
    control = AppControl(refs)
    actor = Interactor(refs)
    ref = refs.register(emitter)
    root_ref = refs.register(root)
    started = control.spy_start(ref, name)
    assert started["qml"] is True
    spy_id = started["spy_id"]
    spy = control._spies[spy_id]
    burst = _SPY_MAX_EVENTS * 5

    try:
        for block in range(3):
            actor.invoke_slot(ref, "emitBurst", [block * burst, burst])
            read = control.spy_read(spy_id, clear=True)
            expected = range((block + 1) * burst - _SPY_MAX_EVENTS, (block + 1) * burst)
            assert [event["args"] for event in read["events"]] == [
                [index, f"qml-payload-{index}"] for index in expected
            ]
            assert read["dropped"] == (block + 1) * (burst - _SPY_MAX_EVENTS)
            assert [] == control.spy_read(spy_id)["events"]

        actor.invoke_slot(ref, "emitBurst", [3 * burst, 1])
        actor.invoke_slot(root_ref, "unload")
        qapp.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        assert not is_valid_wrapper(emitter)
        native_history = (
            spy._spy.count() if isinstance(spy, _QmlSpy) and spy._spy is not None else 0
        )
        assert native_history <= _SPY_MAX_EVENTS, (
            f"native capture still retained {native_history} emissions after three clears"
        )
        stopped = control.spy_stop(spy_id)
        assert ([[3 * burst, f"qml-payload-{3 * burst}"]]) == [
            event["args"] for event in stopped["events"]
        ]
    finally:
        view.close()
        view.deleteLater()
        qapp.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
        refs.clear()
