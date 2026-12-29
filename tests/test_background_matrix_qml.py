"""Qt Quick: the window-needing tools work while their window is NOT the active one.

Same contract as ``test_background_matrix``: a widget window holds Qt's active state, the QML
window is in the background, and no tool may call ``requestActivate()`` on it or change which
window is active.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from dataclasses import dataclass

import pytest

from qtpy_mcp.client import InProcessQtClient
from qtpy_mcp.probe._qt import QtWidgets

os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

from tests.test_qml_input import QtQuick, Scene, _destroy


@dataclass
class QmlRig:
    """Client, QML scene and focus holder for one background test."""

    qt: InProcessQtClient
    scene: Scene
    holder: QtWidgets.QWidget
    requests: list[str]

    def ref(self, name: str) -> str:
        """Return the ref of the widget with this object name."""
        return self.qt.find_widget(object_name=name)["widgets"][0]["ref"]

    def prop(self, name: str, prop: str) -> object:
        """Return a property of the named QML item."""
        return self.scene.window.findChild(QtQuick.QQuickItem, name).property(prop)


@dataclass(frozen=True)
class Case:
    """One row of the test table."""

    tool: str
    method: str
    params: Callable[[QmlRig], dict[str, object]]
    check: Callable[[QmlRig], bool] | None = None


# Uses, or must run after, a definition above it, so it cannot move up.
CASES = [  # colint: ignore[STY-004]
    Case(
        "qt_click",
        "click",
        lambda r: {"ref": r.ref("button")},
        lambda r: r.prop("button", "enabled") is not None,
    ),
    Case("qt_mouse", "mouse", lambda r: {"ref": r.ref("mouseArea"), "action": "double_click"}),
    Case("qt_mouse", "mouse", lambda r: {"ref": r.ref("mouseArea"), "action": "hover"}),
    Case("qt_scroll", "scroll", lambda r: {"ref": r.ref("list"), "dy": 3}),
    Case(
        "qt_keys",
        "keys",
        lambda r: {"ref": r.ref("field"), "text": "abc", "method": "keys"},
        lambda r: r.prop("field", "text") == "abc",
    ),
    Case("qt_keys", "keys", lambda r: {"ref": r.ref("field"), "keys": "Ctrl+A"}),
    Case("qt_batch", "key_press", lambda r: {"ref": r.ref("field"), "key": "x"}),
    Case("qt_type", "type_text", lambda r: {"ref": r.ref("field"), "text": "typed"}),
    Case("qt_focus", "focus", lambda r: {"action": "set", "ref": r.ref("field")}),
    Case(
        "qt_drag",
        "drag",
        lambda r: {"source": {"ref": r.ref("button")}, "target": {"ref": r.ref("field")}},
    ),
    Case("qt_set_value", "set_value", lambda r: {"ref": r.ref("spin"), "value": 5}),
    Case("qt_screenshot", "screenshot", lambda r: {"ref": r.ref("button")}),
    Case("qt_highlight", "highlight", lambda r: {"ref": r.ref("button"), "capture": True}),
    Case("qt_timing", "timing_paint_time", lambda r: {"ref": r.ref("button")}),
]


@pytest.fixture
def rig(qapp: QtWidgets.QApplication) -> Iterator[QmlRig]:
    """Show the background test windows and connect a client."""
    scene = Scene(qapp, "input_basic.qml")
    requests: list[str] = []

    def spy() -> None:
        requests.append("requestActivate")

    # Spy on this one window object. Patching the Qt class itself (``type(window)``) changes a
    # built-in shiboken type for the whole process and made later, unrelated tests segfault.
    scene.window.requestActivate = spy

    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    holder = QtWidgets.QWidget()
    holder.show()
    holder.activateWindow()

    for _ in range(30):
        qapp.processEvents()

    assert holder.isActiveWindow()
    assert not scene.window.isActive()
    qt = InProcessQtClient.create()

    yield QmlRig(qt, scene, holder, requests)
    qt.close()
    holder.close()
    _destroy(qapp, scene.window, scene.engine)


@pytest.mark.parametrize("case", CASES, ids=lambda c: f"{c.tool}:{c.method}")
# wanna-split: ignore[WS204]
def test_qml_tool_works_with_its_window_in_the_background(rig: QmlRig, case: Case) -> None:
    """QML tool works with its window in the background."""
    rig.qt.call(case.method, **case.params(rig))

    assert [] == rig.requests, f"{case.tool} called requestActivate()"
    assert rig.holder.isActiveWindow(), f"{case.tool} changed the active window"

    if case.check is not None:
        assert case.check(rig)
