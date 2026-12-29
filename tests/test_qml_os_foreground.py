"""QTMCP-001 for Qt Quick: real OS keys must target the foreground window.

A ``QQuickWindow`` (tests/fixtures/qml/os_foreground.qml) sits behind a separate widget window
that holds the OS foreground. ``keyboard.keys(input_mode="os")`` has to bring the QML window to
the front before injecting, or refuse without injecting anything.
"""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest

from qtpy_mcp.probe import os_input
from qtpy_mcp.probe._qt import QtWidgets
from qtpy_mcp.probe.keyboard import KeyboardInput

os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

from qtpy_mcp.reply_types import InputReply
from tests.test_qml_input import QtQuick, Scene, _destroy


class _Recorder(os_input.OsBackend):
    name = "recorder"

    def __init__(self) -> None:
        """Store the fake's state."""
        self.calls: list[tuple[object, ...]] = []

    def text(self, text: str) -> None:
        """Record typed text."""
        self.calls.append(("text", text))

    def key(self, key: str, down: bool) -> None:
        """Record a key press or release."""
        self.calls.append(("key", key, down))


@pytest.fixture
def recorder() -> Iterator[_Recorder]:
    """A backend that records OS input instead of sending it."""
    backend = _Recorder()
    os_input._set_backend(backend)

    yield backend
    os_input._set_backend(None)


@pytest.fixture
def scene(qapp: QtWidgets.QApplication) -> Iterator[Scene]:
    """A loaded QML scene, destroyed after the test."""
    s = Scene(qapp, "os_foreground.qml")

    yield s
    _destroy(qapp, s.window, s.engine)


@pytest.fixture
def sink(qapp: QtWidgets.QApplication, scene: Scene) -> Iterator[QtWidgets.QWidget]:
    """A widget window that takes the OS foreground away from the QML window."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    widget = QtWidgets.QWidget()
    widget.show()
    widget.activateWindow()

    for _ in range(20):
        qapp.processEvents()

    assert widget.isActiveWindow()
    assert not scene.window.isActive()

    yield widget
    widget.close()


def _expect_window_activated(result: InputReply, scene: Scene, sink: QtWidgets.QWidget) -> None:
    """Expect window activated."""
    assert result["ok"] is True
    assert scene.window.isActive()  # real state: the QML window really took the foreground
    assert not sink.isActiveWindow()


def test_qml_os_keys_activate_window_before_injecting(
    scene: Scene, sink: QtWidgets.QWidget, recorder: _Recorder
) -> None:
    """QML OS keys activate window before injecting."""
    result = scene.keyboard.keys(ref=scene.ref("field"), text="abc", input_mode="os")
    _expect_window_activated(result, scene, sink)
    assert [("text", "abc")] == recorder.calls
    field = scene.window.findChild(QtQuick.QQuickItem, "field")
    assert field.hasActiveFocus()


@pytest.mark.slow
def test_qml_os_keys_refuse_when_window_cannot_be_foreground(
    scene: Scene,
    sink: QtWidgets.QWidget,
    recorder: _Recorder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The OS denies the focus change: the QML window never becomes foreground.
    """QML OS keys refuse when window cannot be foreground."""
    monkeypatch.setattr(KeyboardInput, "_is_foreground", staticmethod(lambda owner: False))

    with pytest.raises(ValueError, match="not the OS foreground"):
        scene.keyboard.keys(ref=scene.ref("field"), text="abc", input_mode="os")

    assert [] == recorder.calls  # nothing leaked into the window that holds the foreground
