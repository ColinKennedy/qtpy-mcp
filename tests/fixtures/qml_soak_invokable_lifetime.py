"""Reproduce retained Python allocations across QML invokable owner replacement."""

from __future__ import annotations

import gc
import json
import sys
import tracemalloc
from pathlib import Path

from qtpy_mcp.probe import slots
from qtpy_mcp.probe._qt import QtCore, QtWidgets, is_valid_wrapper, native


def _exercise(arm: str) -> None:
    app = QtWidgets.QApplication([])
    view = native("QtQuick").QQuickView()
    source = Path(__file__).resolve().parent / "qml" / "soak_invokable_lifetime.qml"
    view.setSource(QtCore.QUrl.fromLocalFile(str(source)))
    root = view.rootObject()
    assert root is not None, view.errors()
    filename = slots.__file__
    assert filename is not None
    call_allocations = (tracemalloc.Filter(True, filename),)

    try:
        tracemalloc.start()

        for index in range(400):
            assert root.setProperty("showEditor", True)
            target = root.findChild(QtCore.QObject, "slotEditor")
            assert target is not None

            if arm == "invoke":
                reply = slots.invoke(target, "assign", [index])
                assert reply["ok"] and reply["result"] == index
                assert target.property("lastValue") == index

                if index == 0:
                    assert slots.invoke(target, "addFour", [1, 2, 3, 4])["result"] == 10
                    value = {"saved": [1, False]}
                    assert slots.invoke(target, "inspectVariant", [value])["result"] == 1

            assert root.setProperty("showEditor", False)
            app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
            assert not is_valid_wrapper(target)
            del target

            if index in (99, 399):
                gc.collect()
                snapshot = tracemalloc.take_snapshot().filter_traces(call_allocations)
                print(
                    json.dumps(
                        {
                            "cycle": index + 1,
                            "destroyed": root.property("destroyedEditors"),
                            "slot_bytes": sum(stat.size for stat in snapshot.statistics("lineno")),
                        }
                    ),
                    flush=True,
                )
    finally:
        tracemalloc.stop()
        view.close()
        view.deleteLater()
        app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


if __name__ == "__main__":
    _exercise(sys.argv[1])
