"""Ref-taking probe methods reject expired and destroyed QML refs at dispatch."""

from pathlib import Path

import pytest

from qtpy_mcp.client import InProcessQtClient
from qtpy_mcp.client.errors import QtClientError
from qtpy_mcp.json_types import JsonObject
from qtpy_mcp.probe._qt import QtCore, QtWidgets, native
from tests.qml_core_support import has_quick

pytestmark = [
    pytest.mark.qt,
    pytest.mark.skipif(not has_quick(), reason="Qt Quick is unavailable"),
]

# Each operation supplies its other required arguments. The dispatch guard must reject
# invalid lifetimes before any capability inspects a native object or sends an event.
OPERATIONS: list[tuple[str, JsonObject]] = [
    ("widget_details", {}),
    ("get_text", {}),
    ("set_property", {"property_name": "opacity", "value": 0.5}),
    ("invoke_slot", {"method_name": "activate"}),
    ("screenshot", {}),
    ("screenshot_annotated", {}),
    ("signals", {}),
    ("mouse", {"action": "click"}),
    ("scroll", {"dy": 1}),
    ("keys", {"keys": "A"}),
    ("focus", {"action": "set"}),
    ("click", {}),
    ("set_value", {"value": 5}),
    ("highlight", {}),
    ("qml_property", {"action": "get", "name": "modelKey"}),
    ("timing_paint_time", {}),
    ("expect", {"kind": "property", "property_name": "modelKey", "value": 1}),
    ("wait_for", {"condition": "property_equals", "property_name": "modelKey", "value": 1}),
]


@pytest.mark.parametrize("state", ["expired", "destroyed"])
def test_ref_taking_operations_report_qml_lifetime(
    qapp: QtWidgets.QApplication, state: str
) -> None:
    """Ref taking operations report QML lifetime."""
    view = native("QtQuick").QQuickView()
    path = Path(__file__).parent / "fixtures" / "qml" / "lifetime.qml"
    view.setSource(QtCore.QUrl.fromLocalFile(str(path.resolve())))
    root = view.rootObject()
    assert root is not None, view.errors()
    child = root.findChild(QtCore.QObject, "loadedChild")
    assert child is not None

    with InProcessQtClient.create() as client:
        ref = client.probe._registry.register(child)

        if state == "expired":
            client.probe._registry.clear()
        else:
            assert root.setProperty("generation", 0)
            QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
            qapp.processEvents()

        message = "expired" if state == "expired" else "no longer exists"

        for method, params in OPERATIONS:
            with pytest.raises(QtClientError, match=message):
                client.call(method, ref=ref, **params)

        root_operations: list[tuple[str, JsonObject]] = [
            ("snapshot", {}),
            ("object_tree", {}),
            ("find_widget", {"object_name": "loadedChild"}),
        ]

        for method, params in root_operations:
            with pytest.raises(QtClientError, match=message):
                client.call(method, root_ref=ref, **params)

        live_ref = client.probe._registry.register(root)

        for target in (ref, {"ref": ref}):
            with pytest.raises(QtClientError, match=message):
                client.call("drag", source=live_ref, target=target)

            with pytest.raises(QtClientError, match=message):
                client.call("drag", source=target, target=live_ref)

            with pytest.raises(QtClientError, match=message):
                client.call("drop", target=target, text="payload")

    view.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
