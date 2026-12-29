"""QTMCP-001 (mouse): a real OS click must land on the target window, not on what covers it.

``input_mode="os"`` clicks at a *screen* coordinate. These tests use a recording OS backend and a
simulated "which window is on top at this point" answer (the offscreen platform has no real
stacking order). They assert the real outcome: the exact coordinates and button the backend
received, and that nothing at all is injected when the target is covered. The same scenarios run
against real windows in ``tests/test_mouse_os_real.py``.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, TypeAlias, runtime_checkable

import pytest

from qtpy_mcp.probe import _os_pointer_guard as guard
from qtpy_mcp.probe import os_input
from qtpy_mcp.probe._qt import QT_BINDING, QtCore, QtGui, QtWidgets, native
from qtpy_mcp.probe.mouse import MouseInput
from qtpy_mcp.probe.ref_registry import RefRegistry

if TYPE_CHECKING:
    from qtpy_mcp.json_types import JsonObject


os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")
QML = Path(__file__).parent / "fixtures" / "qml" / "os_mouse.qml"

TargetPair: TypeAlias = tuple[QtWidgets.QPushButton, QtWidgets.QWidget]
HostPair: TypeAlias = tuple[QtWidgets.QWidget, QtCore.QObject]


class _Recorder(os_input.OsBackend):
    name = "recorder"

    def __init__(self) -> None:
        self.calls: list[tuple[object, ...]] = []

    def move(self, x: int, y: int) -> None:
        self.calls.append(("move", x, y))

    def button(self, button: str, down: bool) -> None:
        self.calls.append(("button", button, down))

    def wheel(self, dx: int, dy: int) -> None:
        self.calls.append(("wheel", dx, dy))


class _Desktop:
    """Simulated stacking order: ``top`` is the window ``topLevelAt`` reports."""

    def __init__(self) -> None:
        self.top: QtGui.QWindow | None = None
        self.queried: list[tuple[int, int]] = []

    def window_id_at(self, point: QtCore.QPoint) -> int | None:
        self.queried.append((point.x(), point.y()))

        return int(self.top.winId()) if self.top is not None else None

    def window_title_at(self, point: QtCore.QPoint) -> str:
        return self.top.title() if self.top is not None else ""


class _Cover(QtWidgets.QWidget):
    """Stands in for the window that covers the target."""


@runtime_checkable
class _QuickItem(Protocol):
    """The parts of a QQuickItem used here; QtQuick is imported lazily."""

    def width(self) -> float:
        """Return the item width."""

    def height(self) -> float:
        """Return the item height."""

    def mapToScene(self, point: QtCore.QPointF) -> QtCore.QPointF:
        """Map an item point to scene coordinates."""


@pytest.fixture
def recorder() -> Iterator[_Recorder]:
    """Install a recording OS input backend."""
    backend = _Recorder()
    os_input._set_backend(backend)

    yield backend
    os_input._set_backend(None)


@pytest.fixture
def desktop(monkeypatch: pytest.MonkeyPatch) -> _Desktop:
    """Replace the OS hit test with a simulated desktop."""
    sim = _Desktop()
    monkeypatch.setattr(guard, "_hit_test_supported", lambda: True)
    monkeypatch.setattr(guard, "_window_id_at", sim.window_id_at)
    monkeypatch.setattr(guard, "_window_title_at", sim.window_title_at)

    return sim


def _pump(qapp: QtWidgets.QApplication, ms: int = 50) -> None:
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec() if hasattr(loop, "exec") else loop.exec_()
    qapp.processEvents()


def _shown(qapp: QtWidgets.QApplication, widget: QtWidgets.QWidget) -> QtWidgets.QWidget:
    widget.show()
    _pump(qapp)

    return widget


def _handle(widget: QtWidgets.QWidget) -> QtGui.QWindow:
    handle = widget.window().windowHandle()
    assert handle is not None

    return handle


@pytest.fixture
def widget_target(
    qapp: QtWidgets.QApplication,
) -> Iterator[TargetPair]:
    """Show a target widget and a window that can cover it."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    host = QtWidgets.QWidget()
    host.setWindowTitle("TARGET")
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    button = QtWidgets.QPushButton("go", host)
    button.setGeometry(20, 20, 80, 30)
    host.resize(200, 120)
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    cover = _Cover()
    cover.setWindowTitle("COVER")
    _shown(qapp, host)
    _shown(qapp, cover)

    yield button, cover
    cover.close()
    host.close()
    _pump(qapp)


# ---------------------------------------------------------------------------------- widgets
def test_widget_click_refused_when_covered(
    widget_target: TargetPair,
    recorder: _Recorder,
    desktop: _Desktop,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A covered widget is refused and no OS input is sent."""
    button, cover = widget_target
    desktop.top = _handle(cover)  # the cover stays on top, whatever we try
    monkeypatch.setattr(guard, "_REACH_WAIT_S", 0.05)
    clicks: list[bool] = []
    button.clicked.connect(lambda *_: clicks.append(True))
    reg = RefRegistry()

    with pytest.raises(ValueError, match="COVER"):
        MouseInput(reg).mouse(reg.register(button), "click", input_mode="os")

    assert [] == recorder.calls  # nothing injected: it would have hit the cover
    assert [] == clicks
    centre = button.mapToGlobal(button.rect().center())
    assert (centre.x(), centre.y()) in desktop.queried  # it hit-tested the exact click point


def _assert_right_click(centre: QtCore.QPointF, recorder: _Recorder, reply: JsonObject) -> None:
    """Assert a right click at the centre."""
    assert reply["ok"] is True
    assert ("move", centre.x(), centre.y()) == recorder.calls[0]
    assert [("button", "right", True), ("button", "right", False)] == recorder.calls[1:]


def test_widget_click_lands_on_target_when_on_top(
    widget_target: TargetPair,
    recorder: _Recorder,
    desktop: _Desktop,
) -> None:
    """An uncovered widget receives the click at its global centre."""
    button, _ = widget_target
    desktop.top = _handle(button)
    reg = RefRegistry()
    reply = MouseInput(reg).mouse(reg.register(button), "click", button="right", input_mode="os")
    centre = button.mapToGlobal(button.rect().center())
    _assert_right_click(centre, recorder, reply)
    assert [centre.x(), centre.y()] == reply["target"]["global"]


def test_widget_covered_target_is_raised_then_clicked(
    widget_target: TargetPair,
    recorder: _Recorder,
    desktop: _Desktop,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A covered window is raised before the click is sent."""
    button, cover = widget_target
    desktop.top = _handle(cover)
    raised: list[str] = []

    def bring_forward(owner: object) -> None:
        raised.append("raised")
        desktop.top = _handle(button)  # raising the target puts it above the cover

    monkeypatch.setattr(guard, "_bring_forward", bring_forward)
    reg = RefRegistry()
    MouseInput(reg).mouse(reg.register(button), "double_click", input_mode="os")
    assert ["raised"] == raised
    downs = [c for c in recorder.calls if c[0] == "button" and c[2] is True]
    assert 2 == len(downs)  # the click was sent only after the target was on top


def test_widget_release_is_not_blocked(
    widget_target: TargetPair,
    recorder: _Recorder,
    desktop: _Desktop,
) -> None:
    # A release ends a gesture that began on the target; the grab owns it even if it is covered.
    """A release is sent even when the target is covered."""
    button, cover = widget_target
    desktop.top = _handle(cover)
    reg = RefRegistry()
    MouseInput(reg).mouse(reg.register(button), "release", input_mode="os")
    assert [("button", "left", False)] == recorder.calls


@pytest.mark.parametrize("action", ["move", "hover", "press", "context_menu", "triple_click"])
def test_widget_every_pointer_action_refused_when_covered(
    action: str,
    widget_target: TargetPair,
    recorder: _Recorder,
    desktop: _Desktop,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every pointer action is refused while the target is covered."""
    button, cover = widget_target
    desktop.top = _handle(cover)
    monkeypatch.setattr(guard, "_REACH_WAIT_S", 0.05)
    reg = RefRegistry()

    with pytest.raises(ValueError, match="nothing was sent"):
        MouseInput(reg).mouse(reg.register(button), action, input_mode="os")

    assert [] == recorder.calls


def test_widget_scroll_refused_when_covered_and_exact_when_on_top(
    qapp: QtWidgets.QApplication,
    recorder: _Recorder,
    desktop: _Desktop,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Scrolling is refused when covered and sent at the target when on top."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    lw = QtWidgets.QListWidget()
    lw.addItems([str(i) for i in range(100)])
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    cover = _Cover()
    _shown(qapp, lw)
    _shown(qapp, cover)
    reg = RefRegistry()
    ref = reg.register(lw)
    mouse = MouseInput(reg)
    monkeypatch.setattr(guard, "_REACH_WAIT_S", 0.05)
    desktop.top = _handle(cover)

    with pytest.raises(ValueError, match="nothing was sent"):
        mouse.scroll(ref, dy=2, input_mode="os")

    assert [] == recorder.calls
    desktop.top = _handle(lw)
    mouse.scroll(ref, dy=2, input_mode="os")
    assert ("wheel", 0, 2) == recorder.calls[-1]
    assert "move" == recorder.calls[0][0]
    cover.close()
    lw.close()


def test_hit_test_skipped_on_platform_without_stacking_order(
    widget_target: TargetPair, recorder: _Recorder
) -> None:
    # Offscreen has no real desktop stacking order: behaviour is unchanged there.
    """Without stacking-order support the click is sent unchecked."""
    button, _ = widget_target
    assert not guard._hit_test_supported()
    reg = RefRegistry()
    MouseInput(reg).mouse(reg.register(button), "click", input_mode="os")
    assert ("button", "left", True) in recorder.calls


# -------------------------------------------------------------------------------------- QML
def _quick() -> object | None:
    try:
        return native("QtQuick")
    except ImportError:
        return None


# Uses, or must run after, a definition above it, so it cannot move up.
qml_only = pytest.mark.skipif(  # colint: ignore[STY-004]
    _quick() is None or QT_BINDING == "PySide2", reason="Qt Quick is unavailable here"
)


@pytest.fixture
def quick_view(qapp: QtWidgets.QApplication) -> Iterator[tuple[QtGui.QWindow, QtCore.QObject]]:
    """Show a QQuickView of the test scene."""
    view = native("QtQuick").QQuickView()
    view.setSource(QtCore.QUrl.fromLocalFile(str(QML)))
    assert view.rootObject() is not None
    view.show()
    _pump(qapp, 150)
    item = view.rootObject().findChild(QtCore.QObject, "target")
    assert item is not None

    yield view, item
    view.close()
    view.deleteLater()
    _pump(qapp)


@pytest.fixture
def quick_widget(
    qapp: QtWidgets.QApplication,
) -> Iterator[HostPair]:
    """Show a QQuickWidget of the test scene inside a host widget."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    host = QtWidgets.QWidget()
    lay = QtWidgets.QVBoxLayout(host)
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    qw = native("QtQuickWidgets").QQuickWidget()
    qw.setSource(QtCore.QUrl.fromLocalFile(str(QML)))
    qw.setMinimumSize(300, 200)
    lay.addWidget(qw)
    host.show()
    _pump(qapp, 150)
    item = qw.rootObject().findChild(QtCore.QObject, "target")
    assert item is not None

    yield host, item
    host.close()
    host.deleteLater()
    _pump(qapp)


def _item_centre(item: QtCore.QObject) -> QtCore.QPointF:
    assert isinstance(item, _QuickItem)
    quick_item = item
    centre: QtCore.QPointF = quick_item.mapToScene(
        QtCore.QPointF(quick_item.width() / 2, quick_item.height() / 2)
    )

    return centre


def _assert_left_click(gpt: QtCore.QPoint, recorder: _Recorder, reply: JsonObject) -> None:
    """Assert an OS left click at the point."""
    assert reply["ok"] is True and reply["input_mode"] == "os"
    assert ("move", gpt.x(), gpt.y()) == recorder.calls[0]
    assert [("button", "left", True), ("button", "left", False)] == recorder.calls[1:]


@qml_only
def test_qquickwindow_item_covered_refused_and_on_top_exact(
    qapp: QtWidgets.QApplication,
    quick_view: tuple[QtGui.QWindow, QtCore.QObject],
    recorder: _Recorder,
    desktop: _Desktop,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A covered QML item is refused; uncovered, it is clicked at its centre."""
    view, item = quick_view
    cover = _shown(qapp, _Cover())
    reg = RefRegistry()
    ref = reg.register(item)
    mouse = MouseInput(reg)
    monkeypatch.setattr(guard, "_REACH_WAIT_S", 0.05)

    desktop.top = _handle(cover)

    with pytest.raises(ValueError, match="nothing was sent"):
        mouse.mouse(ref, "click", input_mode="os")

    assert [] == recorder.calls

    desktop.top = view
    reply = mouse.mouse(ref, "click", input_mode="os")
    centre = _item_centre(item)
    gpt = view.mapToGlobal(QtCore.QPoint(round(centre.x()), round(centre.y())))
    _assert_left_click(gpt, recorder, reply)
    assert (gpt.x(), gpt.y()) in desktop.queried
    cover.close()


def _quick_target_point(host: QtWidgets.QWidget, item: QtCore.QObject) -> QtCore.QPoint:
    """Return the global position of the item's centre."""
    qw = host.findChildren(native("QtQuickWidgets").QQuickWidget)[0]
    centre = _item_centre(item)

    return QtCore.QPoint(qw.mapToGlobal(QtCore.QPoint(round(centre.x()), round(centre.y()))))


@qml_only
def test_qquickwidget_item_hit_tests_the_host_window(
    qapp: QtWidgets.QApplication,
    quick_widget: HostPair,
    recorder: _Recorder,
    desktop: _Desktop,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A QQuickWidget item is hit-tested against its host window."""
    host, item = quick_widget
    cover = _shown(qapp, _Cover())
    reg = RefRegistry()
    ref = reg.register(item)
    mouse = MouseInput(reg)
    monkeypatch.setattr(guard, "_REACH_WAIT_S", 0.05)

    desktop.top = _handle(cover)

    with pytest.raises(ValueError, match="nothing was sent"):
        mouse.mouse(ref, "click", input_mode="os")

    assert [] == recorder.calls

    desktop.top = _handle(host)  # the host top-level, not the internal offscreen surface
    mouse.mouse(ref, "click", button="right", input_mode="os")
    gpt = _quick_target_point(host, item)
    assert ("move", gpt.x(), gpt.y()) == recorder.calls[0]
    assert [("button", "right", True), ("button", "right", False)] == recorder.calls[1:]
    cover.close()
