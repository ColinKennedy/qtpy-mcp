"""Multiple independent clients drive one Qt Quick scene through real TCP RPC."""

import json
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from qtpy_mcp.json_types import JsonObject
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


def test_concurrent_clients_mutate_qml_on_the_gui_thread(qapp: QtWidgets.QApplication) -> None:
    view = native("QtQuick").QQuickView()
    path = Path(__file__).parent / "fixtures" / "qml" / "lifetime.qml"
    view.setSource(QtCore.QUrl.fromLocalFile(str(path.resolve())))
    root = view.rootObject()
    assert root is not None, view.errors()
    registry = RefRegistry()
    ref = registry.register(root)
    actor = Interactor(registry)
    observed: list[int] = []

    def handler(method: str, params: JsonObject) -> int:
        assert QtCore.QThread.currentThread() == qapp.thread()
        assert method == "set"
        value = params["value"]
        assert isinstance(value, int)
        name = f"client_{value // 100}"
        actor.set_property(ref, name, value)
        assert root.property(name) == value
        observed.append(value)
        return value

    server = JsonRpcServer(handler)
    assert server.start(0)
    port = server.port()

    def client(index: int) -> list[int]:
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
    assert len(set(observed)) == 60
    server._server.close()
    server.deleteLater()
    registry.clear()
    view.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
