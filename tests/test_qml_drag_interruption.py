"""A probe restart or a destroyed source in the middle of a QML drag."""

from collections.abc import Callable
from importlib import import_module
from pathlib import Path

import pytest

from qtpy_mcp import registry
from qtpy_mcp.probe import install
from qtpy_mcp.probe._qt import QT_BINDING, QtCore, QtGui, QtWidgets, native
from qtpy_mcp.probe._quick_input import QuickInput
from qtpy_mcp.probe.ref_registry import RefRegistry
from tests.qml_core_support import has_quick

pytestmark = [
    pytest.mark.qt,
    pytest.mark.skipif(QT_BINDING != "PySide6" or not has_quick(), reason="requires PySide6 Quick"),
]


class MoveObserver(QtCore.QObject):
    """Records the buttons held during mouse moves."""

    def __init__(self) -> None:
        """Start with no recorded moves."""
        super().__init__()
        self.buttons: list[QtCore.Qt.MouseButton] = []

    def eventFilter(self, source: QtCore.QObject, event: QtCore.QEvent) -> bool:
        """Record the buttons held during each mouse move."""
        if isinstance(event, QtGui.QMouseEvent) and event.type() == QtCore.QEvent.Type.MouseMove:
            self.buttons.append(event.buttons())

        return False


def _scene(
    qapp: QtWidgets.QApplication,
) -> tuple[QtWidgets.QDialog, QtWidgets.QWidget, QtGui.QWindow, QtCore.QObject]:
    path = Path(__file__).parent / "fixtures" / "qml" / "stress_interrupted_drag.qml"
    dialog = QtWidgets.QDialog()
    layout = QtWidgets.QVBoxLayout(dialog)
    view = native("QtQuick").QQuickView()
    view.setSource(QtCore.QUrl.fromLocalFile(str(path)))
    root = view.rootObject()
    assert root is not None, view.errors()
    container = QtWidgets.QWidget.createWindowContainer(view, dialog)
    container.setMinimumSize(300, 200)
    layout.addWidget(container)
    dialog.show()
    qapp.processEvents()

    return dialog, container, view, root


@pytest.mark.parametrize("destroy", [False, True], ids=["hide", "destroy"])
def test_embedded_drag_interrupted_at_press(qapp: QtWidgets.QApplication, destroy: bool) -> None:
    """Embedded drag interrupted at press."""
    delete = import_module("shiboken6").delete
    original, _original_container, _original_view, root = _scene(qapp)
    new_window, _replacement_container, replacement_view, replacement = _scene(qapp)
    observer = MoveObserver()
    replacement_view.installEventFilter(observer)
    refs = RefRegistry()
    actor = QuickInput(refs)
    original_ref = refs.register(root)
    replacement_ref = refs.register(replacement)
    interrupted: list[bool] = []

    def interrupt() -> None:
        """Interrupt the drag once."""
        interrupted.append(True)

        if destroy:
            delete(original)
        else:
            original.hide()

    assert QtCore.QObject.connect(
        root,
        native("QtCore").SIGNAL("gestureBegan()"),
        lambda: QtCore.QTimer.singleShot(0, interrupt),
    )

    try:
        with pytest.raises(ValueError, match=r"drag.*(hidden|destroyed)"):
            actor.drag({"ref": original_ref}, None, [80, 20], "left", None, 5, 5)

        assert interrupted == [True]
        assert replacement.property("clicks") == 0
        assert observer.buttons == []
        actor.mouse(replacement_ref, "move", position=[43 + int(destroy), 45])
        assert observer.buttons == [QtCore.Qt.MouseButton.NoButton]
        actor.mouse(replacement_ref, "click")
        assert replacement.property("clicks") == 1
    finally:
        refs.clear()

        if not (destroy and interrupted):
            delete(original)

        delete(new_window)


def _shutdown_with_button_held(
    delete: Callable[[QtCore.QObject], None], qapp: QtWidgets.QApplication
) -> str:
    """Shutdown with button held."""
    old = install(port=0, name="press-restart")
    assert old is not None
    original, _old_container, _old_view, root = _scene(qapp)

    try:
        ref = old._registry.register(root)
        old._dispatch_guarded("mouse", {"ref": ref, "action": "press"})
        assert root.property("pointerDown") is True
        old.shutdown()
        assert root.property("pointerDown") is False
        assert root.property("clicks") == 0
    finally:
        old.shutdown()
        delete(original)

    return ref


@pytest.mark.requires_socket
def test_probe_restart_with_an_embedded_button_held(
    qapp: QtWidgets.QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Probe restart with an embedded button held."""
    monkeypatch.setenv(registry._ENV_DIR, str(tmp_path))
    delete = import_module("shiboken6").delete
    ref = _shutdown_with_button_held(delete, qapp)

    replacement, _new_container, new_view, new_root = _scene(qapp)
    observer = MoveObserver()
    new_view.installEventFilter(observer)
    probe = install(port=0, name="press-restart")
    assert probe is not None

    try:
        new_ref = probe._registry.register(new_root)
        assert new_ref != ref

        with pytest.raises(ValueError, match=r"Ref .* not found"):
            probe._dispatch_guarded("mouse", {"ref": ref, "action": "move", "position": [31, 42]})

        probe._dispatch_guarded("mouse", {"ref": new_ref, "action": "move", "position": [30, 40]})
        assert observer.buttons == [QtCore.Qt.MouseButton.NoButton]
        assert new_root.property("clicks") == 0
    finally:
        probe.shutdown()
        delete(replacement)
