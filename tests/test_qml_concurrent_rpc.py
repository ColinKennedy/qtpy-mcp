"""Multiple independent clients drive one Qt Quick scene through real TCP RPC."""

import json
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from qtpy_mcp.json_types import JsonObject, as_json_object
from qtpy_mcp.probe._qt import QtCore, QtWidgets, native
from qtpy_mcp.probe.interactor import Interactor
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.rpc_server import JsonRpcServer
from tests.qml_core_support import has_quick

pytestmark = [
    pytest.mark.qt,
    pytest.mark.requires_socket,
    pytest.mark.skipif(not has_quick(), reason="Qt Quick is unavailable"),
]


@pytest.mark.slow
def test_concurrent_clients_mutate_qml_on_the_gui_thread(qapp: QtWidgets.QApplication) -> None:
    """Concurrent clients mutate QML on the GUI thread."""
    view = native("QtQuick").QQuickView()
    path = Path(__file__).parent / "fixtures" / "qml" / "lifetime.qml"
    view.setSource(QtCore.QUrl.fromLocalFile(str(path.resolve())))
    root = view.rootObject()
    assert root is not None, view.errors()
    registry = RefRegistry()
    ref = registry.register(root)
    actor = Interactor(registry)
    observed: list[int] = []

    def _handler(method: str, params: JsonObject) -> int:
        """Answer one RPC request on the GUI thread."""
        assert QtCore.QThread.currentThread() == qapp.thread()
        assert "set" == method
        value = params["value"]
        assert isinstance(value, int)
        name = f"client_{value // 100}"
        actor.set_property(ref, name, value)
        assert root.property(name) == value
        observed.append(value)

        return value

    server = JsonRpcServer(_handler)
    assert server.start(0)
    port = server.port()

    def client(index: int) -> list[int]:
        """Send this client's requests and collect the replies."""
        replies: list[int] = []

        for iteration in range(10):
            # Reconnect repeatedly, including several clients arriving together.
            value = index * 100 + iteration

            with socket.create_connection(("127.0.0.1", port), timeout=5) as conn:
                payload = {
                    "jsonrpc": "2.0",
                    "method": "set",
                    "params": {"value": value},
                    "id": value,
                }
                conn.sendall(json.dumps(payload).encode() + b"\n")

                with conn.makefile("rb") as reader:
                    reply = json.loads(reader.readline())

                assert reply["id"] == value
                assert "result" in reply, reply
                assert reply["result"] == value
                replies.append(value)

        return replies

    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = [pool.submit(client, index) for index in range(6)]
        deadline = time.monotonic() + 20

        while not all(future.done() for future in futures) and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.001)

        assert all(future.done() for future in futures), "concurrent RPC calls stalled"
        expected = [value for future in futures for value in future.result()]

    assert sorted(observed) == sorted(expected)
    assert 60 == len(set(observed))
    server._server.close()
    server.deleteLater()
    registry.clear()
    view.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def test_second_client_destroys_target_during_a_property_wait(
    qapp: QtWidgets.QApplication,
) -> None:
    """Second client destroys target during a property wait."""
    view = native("QtQuick").QQuickView()
    path = Path(__file__).parent / "fixtures" / "qml" / "lifetime.qml"
    view.setSource(QtCore.QUrl.fromLocalFile(str(path.resolve())))
    root = view.rootObject()
    assert root is not None, view.errors()
    target = root.findChild(QtCore.QObject, "loadedChild")
    assert target is not None
    registry = RefRegistry()
    ref = registry.register(target)
    actor = Interactor(registry)
    waiting = threading.Event()
    destroyed: list[bool] = []
    target.destroyed.connect(lambda: destroyed.append(True))

    def _handler(method: str, params: JsonObject) -> object:
        """Answer one RPC request on the GUI thread."""
        if method == "wait":
            waiting.set()

            return actor.wait_for(
                "property_equals", ref=ref, property_name="modelKey", value=999, timeout_ms=3000
            )

        if method == "destroy":
            assert root.setProperty("generation", 0)
            QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
            assert [True] == destroyed

            return "destroyed"

        assert "ping" == method

        return "alive"

    server = JsonRpcServer(_handler)
    assert server.start(0)
    port = server.port()

    def request(method: str) -> JsonObject:
        """Send one RPC request and return the reply."""
        with socket.create_connection(("127.0.0.1", port), timeout=5) as conn:
            payload = {"jsonrpc": "2.0", "method": method, "id": method}
            conn.sendall(json.dumps(payload).encode() + b"\n")

            with conn.makefile("rb") as reader:
                return as_json_object(json.loads(reader.readline()))

    def destroy_after_wait_started() -> JsonObject:
        """Request destruction once the property wait is running."""
        assert waiting.wait(3), "property wait never started"

        return request("destroy")

    with ThreadPoolExecutor(max_workers=2) as pool:
        wait_reply = pool.submit(request, "wait")
        destroy_reply = pool.submit(destroy_after_wait_started)
        deadline = time.monotonic() + 8

        while not (wait_reply.done() and destroy_reply.done()) and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.001)

        assert wait_reply.done() and destroy_reply.done(), "nested RPC wait stalled"
        assert "destroyed" == destroy_reply.result()["result"]
        failure = wait_reply.result()
        assert "no longer exists" in str(failure), failure
        ping = pool.submit(request, "ping")
        deadline = time.monotonic() + 5

        while not ping.done() and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.001)

        assert ping.done()
        assert "alive" == ping.result()["result"]

    assert 0 == registry.generation
    server._server.close()
    server.deleteLater()
    registry.clear()
    view.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
