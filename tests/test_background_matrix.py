"""Every tool that needs a window works while that window is NOT the active one.

A second window holds Qt's active state; the target window is in the background. For each tool
that needs a shown window we call it on the target through the in-process client and check three
things: it succeeds, nothing asked the OS to activate or raise the target, and the other window
is still the active one afterwards. ``qt_vtk_screenshot`` is covered in
``test_background_vtk.py`` (skipped without pyvista); the QML cases are in
``test_background_matrix_qml.py``.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import TypeVar

import pytest

import qtpy_mcp.server.mcp_server  # noqa: F401  (registers the tool specs)
from qtpy_mcp.client import InProcessQtClient
from qtpy_mcp.probe._qt import QtCore, QtGui, QtWidgets
from qtpy_mcp.server.capabilities import _specs

_W = TypeVar("_W", bound=QtWidgets.QWidget)


class _Spied:
    """Mixin: counts every request for OS activation."""

    os_requests: int

    def activateWindow(self) -> None:
        self.os_requests += 1
        super().activateWindow()

    def raise_(self) -> None:
        self.os_requests += 1
        super().raise_()


class _Main(_Spied, QtWidgets.QMainWindow):
    # wanna-split: ignore[WS209]
    def __init__(self) -> None:
        super().__init__()
        self.os_requests = 0
        self.setWindowTitle("target")
        self.setObjectName("main")
        # NOTE: test fixture widget; a tooltip would change what the tools under test see.
        central = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(central)
        self.edit = self._add(layout, QtWidgets.QLineEdit(), "edit")
        self.button = self._add(layout, QtWidgets.QPushButton("Go"), "button")
        self.check = self._add(layout, QtWidgets.QCheckBox("on"), "check")
        self.spin = self._add(layout, QtWidgets.QSpinBox(), "spin")
        self.combo = self._add(layout, QtWidgets.QComboBox(), "combo")
        self.combo.addItems(["a", "b", "c"])
        self.list = self._add(layout, QtWidgets.QListWidget(), "list")
        self.list.addItems([f"row{i}" for i in range(40)])
        self.tabs = self._add(layout, QtWidgets.QTabWidget(), "tabs")
        self.tabs.addTab(QtWidgets.QLabel("one"), "One")
        self.tabs.addTab(QtWidgets.QLabel("two"), "Two")
        self.view = self._add(layout, QtWidgets.QGraphicsView(), "gfx")
        scene = QtWidgets.QGraphicsScene(0, 0, 200, 100)
        scene.addRect(10, 10, 40, 40)
        self.view.setScene(scene)
        self.setCentralWidget(central)
        self.fired = 0
        self.action = (
            QtGui.QAction("Open", self)
            if hasattr(QtGui, "QAction")
            else QtWidgets.QAction("Open", self)  # type: ignore[attr-defined]
        )
        self.action.triggered.connect(lambda *_: setattr(self, "fired", self.fired + 1))
        self.menuBar().addMenu("File").addAction(self.action)
        self.addAction(self.action)

    @staticmethod
    def _add(layout: QtWidgets.QLayout, widget: _W, name: str) -> _W:
        widget.setObjectName(name)
        layout.addWidget(widget)

        return widget


class _Dialog(_Spied, QtWidgets.QDialog):
    def __init__(self) -> None:
        super().__init__()
        self.os_requests = 0
        self.setWindowTitle("popup")
        layout = QtWidgets.QVBoxLayout(self)
        # NOTE: test fixture widget; a tooltip would change what the tools under test see.
        ok = QtWidgets.QPushButton("OK")
        ok.setObjectName("dialog_ok")
        ok.clicked.connect(self.accept)
        layout.addWidget(ok)


class _Holder(_Spied, QtWidgets.QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.os_requests = 0
        self.setWindowTitle("holder")


@dataclass
class Rig:
    """Client, windows and cached refs for one background test."""

    qt: InProcessQtClient
    target: _Main
    holder: _Holder
    dialog: _Dialog
    refs: dict[str, str] = field(default_factory=dict)

    def ref(self, name: str) -> str:
        """Return the ref of the widget with this object name."""
        if name not in self.refs:
            self.refs[name] = self.qt.find_widget(object_name=name)["widgets"][0]["ref"]

        return self.refs[name]


# Uses, or must run after, a definition above it, so it cannot move up.
Params = Callable[[Rig], dict[str, object]]  # colint: ignore[STY-004]


@dataclass(frozen=True)
class Case:
    """One row of the test table."""

    tool: str
    method: str
    params: Params
    check: Callable[[Rig], bool] | None = None


def _settle(app: QtWidgets.QApplication) -> None:
    for _ in range(30):
        app.processEvents()


@pytest.fixture
def rig(qapp: QtWidgets.QApplication, tmp_path: pytest.TempPathFactory) -> Iterator[Rig]:
    """Show the background test windows and connect a client."""
    target, holder, dialog = _Main(), _Holder(), _Dialog()
    target.show()
    dialog.show()
    holder.show()
    holder.activateWindow()
    _settle(qapp)
    assert holder.isActiveWindow(), "test rig could not make the holder window active"
    target.os_requests = holder.os_requests = dialog.os_requests = 0
    qt = InProcessQtClient.create()

    yield Rig(qt, target, holder, dialog)
    qt.close()

    for w in (target, dialog, holder):
        w.close()
        w.deleteLater()

    # The windows and the QAction lambda form reference cycles; destroy them here, not whenever
    # the cyclic GC next runs (that was inside a later, unrelated test, and segfaulted on Linux).
    qapp.sendPostedEvents(None, int(QtCore.QEvent.Type.DeferredDelete))
    qapp.processEvents()


def _c(tool: str, method: str, params: Params, check: Callable[[Rig], bool] | None = None) -> Case:
    return Case(tool, method, params, check)


# Uses, or must run after, a definition above it, so it cannot move up.
CASES = [  # colint: ignore[STY-004]
    _c("qt_screenshot", "screenshot", lambda r: {"ref": r.ref("button")}),
    _c("qt_screenshot", "screenshot", lambda r: {"full_window": True}),
    _c("qt_click", "click", lambda r: {"ref": r.ref("button")}),
    _c(
        "qt_type",
        "type_text",
        lambda r: {"ref": r.ref("edit"), "text": "hi"},
        lambda r: r.target.edit.text() == "hi",
    ),
    _c("qt_batch", "key_press", lambda r: {"ref": r.ref("edit"), "key": "x"}),
    _c("qt_keys", "keys", lambda r: {"ref": r.ref("edit"), "text": "ab", "method": "keys"}),
    _c("qt_keys", "keys", lambda r: {"ref": r.ref("edit"), "keys": "Ctrl+A"}),
    _c("qt_focus", "focus", lambda r: {"action": "set", "ref": r.ref("edit")}),
    _c("qt_mouse", "mouse", lambda r: {"ref": r.ref("button"), "action": "click"}),
    _c("qt_mouse", "mouse", lambda r: {"ref": r.ref("button"), "action": "hover"}),
    _c("qt_scroll", "scroll", lambda r: {"ref": r.ref("list"), "dy": 120}),
    _c(
        "qt_drag",
        "drag",
        lambda r: {"source": {"ref": r.ref("list"), "row": 0}, "target": {"ref": r.ref("edit")}},
    ),
    _c("qt_drop", "drop", lambda r: {"target": {"ref": r.ref("edit")}, "text": "dropped"}),
    _c(
        "qt_trigger_action",
        "trigger_action",
        lambda r: {"ref": r.ref("main"), "action_text": "Open"},
        lambda r: r.target.fired >= 1,
    ),
    _c(
        "qt_menu",
        "menu_path",
        lambda r: {"path": "File > Open", "ref": r.ref("main")},
        lambda r: r.target.fired >= 1,
    ),
    _c(
        "qt_set_value",
        "set_value",
        lambda r: {"ref": r.ref("spin"), "value": 7},
        lambda r: r.target.spin.value() == 7,
    ),
    _c("qt_set_value", "set_value", lambda r: {"ref": r.ref("combo"), "value": "b"}),
    _c("qt_container", "container", lambda r: {"ref": r.ref("tabs"), "action": "info"}),
    _c(
        "qt_container",
        "container",
        lambda r: {"ref": r.ref("tabs"), "action": "select", "target": 1},
        lambda r: r.target.tabs.currentIndex() == 1,
    ),
    _c(
        "qt_item_view",
        "item_view",
        lambda r: {"ref": r.ref("list"), "action": "select", "text": "row3"},
    ),
    _c("qt_item_view", "item_view", lambda r: {"ref": r.ref("list"), "action": "read"}),
    _c("qt_graphics", "graphics", lambda r: {"ref": r.ref("gfx"), "action": "click", "item": 0}),
    _c("qt_dialog", "dialog", lambda r: {"action": "detect"}),
    _c(
        "qt_resize_sweep",
        "resize_sweep",
        lambda r: {"sizes": [[420, 500], [520, 600]], "screenshot": False},
    ),
    _c("qt_find_min_size", "find_min_size", lambda r: {}),
    _c(
        "qt_visual_diff",
        "visual_diff",
        lambda r: {"name": "bg", "ref": r.ref("button"), "update_baseline": True},
    ),
    _c("qt_highlight", "highlight", lambda r: {"ref": r.ref("button"), "capture": True}),
    _c("qt_timing", "timing_paint_time", lambda r: {"ref": r.ref("button")}),
    _c("qt_record", "record_start", lambda r: {"ref": r.ref("button")}),
]


@pytest.mark.parametrize("case", CASES, ids=lambda c: f"{c.tool}:{c.method}")
# wanna-split: ignore[WS204]
def test_tool_works_with_its_window_in_the_background(
    rig: Rig, case: Case, monkeypatch: pytest.MonkeyPatch, tmp_path: object
) -> None:
    """Tool works with its window in the background."""
    monkeypatch.chdir(str(tmp_path))  # visual_diff writes its baseline under the cwd
    params = case.params(rig)
    assert rig.holder.isActiveWindow()

    rig.qt.call(case.method, **params)

    assert 0 == rig.target.os_requests, f"{case.tool} asked the OS to activate/raise the target"
    assert 0 == rig.holder.os_requests
    assert QtWidgets.QApplication.activeWindow() is rig.holder, (
        f"{case.tool} changed the active window"
    )

    if case.check is not None:
        assert case.check(rig), f"{case.tool} did not have its effect"


# wanna-split: ignore[WS201]
def test_every_window_tool_is_in_the_matrix() -> None:
    """Every window tool is in the matrix."""
    covered = {c.tool for c in CASES} | {"qt_vtk_screenshot"}  # vtk: see module docstring
    missing = {n for n, s in _specs().items() if s.needs_window} - covered
    assert not missing, f"window tools with no background test: {sorted(missing)}"


def test_recording_a_gif_works_in_the_background(rig: Rig) -> None:
    """Recording a GIF works in the background."""
    started = rig.qt.call("record_start", ref=rig.ref("button"))

    for _ in range(5):
        QtWidgets.QApplication.processEvents()

    rig.qt.call("record_stop", recording_id=started["recording_id"])
    assert 0 == rig.target.os_requests
    assert QtWidgets.QApplication.activeWindow() is rig.holder


def test_the_dialog_button_works_in_the_background(rig: Rig) -> None:
    """The dialog button works in the background."""
    rig.qt.call("click", ref=rig.ref("dialog_ok"))
    assert rig.dialog.result() == QtWidgets.QDialog.DialogCode.Accepted
    assert rig.target.os_requests == rig.dialog.os_requests == 0
    _ = QtCore  # keep the binding import used for PySide2/PyQt5 enum paths
