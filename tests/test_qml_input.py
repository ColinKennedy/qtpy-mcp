"""Qt Quick (QML) input tools against a real QtQuick scene (tests/fixtures/qml/input_*.qml)."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Protocol

import pytest

from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._qt import QtWidgets
from qtpy_mcp.probe.expectations import _AutoWaitTimeout
from qtpy_mcp.reply_types import InputReply
from tests import flaky
from tests.qml_core_support import LoadedQuickWidget, LoadedView

os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

try:
    from qtpy_mcp.probe._qt import native

    QtQuick = native("QtQuick")
    QtQml = native("QtQml")
    native("QtTest")
except ImportError:  # only when the binding has no QtQuick at all; CI installs it
    pytest.skip("QtQuick is not installed", allow_module_level=True)

from qtpy_mcp.probe._qt import QT_BINDING, QtCore, invalidate_wrapper
from qtpy_mcp.probe.app_control import AppControl
from qtpy_mcp.probe.dialogs import DialogActions
from qtpy_mcp.probe.dragdrop import DragDrop
from qtpy_mcp.probe.expectations import AutoWaiter, Expectations, Waiter, _ExpectationError
from qtpy_mcp.probe.interactor import Interactor
from qtpy_mcp.probe.itemviews import ItemViewActions
from qtpy_mcp.probe.keyboard import KeyboardInput
from qtpy_mcp.probe.mouse import MouseInput
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.widget_actions import WidgetActions

FIXTURES = Path(__file__).parent / "fixtures" / "qml"


class Scene:
    """A loaded QML window with the input tools over it."""

    def __init__(self, qapp: QtWidgets.QApplication, name: str) -> None:
        """Load ``name`` and create the tools."""
        self.engine = QtQml.QQmlApplicationEngine()
        self.engine.load(str(FIXTURES / name))
        roots = self.engine.rootObjects()
        assert roots, f"{name} failed to load"
        self.window = roots[0]

        if not isinstance(self.window, QtCore.QObject):
            # PySide6 can hand back a leftover wrapper (a QMetaObject) for a reused address.
            invalidate_wrapper(self.window)
            self.window = self.engine.rootObjects()[0]

        self.reg = RefRegistry()
        self.mouse = MouseInput(self.reg)
        self.keyboard = KeyboardInput(self.reg)
        self.drag = DragDrop(self.reg)
        self.interactor = Interactor(self.reg)
        self.actions = WidgetActions(self.reg)
        self.views = ItemViewActions(self.reg)
        self.dialogs = DialogActions(self.reg)
        self.expect = Expectations(self.reg).expect
        self.waiter = Waiter(self.reg)
        self.app_control = AppControl(self.reg)
        self.auto_wait = AutoWaiter(self.reg, None)
        test = native("QtTest")
        test.QTest.qWaitForWindowExposed(self.window)

    def ref(self, name: str) -> str:
        """Register the named object and return its ref."""
        item = self.window.findChild(QtCore.QObject, name)
        assert item is not None, name

        return self.reg.register(item)

    def prop(self, name: str) -> object:
        """A property of the scene's window."""
        return self.window.property(name)


class _Deletable(Protocol):
    def deleteLater(self) -> None:
        """Delete the object from the event loop."""


def _destroy(qapp: QtWidgets.QApplication, *objects: _Deletable) -> None:
    """Close and delete Qt Quick objects so later tests see no stray windows."""
    for obj in objects:
        if hasattr(obj, "close"):
            obj.close()

        obj.deleteLater()

    QtCore.QCoreApplication.sendPostedEvents(None, int(QtCore.QEvent.Type.DeferredDelete))
    qapp.processEvents()


@pytest.fixture
def scene(qapp: QtWidgets.QApplication) -> Iterator[Scene]:
    """A loaded QML scene, destroyed after the test."""
    s = Scene(qapp, "input_basic.qml")

    yield s
    _destroy(qapp, s.window, s.engine)


def _expect_click_result(result: InputReply, scene: Scene) -> None:
    """Expect click result."""
    assert result["ok"] and result["qml"]
    assert 1 == scene.prop("clicks")
    assert "clicked" == scene.prop("status")


def test_click_button(scene: Scene) -> None:
    """Click button."""
    result = scene.mouse.mouse(scene.ref("button"))
    _expect_click_result(result, scene)


def test_interactor_click_and_position(scene: Scene) -> None:
    """Interactor click and position."""
    scene.interactor.click(scene.ref("button"), position=[5, 5])
    assert 1 == scene.prop("clicks")


def test_window_ref_click_at_scene_position(scene: Scene) -> None:
    """Window ref click at scene position."""
    ref = scene.reg.register(scene.window)
    button = scene.window.findChild(QtQuick.QQuickItem, "button")
    p = button.mapToScene(QtCore.QPointF(5, 5))
    scene.mouse.mouse(ref, position=[p.x(), p.y()])
    assert 1 == scene.prop("clicks")


def test_double_click_and_hover(scene: Scene) -> None:
    """Double click and hover."""
    ref = scene.ref("mouseArea")
    scene.mouse.mouse(ref, action="double_click")
    assert 1 == scene.prop("doubleClicks")
    scene.mouse.mouse(ref, action="hover")
    assert "in" == scene.prop("hovered")
    scene.mouse.mouse(scene.ref("button"), action="hover")
    assert "out" == scene.prop("hovered")


@flaky.QML_FIND_RACE
def test_covered_item_is_not_actionable(scene: Scene) -> None:
    """Covered item is not actionable."""
    ref = scene.ref("covered")

    with pytest.raises(ValueError, match="covered by"):
        scene.mouse.mouse(ref)

    assert "idle" == scene.prop("status")
    scene.mouse.mouse(ref, force=True)  # the cover swallows it, but the event is sent
    assert "idle" == scene.prop("status")


def test_item_with_a_tap_handler_covers_what_is_below(qapp: QtWidgets.QApplication) -> None:
    """Item with a tap handler covers what is below."""
    s = Scene(qapp, "input_handlers.qml")

    try:
        with pytest.raises(ValueError, match="covered by"):
            s.mouse.mouse(s.ref("under"))

        assert "idle" == s.prop("status")
        s.mouse.mouse(s.ref("over"))
        assert "over-tapped" == s.prop("status")
    finally:
        _destroy(qapp, s.window, s.engine)


@flaky.QML_FIND_RACE
def test_invisible_item_is_not_actionable(scene: Scene) -> None:
    """Invisible item is not actionable."""
    with pytest.raises(ValueError, match="not visible"):
        scene.mouse.mouse(scene.ref("invisible"))


def test_type_text_and_clear(scene: Scene) -> None:
    """Type text and clear."""
    ref = scene.ref("field")
    scene.interactor.type_text(ref, "hello")
    assert "hello" == scene.window.findChild(QtQuick.QQuickItem, "field").property("text")
    scene.keyboard.keys(ref=ref, text="x", clear_first=True)
    assert "x" == scene.window.findChild(QtQuick.QQuickItem, "field").property("text")
    assert "x" == scene.interactor.get_text(ref)["text"]


def test_keys_chord_and_focus(scene: Scene) -> None:
    """Keys chord and focus."""
    ref = scene.ref("field")
    result = scene.keyboard.focus(action="set", ref=ref)
    assert "field" == result["focus"]["object_name"]
    scene.keyboard.keys(keys="F5")  # no ref: goes to the focused Qt Quick item
    assert "F5" == scene.prop("lastKey")
    nxt = scene.keyboard.focus(action="next")
    assert nxt["focus"]["object_name"] != "field"


def test_checkbox_switch_set_value(scene: Scene) -> None:
    """Checkbox switch set value."""
    scene.actions.set_value(scene.ref("check"), True)
    scene.expect(scene.ref("check"), "checked", True)
    scene.actions.set_value(scene.ref("switch"), True)
    scene.expect(scene.ref("switch"), "checked", True)
    scene.actions.set_value(scene.ref("check"), False)
    scene.expect(scene.ref("check"), "checked", False)


def test_slider_spinbox_combo(scene: Scene) -> None:
    """Slider spinbox combo."""
    slider = scene.ref("slider")
    scene.actions.set_value(slider, 60)
    assert abs(scene.window.findChild(QtQuick.QQuickItem, "slider").property("value") - 60) <= 2
    spin = scene.ref("spin")
    scene.actions.set_value(spin, 5)
    scene.expect(spin, "property", 5, property_name="value")
    scene.actions.set_value(spin, step=-1)
    scene.expect(spin, "property", 4, property_name="value")
    combo = scene.ref("combo")
    scene.actions.set_value(combo, "Blue")
    scene.expect(combo, "text", "Blue")
    scene.actions.set_value(combo, 1)
    scene.expect(combo, "text", "Green")


def test_tabbar(scene: Scene) -> None:
    """Tabbar."""
    tabs = scene.ref("tabs")
    assert ["One", "Two"] == scene.actions.container(tabs)["tabs"]
    scene.actions.container(tabs, action="select", target="Two")
    scene.expect(tabs, "property", 1, property_name="currentIndex")
    scene.mouse.mouse(tabs, tab=0)
    scene.expect(tabs, "property", 0, property_name="currentIndex")


def test_list_view_delegates(scene: Scene) -> None:
    """List view delegates."""
    lv = scene.ref("list")
    assert 40 == scene.views.item_view(lv, action="count")["rows"]
    assert scene.views.item_view(lv, action="find", text="Row 3")["count"] >= 1
    scene.views.item_view(lv, action="select", row=2)
    assert "row2" == scene.prop("status")
    # a delegate that is not instantiated yet is scrolled into view, then clicked
    scene.mouse.mouse(lv, row=35)
    assert "row35" == scene.prop("status")
    scene.mouse.mouse(lv, text="Row 4")
    assert "row4" == scene.prop("status")
    scene.expect(lv, "count", 40)
    scene.expect(lv, "model_data", "37", row=37)


def test_scroll_flickable(scene: Scene) -> None:
    """Scroll flickable."""
    lv = scene.ref("list")
    scene.mouse.scroll(lv, to="top")
    result = scene.mouse.scroll(lv, dy=3)
    assert result["scrolled"] and result["after"]["y"] > result["before"]["y"]
    assert scene.mouse.scroll(lv, to="bottom")["after"]["y"] > 0
    top = scene.mouse.scroll(lv, to="top")
    assert 0 == top["after"]["y"]
    row = scene.mouse.scroll(lv, into_view=True, row=30)
    assert row["after"]["y"] > 0


def test_scroll_refuses_absurd_or_non_finite_amounts(scene: Scene) -> None:
    """``dy=1e9`` sent a billion wheel events and held the GUI thread for minutes."""
    lv = scene.ref("list")

    for dx, dy in ((0, 10**9), (-(10**9), 0), (0, float("inf")), (float("nan"), 0)):
        with pytest.raises(ValueError, match="notches"):
            scene.mouse.scroll(lv, dx=dx, dy=dy)


@flaky.QML_FIND_RACE
def test_drag_slider_handle_and_delta(scene: Scene) -> None:
    """Drag slider handle and delta."""
    slider_item = scene.window.findChild(QtQuick.QQuickItem, "slider")
    handle = QtQml.QQmlExpression(
        QtQml.QQmlEngine.contextForObject(slider_item), slider_item, "handle"
    ).evaluate()[0]
    scene.mouse.scroll(scene.ref("list"), to="top")
    before = slider_item.property("value")
    scene.drag.drag({"ref": scene.reg.register(handle)}, delta=[80, 0])
    assert slider_item.property("value") > before


def test_context_menu_choose(scene: Scene) -> None:
    """Context menu choose."""
    scene.mouse.mouse(scene.ref("menuArea"), action="context_menu", choose="Copy")
    assert "copied" == scene.prop("status")


def test_dialog_popup_accept_and_wait(scene: Scene) -> None:
    """Dialog popup accept and wait."""
    scene.mouse.mouse(scene.ref("openDialog"))
    scene.waiter.wait_until("dialog_appears", timeout_ms=3000)
    info = scene.dialogs.dialog("detect")
    assert info["kind"] == "dialog" and info["title"] == "Hello" and "OK" in info["buttons"]

    # while the modal is open the covered button is not actionable
    with pytest.raises(ValueError, match="covered by"):
        scene.mouse.mouse(scene.ref("button"))

    scene.dialogs.dialog("accept", button="OK")
    scene.waiter.wait_until("dialog_closes", timeout_ms=3000)
    assert "accepted" == scene.prop("status")


def test_dialog_reject(scene: Scene) -> None:
    """Dialog reject."""
    scene.mouse.mouse(scene.ref("openDialog"))
    scene.waiter.wait_until("dialog_appears", timeout_ms=3000)
    scene.dialogs.dialog("reject")
    scene.waiter.wait_until("dialog_closes", timeout_ms=3000)
    assert scene.prop("status") != "accepted"


def test_expect_kinds_and_failure(scene: Scene) -> None:
    """Expect kinds and failure."""
    ref = scene.ref("button")
    scene.expect(ref, "text", "Click me")
    scene.expect(ref, "enabled")
    scene.expect(ref, "visible")
    scene.expect(ref, "actionable")
    scene.expect(scene.ref("covered"), "actionable", False)
    scene.expect(ref, "geometry", {"x": 8, "y": 8}, tolerance=2)

    with pytest.raises(_ExpectationError, match="actual"):
        scene.expect(ref, "text", "nope")

    scene.interactor.click(ref)
    scene.expect(scene.reg.register(scene.window), "property", 1, property_name="clicks")


def test_wait_for_property_and_visible(scene: Scene) -> None:
    """Wait for property and visible."""
    scene.mouse.mouse(scene.ref("button"))
    ref = scene.reg.register(scene.window)
    out = scene.interactor.wait_for(
        "property_equals", timeout_ms=1000, ref=ref, property_name="status", value="clicked"
    )
    assert out["ok"]
    assert scene.interactor.wait_for("widget_visible", timeout_ms=1000, object_name="list")["ok"]

    with pytest.raises(TimeoutError):
        scene.interactor.wait_for(
            "property_equals", timeout_ms=100, ref=ref, property_name="status", value="never"
        )


def test_wait_until_window_and_signal(scene: Scene) -> None:
    """Wait until window and signal."""
    assert scene.waiter.wait_until("window_appears", window_title="QmlInput")["ok"]
    ref = scene.ref("button")
    QtCore.QTimer.singleShot(50, lambda: scene.mouse.mouse(ref))
    out = scene.waiter.wait_until("signal_emitted", ref=ref, signal_name="clicked", timeout_ms=3000)
    assert out["ok"]


@flaky.QML_FIND_RACE
def test_auto_wait_times_out_on_invisible_item(scene: Scene) -> None:
    """Auto wait times out on invisible item."""
    ref = scene.ref("invisible")
    scene.auto_wait.ensure_ready("mouse", {"ref": scene.ref("button")})

    with pytest.raises(_AutoWaitTimeout):
        scene.auto_wait.ensure_ready("mouse", {"ref": ref, "wait_timeout_ms": 120})


def test_spy_and_emit_qml_signal(scene: Scene) -> None:
    """Spy and emit QML signal."""
    ref = scene.ref("button")
    spy = scene.app_control.spy_start(ref, "clicked")
    scene.mouse.mouse(ref)
    assert 1 == scene.app_control.spy_read(spy["spy_id"])["count"]
    scene.app_control.emit_signal(ref, "clicked")
    assert 2 == scene.prop("clicks")


def test_animation_list_and_finish(scene: Scene) -> None:
    """Animation list and finish."""
    out = scene.app_control.animations("list")
    assert any(a.get("qml") and a["object_name"] == "anim" for a in out["animations"])
    scene.app_control.animations("finish")
    after = scene.app_control.animations("list")
    assert not any(a["state"] == "Running" for a in after["animations"] if a.get("qml"))


def test_non_quick_ref_still_errors_clearly(scene: Scene) -> None:
    """Non quick ref still errors clearly."""
    obj = scene.reg.register(QtCore.QObject())

    with pytest.raises(ValueError, match="not a QWidget"):
        scene.mouse.mouse(obj)


# ---------------------------------------------------------------- other hosts


def _load_view(qapp: QtWidgets.QApplication) -> LoadedView:
    view = QtQuick.QQuickView()
    view.setSource(QtCore.QUrl.fromLocalFile(str(FIXTURES / "input_view.qml")))
    assert view.status() == QtQuick.QQuickView.Status.Ready, view.errors()
    view.show()
    native("QtTest").QTest.qWaitForWindowExposed(view)
    loaded: LoadedView = view

    return loaded


@pytest.fixture
def view_scene(
    qapp: QtWidgets.QApplication,
) -> Iterator[tuple[LoadedView, RefRegistry, MouseInput]]:
    """A ``QQuickView`` scene with its registry and mouse."""
    view = _load_view(qapp)
    reg = RefRegistry()

    yield view, reg, MouseInput(reg)
    _destroy(qapp, view)


def _ref(view: LoadedView, reg: RefRegistry, name: str) -> str:
    root = view.rootObject()
    assert root is not None
    item = _quick.as_qobject(root).findChild(QtCore.QObject, name)
    assert item is not None, name

    return reg.register(item)


def test_qquickview_click_and_repeater_delegate(
    view_scene: tuple[LoadedView, RefRegistry, MouseInput],
) -> None:
    """Qquickview click and repeater delegate."""
    view, reg, mouse = view_scene
    mouse.mouse(_ref(view, reg, "pad"))
    assert 1 == view.rootObject().property("taps")
    mouse.mouse(_ref(view, reg, "rep"), row=1)
    assert "b" == view.rootObject().property("picked")
    mouse.mouse(_ref(view, reg, "rep"), text="c")
    assert "c" == view.rootObject().property("picked")


def test_qquickview_window_ref_and_text_input(
    view_scene: tuple[LoadedView, RefRegistry, MouseInput],
) -> None:
    """Qquickview window ref and text input."""
    view, reg, mouse = view_scene
    keyboard = KeyboardInput(reg)
    ref = _ref(view, reg, "input")
    keyboard.keys(ref=ref, text="héllo ✓")
    assert "héllo ✓" == view.rootObject().findChild(QtQuick.QQuickItem, "input").property("text")
    wref = reg.register(view)
    mouse.mouse(wref, position=[20, 20])
    assert 1 == view.rootObject().property("taps")


@pytest.mark.skipif(
    QT_BINDING in ("PySide2", "PyQt5"),
    reason="TableView.itemAtCell is Qt 6 only: qt_item_view on a TableView needs Qt 6",
)
def test_tableview_cells(view_scene: tuple[LoadedView, RefRegistry, MouseInput]) -> None:
    """Tableview cells."""
    view, reg, mouse = view_scene
    views = ItemViewActions(reg)
    table = _ref(view, reg, "table")
    assert 6 == views.item_view(table, action="count")["rows"]
    mouse.mouse(table, row=4, text=None)  # a row that must be scrolled into view first
    assert "kiwi" == view.rootObject().property("picked")
    views.item_view(table, action="select", text="pear")
    assert "pear" == view.rootObject().property("picked")


def _build_input_quick_widget() -> LoadedQuickWidget:
    """Build input quick widget."""
    widgets = native("QtQuickWidgets")
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    qw: LoadedQuickWidget = widgets.QQuickWidget()
    qw.setSource(QtCore.QUrl.fromLocalFile(str(FIXTURES / "input_view.qml")))
    qw.resize(320, 400)

    return qw


def test_quickwidget_host(qapp: QtWidgets.QApplication) -> None:
    """Quickwidget host."""
    qw = _build_input_quick_widget()
    qw.show()
    native("QtTest").QTest.qWaitForWindowExposed(qw)
    qapp.processEvents()

    try:
        reg = RefRegistry()
        mouse = MouseInput(reg)
        root = qw.rootObject()
        assert root is not None
        pad = _quick.as_qobject(root).findChild(QtCore.QObject, "pad")
        mouse.mouse(reg.register(pad))
        assert 1 == root.property("taps")
        assert isinstance(qw, QtWidgets.QWidget)
    finally:
        _destroy(qapp, qw)


def test_get_text_on_item_without_text(scene: Scene) -> None:
    """Get text on item without text."""
    assert "" == scene.interactor.get_text(scene.ref("area"))["text"]
    assert "Click me" == scene.interactor.get_text(scene.ref("button"))["text"]
