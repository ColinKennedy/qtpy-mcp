"""Drive two probe clients against a QML authoring workflow with modal validation."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from qtpy_mcp import registry
from qtpy_mcp.json_types import as_json_object
from qtpy_mcp.probe import install
from qtpy_mcp.probe._qt import QtCore, QtWidgets, native
from qtpy_mcp.server.probe_client import ProbeClient


class _SaveController(QtCore.QObject):
    def __init__(self, journal: Path, nested: bool, pause_reply: bool) -> None:
        super().__init__()
        self.journal = journal
        self.entered = threading.Event()
        self.awaiting_ack = threading.Event()
        self._pause_reply = pause_reply
        self._ack_loop = QtCore.QEventLoop()
        self.modal = QtWidgets.QDialog()
        self.pending = False
        self.depth = 0
        self.revision = 0
        self._nested = nested

    @QtCore.Property(bool, constant=True)
    def nested(self) -> bool:
        return self._nested

    def _log(self, phase: str) -> None:
        row = {"phase": phase, "depth": self.depth, "revision": self.revision}
        print(json.dumps(row), flush=True)

    @QtCore.Slot(result=bool)
    def begin(self) -> bool:
        if self.pending:
            self._log("duplicate_rejected")
            return False
        self.pending = True
        self._log("save_started")
        return True

    @QtCore.Slot()
    def markEntered(self) -> None:
        self._log("validation_open")
        self.entered.set()

    @QtCore.Slot()
    def runModal(self) -> None:
        self.depth += 1
        QtCore.QTimer.singleShot(0, self.markEntered)
        try:
            result = self.modal.exec()
        finally:
            self.depth -= 1
        self._finish(result == QtWidgets.QDialog.DialogCode.Accepted)

    @QtCore.Slot(bool)
    def respond(self, accept: bool) -> None:
        assert self.pending
        self._log("response_entered")
        if self._nested:
            code = (
                QtWidgets.QDialog.DialogCode.Accepted
                if accept
                else QtWidgets.QDialog.DialogCode.Rejected
            )
            self.modal.done(code)
        else:
            self._finish(accept)

    @QtCore.Slot()
    def releaseReply(self) -> None:
        assert self._ack_loop.isRunning()
        self._log("leave_after_commit")
        self._ack_loop.quit()

    def _finish(self, accept: bool) -> None:
        if accept:
            self._log("before_commit")
            assert self.revision == 0
            with self.journal.open("a", encoding="utf-8") as stream:
                stream.write(
                    json.dumps({"document": "project-a", "revision": 1, "op": "save-a"}) + "\n"
                )
                stream.flush()
                os.fsync(stream.fileno())
            self.revision = 1
            self._log("committed")
            if self._pause_reply:
                QtCore.QTimer.singleShot(0, self.awaiting_ack.set)
                self._ack_loop.exec()
        else:
            self._log("cancelled")
        self.pending = False
        self._log("save_finished")


async def _drive(
    port: int, token: str, entered: threading.Event, accept: bool, nested: bool
) -> None:
    first = ProbeClient(port=port, token=token)
    second = ProbeClient(port=port, token=token)
    await first.connect()
    try:
        await second.connect()
        try:
            found = as_json_object(
                await first.call("find_semantic", {"object_name": "documentEditor"})
            )
            matches = found["widgets"]
            assert isinstance(matches, list) and len(matches) == 1, found
            ref = as_json_object(matches[0])["ref"]
            assert isinstance(ref, str)
            opening = asyncio.create_task(
                first.call("invoke_slot", {"ref": ref, "method_name": "save"}, timeout=10)
            )
            try:
                assert await asyncio.to_thread(entered.wait, 5), "validation never opened"
                if nested:
                    assert not opening.done(), "outer save replied before leaving the modal loop"
                else:
                    await opening
                await second.call("invoke_slot", {"ref": ref, "method_name": "save"}, timeout=5)
                await second.call(
                    "invoke_slot",
                    {"ref": ref, "method_name": "respond", "args": [accept]},
                    timeout=5,
                )
                await opening
            finally:
                if not opening.done():
                    opening.cancel()
                await asyncio.gather(opening, return_exceptions=True)
            ping = as_json_object(
                await second.call("find_semantic", {"object_name": "documentEditor"})
            )
            assert ping["count"] == 1, ping
        finally:
            await second.close()
    finally:
        await first.close()


async def _disconnect_after_commit(
    port: int, token: str, entered: threading.Event, awaiting_ack: threading.Event
) -> None:
    observer = ProbeClient(port=port, token=token)
    await observer.connect()
    try:
        found = as_json_object(
            await observer.call("find_semantic", {"object_name": "documentEditor"})
        )
        matches = found["widgets"]
        assert isinstance(matches, list) and len(matches) == 1, found
        ref = as_json_object(matches[0])["ref"]
        assert isinstance(ref, str)
        await observer.call("invoke_slot", {"ref": ref, "method_name": "save"}, timeout=5)
        assert await asyncio.to_thread(entered.wait, 5), "validation never opened"

        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        try:
            request = {
                "jsonrpc": "2.0",
                "id": "stopped-after-commit",
                "token": token,
                "method": "invoke_slot",
                "params": {"ref": ref, "method_name": "respond", "args": [True]},
            }
            writer.write(json.dumps(request).encode("utf-8") + b"\n")
            await writer.drain()
            assert await asyncio.to_thread(awaiting_ack.wait, 5), "commit barrier never reached"
            assert not reader.at_eof(), "client disconnected before the commit barrier"
        finally:
            writer.close()
            await writer.wait_closed()
        # A fresh client can query state after the committing connection is gone.
        recovered = ProbeClient(port=port, token=token)
        await recovered.connect()
        try:
            await recovered.call(
                "invoke_slot", {"ref": ref, "method_name": "releaseReply"}, timeout=5
            )
            await recovered.call("find_semantic", {"object_name": "documentEditor"}, timeout=5)
        finally:
            await recovered.close()
    finally:
        await observer.close()


def _run(journal: Path, nested: bool, accept: bool, pause_reply: bool) -> None:
    app = QtWidgets.QApplication([])
    # Closing the only top-level QWidget must leave the Quick host running.
    app.setQuitOnLastWindowClosed(False)
    controller = _SaveController(journal, nested, pause_reply)
    view = native("QtQuick").QQuickView()
    view.rootContext().setContextProperty("controller", controller)
    source = Path(__file__).resolve().parent / "qml" / "soak_reentrant_save.qml"
    view.setSource(QtCore.QUrl.fromLocalFile(str(source)))
    assert view.rootObject() is not None, view.errors()
    view.show()
    probe = install(port=0, name="qml-soak-save")
    assert probe is not None
    try:
        port, token = probe.port(), registry.resolve_token()
        action = (
            _disconnect_after_commit(port, token, controller.entered, controller.awaiting_ack)
            if pause_reply
            else _drive(port, token, controller.entered, accept, nested)
        )
        with ThreadPoolExecutor(max_workers=1) as pool:
            driver = pool.submit(asyncio.run, action)
            timer = QtCore.QTimer()
            timer.setInterval(5)

            def quit_when_done() -> None:
                if driver.done():
                    timer.stop()
                    app.quit()

            timer.timeout.connect(quit_when_done)
            timer.start()
            assert app.exec() == 0
            assert driver.done(), "GUI loop exited before the last RPC completed"
            driver.result()
        assert not controller.pending
    finally:
        probe.shutdown()
        view.close()
        view.deleteLater()
        app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


if __name__ == "__main__":
    journal_path, dialog, decision = sys.argv[1:]
    assert dialog in ("qml", "nested")
    assert decision in ("accept", "cancel", "disconnect")
    if decision == "disconnect":
        assert dialog == "qml"
        logging.getLogger("qtpy_mcp.probe.rpc_server").setLevel(logging.DEBUG)
        logging.basicConfig()
    assert os.environ.get("QTPY_MCP_PROBE") != "1", (
        "disable automatic probe installation for this child"
    )
    with tempfile.TemporaryDirectory(prefix="qml-soak-save-") as isolated_registry:
        os.environ[registry._ENV_DIR] = isolated_registry
        _run(Path(journal_path), dialog == "nested", decision == "accept", decision == "disconnect")
