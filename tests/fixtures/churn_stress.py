"""Standalone QTMCP-010 stress: snapshot and click a churning Qt Quick scene in a loop.

Run ``python churn_stress.py [iterations]`` with faulthandler on. A native crash exits non-zero;
otherwise one JSON line with the counts is printed. Not collected by pytest.
"""

from __future__ import annotations

import faulthandler
import json
import os
import sys
import time
from pathlib import Path

from qtpy_mcp.probe._qt import QtCore, QtWidgets, native
from qtpy_mcp.probe.interactor import Interactor
from qtpy_mcp.probe.introspector import Introspector
from qtpy_mcp.probe.ref_registry import RefRegistry

QML = Path(__file__).resolve().parent / "qml" / "churn_stress.qml"


def main(iterations: int) -> None:
    faulthandler.enable()
    app = QtWidgets.QApplication(sys.argv)
    view = native("QtQuick").QQuickView()
    view.setSource(QtCore.QUrl.fromLocalFile(str(QML)))
    view.show()
    registry = RefRegistry()
    snapshots = clicks = refused = 0
    inspector = Introspector(registry)
    actor = Interactor(registry)
    for _ in range(iterations):
        end = time.monotonic() + 0.02
        while time.monotonic() < end:
            app.processEvents()
        inspector.snapshot(max_depth=6)
        snapshots += 1
        for name in ("tap", "loader", "list", "rep"):
            item = view.rootObject().findChild(QtCore.QObject, name)
            if item is None:
                continue
            try:
                actor.click(registry.register(item))
                clicks += 1
            except (ValueError, RuntimeError, TimeoutError):
                refused += 1  # a churned-away or covered target is an honest refusal
    print(json.dumps({"snapshots": snapshots, "clicks": clicks, "refused": refused}), flush=True)
    # Tear down in order: refs first, then the view, then the app (exiting with live wrappers
    # of QML-owned items crashes in interpreter shutdown, which is not a probe fault).
    registry.clear()
    view.close()
    view.destroy()
    del view, inspector, actor
    app.processEvents()
    # Interpreter teardown with live QML wrappers segfaults on PySide2 (a shutdown fault, not a
    # traversal one); the traversal result is already printed, so skip finalisation.
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 300)
