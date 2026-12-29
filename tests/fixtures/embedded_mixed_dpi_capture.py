"""Drive one embedded Quick view across offscreen screens with different DPI."""

from __future__ import annotations

import base64
import os
import sys
from pathlib import Path

from PySide6.QtCore import QEvent, QEventLoop, QPoint, QSize, QTimer, QUrl
from PySide6.QtGui import QImage, QWindow
from PySide6.QtQuick import QQuickItem, QQuickView
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

from qtpy_mcp.probe.interactor import Interactor
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.screenshotter import Screenshotter


def _pump(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def _half_colors(capture: dict[str, str], dpr: float, name: str) -> tuple[str, str]:
    """Check the capture's size and sample the colour of each half."""
    image = QImage.fromData(base64.b64decode(capture["image"]))
    assert image.size() == QSize(round(60 * dpr), round(40 * dpr)), (name, image.size())
    y = image.height() // 2

    return (
        image.pixelColor(image.width() // 4, y).name(),
        image.pixelColor(3 * image.width() // 4, y).name(),
    )


def _check_screens(app: QApplication, host: QWidget, owner: QWindow, view: QQuickView) -> None:
    root = view.rootObject()
    assert root is not None
    target = root.findChild(QQuickItem, "tapTarget")
    assert target is not None

    refs = RefRegistry()
    root_ref = refs.register(root, "q")
    target_ref = refs.register(target, "q")
    view_ref = refs.register(view, "q")
    actor = Interactor(refs)
    shooter = Screenshotter(refs)
    screens = {screen.name(): screen for screen in app.screens()}
    assert {"base", "fractional", "double"} == set(screens)

    transitions = (
        ("base", None),
        ("fractional", None),
        ("double", None),
        ("base", None),
        ("fractional", QSize(305, 215)),
    )

    for index, (name, size) in enumerate(transitions, start=1):
        screen = screens[name]
        owner.setScreen(screen)
        owner.setPosition(screen.geometry().topLeft() + QPoint(24, 32))

        if size is not None:
            view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
            host.resize(size)

        _pump(150)
        dpr = {"base": 1, "fractional": 1.5, "double": 2}[name]
        assert view.screen() is screen and view.devicePixelRatio() == dpr, name

        actor.click(target_ref)
        assert root.property("pressCount") == index and root.property("popupOpen"), name
        actor.invoke_slot(root_ref, "dismissPopup")
        _pump(60)
        assert not root.property("popupOpen"), name

        if size is not None:
            assert view.size() == size
            viewport = shooter.screenshot(view_ref)
            assert (viewport["width"], viewport["height"]) == (458, 323)

        capture = shooter.screenshot(target_ref)
        colors = _half_colors(capture, dpr, name)
        assert ("#2b70d8", "#22aa77") == colors, (name, colors)


def _embed(view: QQuickView) -> QWidget:
    """Show the view inside a widget window container."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    host = QWidget()
    layout = QVBoxLayout(host)
    layout.setContentsMargins(0, 0, 0, 0)
    container = QWidget.createWindowContainer(view, host)
    layout.addWidget(container)
    host.resize(240, 180)
    host.show()

    return host


def main(config: Path) -> None:
    """Capture an embedded Quick window under mixed screen scaling."""
    source = Path(__file__).resolve().parent / "qml" / "embedded_mixed_dpi.qml"
    # The offscreen plugin parses colons as argument separators. Use a relative
    # config path so a Windows drive letter cannot split the platform argument.
    os.chdir(config.parent)
    app = QApplication(["dpi-test", "-platform", f"offscreen:configfile={config.name}"])

    view = QQuickView()
    view.setSource(QUrl.fromLocalFile(str(source)))
    assert view.status() == QQuickView.Status.Ready, view.errors()

    host = _embed(view)
    _pump(150)
    owner = host.windowHandle()
    assert owner is not None

    try:
        _check_screens(app, host, owner, view)
    finally:
        host.close()
        host.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
