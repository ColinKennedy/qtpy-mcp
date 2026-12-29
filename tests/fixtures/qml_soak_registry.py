"""Compare registry retention under live Quick editor churn and real RPC traffic."""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from queue import Queue
from typing import TYPE_CHECKING

from qtpy_mcp import registry
from qtpy_mcp.client import InProcessQtClient, QtClient
from qtpy_mcp.json_types import as_json_object
from qtpy_mcp.probe import Probe, install
from qtpy_mcp.probe._qt import QtCore, QtWidgets, native

if TYPE_CHECKING:
    from PySide6.QtQuick import QQuickView

MODES = ("app", "fixed", "idle", "find", "rooted", "full")


def _barrier(queue: Queue[tuple[str, Future[dict[str, int]]]], action: str) -> dict[str, int]:
    result: Future[dict[str, int]] = Future()
    queue.put((action, result))

    return result.result(timeout=10)


def _timed_queries(client: InProcessQtClient, mode: str) -> float:
    """Run one cycle of probe queries and return its duration in milliseconds."""
    started = time.perf_counter()

    if mode == "full":
        client.snapshot()

    found = as_json_object(client.call("find_semantic", object_name="permanentSentinel"))
    assert 1 == found["count"], found
    missing = as_json_object(client.call("find_semantic", object_name="absentSentinel"))
    assert 0 == missing["count"], missing

    if mode == "rooted":
        root = as_json_object(client.call("find_semantic", object_name="soakRoot"))
        matches = root["widgets"]
        assert isinstance(matches, list) and root["count"] == 1, root
        ref = as_json_object(matches[0])["ref"]
        assert isinstance(ref, str)
        client.snapshot(root_ref=ref)

    return (time.perf_counter() - started) * 1000


def _drive(
    instance: str | None,
    queue: Queue[tuple[str, Future[dict[str, int]]]],
    mode: str,
    cycles: int,
) -> None:
    for cycle in range(1, cycles + 1):
        _barrier(queue, "replace" if mode != "fixed" else "sample")

        # An empty string is a value of its own here, not the same as None.
        if instance is not None and mode != "idle":  # colint: ignore[API-006]
            # Each visit reconnects to the same host. Even an unsuccessful search walks the tree.
            with QtClient.connect(instance) as client:
                latency_ms = _timed_queries(client, mode)
        else:
            latency_ms = 0.0

        counts = _barrier(queue, "sample")
        print(json.dumps({"cycle": cycle, "rpc_ms": latency_ms, **counts}), flush=True)

    # Measure cleanup in the same populated scene. Snapshot creates fresh refs.
    # An empty string is a value of its own here, not the same as None.
    if instance is not None:  # colint: ignore[API-006]
        with QtClient.connect(instance) as client:
            client.snapshot()

    phase = "after_clear" if instance is not None else "final"
    print(json.dumps({"phase": phase, **_barrier(queue, "sample")}), flush=True)


def _sample(root: QtCore.QObject, probe: Probe | None) -> dict[str, int]:
    births, deaths = root.property("births"), root.property("deaths")
    assert isinstance(births, int) and isinstance(deaths, int)

    if not probe:
        return {"births": births, "deaths": deaths}

    refs = probe._registry

    return {
        "births": births,
        "deaths": deaths,
        "refs": len(refs),
        "held": len(refs._held),
        "reverse": len(refs._reverse),
        "generation": refs.generation,
    }


def _show_view() -> QQuickView:
    """Show the soak scene with its editor loader active."""
    view = native("QtQuick").QQuickView()
    source = Path(__file__).resolve().parent / "qml" / "soak_registry.qml"
    view.setSource(QtCore.QUrl.fromLocalFile(str(source)))
    view.show()
    root = view.rootObject()
    assert root is not None, view.errors()
    loader = root.findChild(QtCore.QObject, "editorLoader")
    assert loader is not None
    assert loader.setProperty("active", True)

    return view


def _run(mode: str, cycles: int) -> None:
    app = QtWidgets.QApplication([])
    view = _show_view()
    probe = None

    if mode != "app":
        probe = install(port=0, name="qml-soak-registry")
        assert probe is not None

    instance = probe.instance_id if probe is not None else None
    queue: Queue[tuple[str, Future[dict[str, int]]]] = Queue()

    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            driver = pool.submit(_drive, instance, queue, mode, cycles)

            while not driver.done():
                app.processEvents()

                if not queue.empty():
                    action, response = queue.get_nowait()
                    root = view.rootObject()
                    assert root is not None, view.errors()

                    if action == "replace":
                        loader = root.findChild(QtCore.QObject, "editorLoader")
                        assert loader is not None
                        assert loader.setProperty("active", False)
                        app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
                        assert loader.setProperty("active", True)

                    response.set_result(_sample(root, probe))

                time.sleep(0.001)

            driver.result()
    finally:
        if probe is not None:
            probe.shutdown()

        view.close()
        view.deleteLater()
        app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


if __name__ == "__main__":
    import PySide6
    import shiboken6

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode", choices=MODES)
    cli.add_argument("--cycles", type=int, default=100)
    args = cli.parse_args()

    if args.cycles < 1:
        cli.error("--cycles must be positive")

    with tempfile.TemporaryDirectory(prefix="qml-soak-registry-") as isolated_registry:
        os.environ[registry._ENV_DIR] = isolated_registry
        os.environ.pop("QTPY_MCP_PROBE", None)
        metadata = {
            "mode": args.mode,
            "python": sys.version,
            "pyside6": PySide6.__version__,
            "shiboken6": shiboken6.__version__,
            "qt": QtCore.qVersion(),
            "platform": os.environ.get("QT_QPA_PLATFORM"),
            "quick_backend": os.environ.get("QT_QUICK_BACKEND"),
            "render_loop": os.environ.get("QSG_RENDER_LOOP"),
        }
        print(json.dumps(metadata), flush=True)
        _run(args.mode, args.cycles)
