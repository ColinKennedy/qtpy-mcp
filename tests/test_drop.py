"""``qt_drop``: data dropped from outside the app onto widgets and Qt Quick items."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from typing import TypedDict

import pytest

from qtpy_mcp.probe._qt import QT_BINDING, QtGui, QtWidgets
from qtpy_mcp.probe.dragdrop import DragDrop
from qtpy_mcp.probe.ref_registry import RefRegistry
from tests.test_qml_input import Scene, _destroy

os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")


class _Dropped(TypedDict, total=False):
    """What one drop delivered."""

    urls: list[str]
    text: str
    action: object


class DropLabel(QtWidgets.QLabel):
    """Accepts drops and remembers what it got."""

    def __init__(self) -> None:
        """Set up the object."""
        super().__init__("drop here")
        self.setAcceptDrops(True)
        self.setObjectName("dropLabel")
        self.got: _Dropped = {}

    def dragEnterEvent(self, event: QtGui.QDragEnterEvent) -> None:
        """Accept every drag."""
        event.acceptProposedAction()

    def dropEvent(self, event: QtGui.QDropEvent) -> None:
        """Record what was dropped."""
        mime = event.mimeData()
        self.got = {
            "urls": [u.toLocalFile() for u in mime.urls()],
            "text": mime.text() if mime.hasText() else "",
            "action": event.dropAction(),
        }
        event.acceptProposedAction()


@pytest.fixture
def host(
    qapp: QtWidgets.QApplication,
) -> Iterator[tuple[QtWidgets.QWidget, DropLabel, RefRegistry]]:
    """Show a window holding a drop target label."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    window = QtWidgets.QWidget()
    layout = QtWidgets.QVBoxLayout(window)
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    label = DropLabel()
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    inert = QtWidgets.QPushButton("not a target")
    layout.addWidget(label)
    layout.addWidget(inert)
    window.resize(240, 160)
    window.show()
    qapp.processEvents()
    registry = RefRegistry()

    yield window, label, registry
    window.close()
    window.deleteLater()
    qapp.processEvents()


# wanna-split: ignore[WS213]
def test_drop_files_onto_a_widget(
    host: tuple[QtWidgets.QWidget, DropLabel, RefRegistry], tmp_path: Path
) -> None:
    """Drop files onto a widget."""
    _, label, registry = host
    file = tmp_path / "a.txt"
    file.write_text("x", encoding="utf-8")
    result = DragDrop(registry).drop(registry.register(label), files=[str(file)])
    assert result["accepted"] and result["action"] == "copy"
    assert ["a.txt"] == [Path(p).name for p in label.got["urls"]]


# wanna-split: ignore[WS204, WS213]
def test_drop_text_and_mime(host: tuple[QtWidgets.QWidget, DropLabel, RefRegistry]) -> None:
    """Drop text and mime."""
    _, label, registry = host
    result = DragDrop(registry).drop(
        registry.register(label), text="hello", mime={"application/x-thing": "id=3"}
    )
    assert result["accepted"]
    assert "hello" == label.got["text"]
    assert "application/x-thing" in result["mime_formats"]


# wanna-split: ignore[WS201]
def test_drop_on_a_widget_that_refuses_drops_is_reported(
    host: tuple[QtWidgets.QWidget, DropLabel, RefRegistry],
) -> None:
    """Drop on a widget that refuses drops is reported."""
    window, _, registry = host
    button = window.findChild(QtWidgets.QPushButton)
    result = DragDrop(registry).drop(registry.register(button), text="x")
    assert result["accepted"] is False and "accepts drops" in result["note"]


# wanna-split: ignore[WS213]
def test_drop_input_is_validated(host: tuple[QtWidgets.QWidget, DropLabel, RefRegistry]) -> None:
    """Drop input is validated."""
    _, label, registry = host
    drop = DragDrop(registry).drop
    ref = registry.register(label)

    with pytest.raises(ValueError, match="Give files"):
        drop(ref)

    with pytest.raises(ValueError, match="File not found"):
        drop(ref, files=["/no/such/file.txt"])

    with pytest.raises(ValueError, match="action must be"):
        drop(ref, text="x", action="explode")


def test_drop_onto_a_qml_drop_area(qapp: QtWidgets.QApplication) -> None:
    """Drop onto a QML drop area."""
    if QT_BINDING == "PySide2":
        pytest.skip("Qt Quick is unstable on PySide2 offscreen")

    scene = Scene(qapp, "drop.qml")

    try:
        zone = scene.ref("zone")
        result = scene.drag.drop(zone, text="from outside")
        assert result["accepted"] and scene.prop("dropped") == "from outside"
        plain = scene.drag.drop(scene.ref("plain"), text="nope")
        assert plain["accepted"] is False
        assert 1 == scene.prop("dropCount")
    finally:
        _destroy(qapp, scene.window, scene.engine)
