"""A timer destroys the target while a wait loop is spinning the event loop.

The auto-wait before an action (and ``wait_for``) pumps events; a timer that deletes the
target then used to surface as a raw "C++ object already deleted" ``RuntimeError`` (or a full
timeout) instead of the stale-ref error every other tool gives.
"""

from __future__ import annotations

import pytest

from qtpy_mcp.json_types import JsonObject
from qtpy_mcp.probe import Probe
from qtpy_mcp.probe._qt import QtCore, QtWidgets
from tests.qml_core_support import has_quick, load_view

pytestmark = pytest.mark.qt

_STALE = "no longer exists"


def _ref_of(probe: Probe, object_name: str) -> str:
    found = probe._dispatch_guarded(
        "find_widget", {"object_name": object_name, "visible_only": False}
    )
    assert isinstance(found, dict)
    widgets = found["widgets"]
    assert isinstance(widgets, list) and widgets
    ref = widgets[0]["ref"]
    assert isinstance(ref, str)

    return ref


def _close(qapp: QtWidgets.QApplication, probe: Probe) -> None:
    probe.shutdown()
    probe.setParent(None)
    probe.deleteLater()
    qapp.processEvents()


@pytest.mark.parametrize(
    ("method", "params"),
    [
        ("click", {}),
        ("type_text", {"text": "x"}),
        ("wait_for", {"condition": "enabled", "timeout_ms": 1500}),
    ],
)
def test_widget_deleted_during_a_wait_reports_a_stale_ref(
    qapp: QtWidgets.QApplication, method: str, params: JsonObject
) -> None:
    """Widget deleted during a wait reports a stale ref."""
    probe = Probe(qapp)
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    window = QtWidgets.QWidget()
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    button = QtWidgets.QPushButton("victim", window)
    button.setObjectName("victim")
    button.setEnabled(False)
    window.show()

    try:
        ref = _ref_of(probe, "victim")
        QtCore.QTimer.singleShot(100, button.deleteLater)

        with pytest.raises(ValueError, match=_STALE):
            probe._dispatch_guarded(method, {"ref": ref, **params})
    finally:
        window.close()
        window.deleteLater()
        _close(qapp, probe)


@pytest.mark.skipif(not has_quick(), reason="binding has no QtQuick")
@pytest.mark.parametrize(
    ("method", "params"),
    [
        ("click", {}),
        ("wait_for", {"condition": "enabled", "timeout_ms": 1500}),
    ],
)
def test_quick_item_destroyed_during_a_wait_reports_a_stale_ref(
    qapp: QtWidgets.QApplication, method: str, params: JsonObject
) -> None:
    """Quick item destroyed during a wait reports a stale ref."""
    probe = Probe(qapp)
    view = load_view("destroyed_target.qml")

    try:
        ref = _ref_of(probe, "victim")
        loader = view.rootObject().findChild(QtCore.QObject, "loader")
        assert loader is not None
        QtCore.QTimer.singleShot(100, lambda: loader.setProperty("active", False))

        with pytest.raises(ValueError, match=_STALE):
            probe._dispatch_guarded(method, {"ref": ref, **params})
    finally:
        view.close()
        view.deleteLater()
        _close(qapp, probe)
