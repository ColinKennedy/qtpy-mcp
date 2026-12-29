"""``InProcessQtClient`` drives a QML window built in the test process (headless)."""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest

from qtpy_mcp.client import InProcessQtClient
from qtpy_mcp.probe._qt import QtWidgets

os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

from tests.test_qml_input import QtQuick, Scene, _destroy


@pytest.fixture
def scene(qapp: QtWidgets.QApplication) -> Iterator[Scene]:
    """Load the QML scene used by these tests."""
    s = Scene(qapp, "os_foreground.qml")

    yield s
    _destroy(qapp, s.window, s.engine)


def test_in_process_client_finds_types_into_and_shoots_a_qml_window(scene: Scene) -> None:
    """A QML item can be found, typed into and captured in process."""
    with InProcessQtClient.create() as qt:
        found = qt.find_widget(object_name="field")
        assert 1 == found["count"]
        ref = found["widgets"][0]["ref"]

        qt.call("keys", ref=ref, text="abc", method="keys")

        field = scene.window.findChild(QtQuick.QQuickItem, "field")
        assert "abc" == field.property("text")
        assert b"\x89PNG" == qt.screenshot(full_window=True)[:4]
