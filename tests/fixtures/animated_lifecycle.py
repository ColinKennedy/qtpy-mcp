"""Drive a busy scene with and without a live probe, then return normally."""

import json
import sys
import time
from pathlib import Path

from qtpy_mcp.client import InProcessQtClient
from qtpy_mcp.probe._qt import QtCore, QtGui, QtWidgets, native


def _grab_root(client: InProcessQtClient) -> bytes:
    """Screenshot the scene's root item through the probe."""
    found = client.find_widget(object_name="animatedRoot")
    assert found["count"] == 1
    ref = found["widgets"][0]["ref"]

    return client.screenshot(ref=ref)


def main(mode: str) -> None:
    """Capture an animated scene repeatedly, with or without the probe."""
    app = QtWidgets.QApplication([])
    view = native("QtQuick").QQuickView()
    source = Path(__file__).parent / "qml" / "animated_lifecycle.qml"
    view.setSource(QtCore.QUrl.fromLocalFile(str(source.resolve())))
    root = view.rootObject()
    assert root is not None, view.errors()
    view.show()
    client = InProcessQtClient.create() if mode == "probe" else None
    frames: set[bytes] = set()
    calls = 0

    for _ in range(20):
        deadline = time.monotonic() + 0.04

        while time.monotonic() < deadline:
            app.processEvents()
            QtCore.QThread.msleep(1)

        if client is not None:
            frame = _grab_root(client)
            frames.add(frame)
            image = QtGui.QImage.fromData(frame)
            assert not image.isNull()
            assert image.pixelColor(265, 225).name() == "#ed127a"
            calls += 2
        else:
            image = view.grabWindow()

            if image.isNull():
                # Qt 5's software backend can expose pixels only through QScreen.
                screen = view.screen()
                assert screen is not None
                image = screen.grabWindow(view.winId()).toImage()

            assert not image.isNull()
            assert image.pixelColor(265, 225).name() == "#ed127a"

    result = {
        "mode": mode,
        "tick": root.property("tick"),
        "destroyed": root.property("destroyedCount"),
        "calls": calls,
        "distinct_frames": len(frames),
        "graphics_api": (
            str(view.rendererInterface().graphicsApi())
            if hasattr(view, "rendererInterface")
            else None
        ),
        "scene_graph_backend": native("QtQuick").QQuickWindow.sceneGraphBackend(),
        "qt_version": QtCore.qVersion(),
    }
    assert result["tick"] > 0
    assert result["destroyed"] > 0

    if client is not None:
        assert len(frames) > 1
        client.close()

    view.close()
    view.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    app.processEvents()
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
