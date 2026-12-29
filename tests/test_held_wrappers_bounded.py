"""The registry's held wrappers stay bounded across repeated tool calls."""

from collections.abc import Iterator

import pytest

from qtpy_mcp.client import InProcessQtClient
from qtpy_mcp.probe import ref_registry
from qtpy_mcp.probe._qt import QtWidgets
from qtpy_mcp.probe.ref_registry import RefRegistry
from tests.qml_core_support import has_quick, load_view, pump

pytestmark = pytest.mark.qt

_CALLS = 30


@pytest.fixture
def qt_client(qapp: QtWidgets.QApplication) -> Iterator[InProcessQtClient]:
    """Provide an in-process client and close it afterwards."""
    client = InProcessQtClient.create()

    yield client
    client.close()


@pytest.mark.skipif(not has_quick(), reason="Qt Quick unavailable")
def test_repeated_qml_input_does_not_grow_held(qt_client: InProcessQtClient) -> None:
    """Repeated QML input holds at most two extra objects."""
    view = load_view("background_item.qml")
    pump(100)
    registry = qt_client.probe._registry
    root = registry.register(view)
    found = qt_client.call("find_semantic", object_name="button", root_ref=root)
    button = found["widgets"][0]["ref"]
    qt_client.call("click", ref=button)
    baseline = len(registry._held)

    for _ in range(_CALLS):
        qt_client.call("click", ref=button)
        qt_client.call("drag", source=button, delta=[5, 5])
        pump(10)

    assert len(registry._held) <= baseline + 2
    view.close()
    view.deleteLater()
    pump(20)


def test_repeated_widget_calls_do_not_grow_held(
    qt_client: InProcessQtClient, qapp: QtWidgets.QApplication
) -> None:
    """Repeated widget calls hold at most two extra objects."""
    window = QtWidgets.QLineEdit()
    window.setObjectName("field")
    window.show()
    registry = qt_client.probe._registry
    root = registry.register(window)
    qt_client.call("click", ref=root)
    baseline = len(registry._held)

    for _ in range(_CALLS):
        qt_client.call("find_widget", root_ref=root, object_name="field")
        qt_client.call("keys", ref=root, keys="Ctrl+A")
        qt_client.call("click", ref=root)
        qt_client.call("screenshot", ref=root)

    assert len(registry._held) <= baseline + 2
    window.close()


def test_hold_caps_with_oldest_first_eviction(monkeypatch: pytest.MonkeyPatch) -> None:
    """Past the cap, the oldest held object is dropped and the newest kept."""
    monkeypatch.setattr(ref_registry, "_MAX_HELD", 20)
    registry = RefRegistry()
    objects = [object() for _ in range(100)]

    for obj in objects:
        registry.hold(obj)

    assert len(registry._held) <= 20
    assert id(objects[-1]) in registry._held
    assert id(objects[0]) not in registry._held
