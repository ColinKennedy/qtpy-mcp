"""Standalone QTMCP-010 stress: snapshot and click a churning Qt Quick scene in a loop.

Run ``python churn_stress.py [iterations]`` with faulthandler on. A native crash exits non-zero;
otherwise one JSON line with the counts is printed. Not collected by pytest.
"""

from __future__ import annotations

import faulthandler
import gc
import json
import logging
import os
import sys
import time
from pathlib import Path

from qtpy_mcp.probe._qt import QtCore, QtWidgets, native
from qtpy_mcp.probe.interactor import Interactor
from qtpy_mcp.probe.introspector import Introspector
from qtpy_mcp.probe.ref_registry import RefRegistry

QML = Path(__file__).resolve().parent / "qml" / "churn_stress.qml"
logger = logging.getLogger(__name__)


def _traverse(app: QtWidgets.QApplication, iterations: int) -> None:
    """Click and snapshot the churning scene, print the counts and tear down."""
    view = native("QtQuick").QQuickView()
    view.setSource(QtCore.QUrl.fromLocalFile(str(QML)))
    root = view.rootObject()
    assert root is not None, view.errors()
    view.show()
    registry = RefRegistry()
    snapshots = clicks = refused = 0
    inspector = Introspector(registry)
    actor = Interactor(registry)

    for iteration in range(iterations):
        end = time.monotonic() + 0.02

        while time.monotonic() < end:
            app.processEvents()

        inspector.snapshot(max_depth=6)
        snapshots += 1

        for name in ("tap", "loader", "list", "rep"):
            item = root.findChild(QtCore.QObject, name)
            assert item is not None, (iteration, name)
            ref = registry.register(item)
            before = root.property("buttonTaps")

            try:
                actor.click(ref)
            except ValueError as exc:
                logger.debug("Click of '%s' at iteration %d refused: '%s'", name, iteration, exc)

                if name == "tap" or "is not actionable:" not in str(exc):
                    raise

                refused += 1
            else:
                clicks += 1

            assert root.property("buttonTaps") == before + (name == "tap")
            del item

    counts = {
        "snapshots": snapshots,
        "clicks": clicks,
        "refused": refused,
        "tick": root.property("tick"),
        "destroyed": root.property("destroyedChildren"),
        "button_taps": root.property("buttonTaps"),
    }
    # Tear down in order: refs, then the probe's wrappers (collected while the view is still alive:
    # PySide2 5.15 frees a wrapper of a QML-destroyed item twice if it is collected after the
    # view is gone), then the view.
    registry.clear()
    del inspector, actor
    gc.collect()
    view.close()
    view.destroy()
    del root, view
    gc.collect()
    app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    app.processEvents()
    print(json.dumps(counts), flush=True)


def main(iterations: int, *, normal_exit: bool = False) -> None:
    """Run the churn traversal and optionally exit without finalising."""
    faulthandler.enable()

    if stack_after := os.environ.get("QTPY_MCP_TEST_STACK_AFTER"):
        faulthandler.dump_traceback_later(float(stack_after))

    app = QtWidgets.QApplication(sys.argv)
    _traverse(app, iterations)

    if normal_exit:
        return

    # Interpreter teardown with live QML wrappers segfaults on PySide2 (a shutdown fault, not a
    # traversal one); the traversal result is already printed, so skip finalisation.
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 300, normal_exit="normal" in sys.argv[2:])
