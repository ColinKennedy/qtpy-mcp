"""A ``QGuiApplication`` host (no ``QApplication``) that shuts its probe down.

Run as ``python qgui_shutdown_app.py``. Prints one ``SHUTDOWN_RESULT`` JSON line with the probe's
real state after ``aboutToQuit`` and a second ``shutdown()`` call. Set ``QTPY_MCP_REGISTRY_DIR``
to an empty directory so the registry entry can be checked.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from qtpy_mcp import registry
from qtpy_mcp.probe import install
from qtpy_mcp.probe._qt import QtCore, native

QML = Path(__file__).resolve().parent / "qml" / "qgui_main.qml"


def _ids() -> list[str]:
    return [path.stem for path in registry.registry_dir().glob("*.json")]


def main() -> None:
    """Start a probed Qt Quick app and shut it down."""
    app = native("QtGui").QGuiApplication(sys.argv)
    probe = install(name="qgui-shutdown")
    assert probe is not None
    engine = native("QtQml").QQmlApplicationEngine()
    engine.load(str(QML))

    for _ in range(20):
        app.processEvents()

    out: dict[str, object] = {
        "application": type(app).__name__,
        "registered_before": probe.instance_id in _ids(),
        "listening_before": bool(probe._rpc._server.isListening()),
    }
    app.aboutToQuit.emit()
    out["down_after_quit"] = probe._down
    out["registered_after"] = probe.instance_id in _ids()
    out["listening_after"] = bool(probe._rpc._server.isListening())
    probe.shutdown()  # second call must be harmless
    probe._shutdown_at_exit()  # so must the atexit backstop
    out["messages_at_shutdown"] = len(probe._messages)
    QtCore.qWarning("after shutdown")

    for _ in range(5):
        app.processEvents()

    out["messages_after"] = len(probe._messages)
    print("SHUTDOWN_RESULT " + json.dumps(out), flush=True)


if __name__ == "__main__":
    main()
