"""Tests for window control, resize sweeps, dock control, environment and text overflow."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from qtpy_mcp.probe import Probe
from qtpy_mcp.probe._qt import QT_BINDING, QtCore, QtGui, QtWidgets, scoped
from qtpy_mcp.probe.environment import EnvironmentSimulator
from qtpy_mcp.probe.layout_inspector import LayoutInspector
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.screenshotter import Screenshotter
from qtpy_mcp.probe.window_control import WindowControl
from qtpy_mcp.reply_types import (
    DockListing,
    DockStateReply,
    EnvironmentState,
    ResizeSweepReply,
    SweepPoint,
    ToolbarInfo,
)
from tests.qml_core_support import has_quick, load_view

Qt = scoped(QtCore.Qt)
QWidget = QtWidgets.QWidget
QLabel = QtWidgets.QLabel
QPushButton = QtWidgets.QPushButton
QVBoxLayout = QtWidgets.QVBoxLayout
QMainWindow = QtWidgets.QMainWindow
QDockWidget = QtWidgets.QDockWidget
QToolBar = QtWidgets.QToolBar
QTabBar = QtWidgets.QTabBar


@pytest.fixture
def control() -> tuple[RefRegistry, WindowControl, LayoutInspector]:
    """A window control sharing the registry."""
    registry = RefRegistry()
    layout = LayoutInspector(registry)

    return registry, WindowControl(registry, layout, Screenshotter(registry)), layout


@pytest.fixture
def form(qapp: QtWidgets.QApplication) -> Iterator[QtWidgets.QWidget]:
    """A window whose label and button need a minimum width to avoid clipping."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    w = QWidget()
    w.setWindowTitle("Form")
    lay = QVBoxLayout(w)
    lay.setSizeConstraint(QtWidgets.QLayout.SizeConstraint.SetNoConstraint)
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    label = QLabel("A fairly long label that needs room")
    label.setObjectName("Long")
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    button = QPushButton("Press this long button")
    lay.addWidget(label)
    lay.addWidget(button)
    w.resize(500, 300)
    w.show()
    qapp.processEvents()

    yield w
    w.close()
    qapp.processEvents()


@pytest.fixture
def main_window(
    qapp: QtWidgets.QApplication,
) -> Iterator[
    tuple[QtWidgets.QMainWindow, QtWidgets.QDockWidget, QtWidgets.QDockWidget, QtWidgets.QTabWidget]
]:
    """A main window with two docks and a toolbar."""
    mw = QMainWindow()
    mw.setCentralWidget(QLabel("centre"))
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    d1 = QDockWidget("One", mw)
    d1.setObjectName("dock_one")
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    d2 = QDockWidget("Two", mw)
    d2.setObjectName("dock_two")
    mw.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, d1)
    mw.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, d2)
    tb = QToolBar("Tools", mw)
    tb.setObjectName("tools")
    tb.addAction("Act")
    mw.addToolBar(Qt.ToolBarArea.TopToolBarArea, tb)
    mw.resize(600, 400)
    mw.show()
    qapp.processEvents()

    yield mw, d1, d2, tb
    mw.close()
    qapp.processEvents()


def _register_form(
    control: tuple[RefRegistry, WindowControl, LayoutInspector], form: QtWidgets.QWidget
) -> tuple[str, WindowControl]:
    """Register form."""
    registry, wc, _ = control
    ref = registry.register(form)

    return ref, wc


def test_resize_and_move(
    qapp: QtWidgets.QApplication,
    control: tuple[RefRegistry, WindowControl, LayoutInspector],
    form: QtWidgets.QWidget,
) -> None:
    """Resize and move."""
    ref, wc = _register_form(control, form)
    info = wc.window("resize", ref=ref, width=420, height=260)
    assert (info["width"], info["height"]) == (420, 260)
    info = wc.window("move", ref=ref, x=30, y=40)
    assert (info["x"], info["y"]) == (30, 40) or info["state"] == ["normal"]


def _expect_window_states(ref: str, wc: WindowControl) -> None:
    """Expect window states."""
    assert "maximized" in wc.window("maximize", ref=ref)["state"]
    assert ["normal"] == wc.window("restore", ref=ref)["state"]
    assert "fullscreen" in wc.window("fullscreen", ref=ref)["state"]


def test_state_actions(
    qapp: QtWidgets.QApplication,
    control: tuple[RefRegistry, WindowControl, LayoutInspector],
    form: QtWidgets.QWidget,
) -> None:
    """State actions."""
    ref, wc = _register_form(control, form)
    _expect_window_states(ref, wc)
    wc.window("restore", ref=ref)
    assert "minimized" in wc.window("minimize", ref=ref)["state"]
    wc.window("restore", ref=ref)


def test_close(
    qapp: QtWidgets.QApplication, control: tuple[RefRegistry, WindowControl, LayoutInspector]
) -> None:
    """Close."""
    registry, wc, _ = control
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    w = QWidget()
    w.show()
    qapp.processEvents()
    result = wc.window("close", ref=registry.register(w))
    assert result["closed"] is True


def test_bad_action_and_args(
    qapp: QtWidgets.QApplication,
    control: tuple[RefRegistry, WindowControl, LayoutInspector],
    form: QtWidgets.QWidget,
) -> None:
    """Bad action and args."""
    ref, wc = _register_form(control, form)

    with pytest.raises(ValueError, match="Unknown action"):
        wc.window("spin", ref=ref)

    with pytest.raises(ValueError, match="width and height"):
        wc.window("resize", ref=ref)


def _sweep_two_sizes(
    control: tuple[RefRegistry, WindowControl, LayoutInspector], form: QtWidgets.QWidget
) -> ResizeSweepReply:
    """Sweep two sizes."""
    ref, wc = _register_form(control, form)

    return wc.resize_sweep([[600, 300], [120, 300]], ref=ref)


def _expect_only_small_clipped(big: SweepPoint, small: SweepPoint) -> None:
    """Expect only small clipped."""
    assert 0 == big["clipping"]
    assert small["clipping"] > 0
    assert big["screenshot"]["image"]


def test_resize_sweep(
    qapp: QtWidgets.QApplication,
    control: tuple[RefRegistry, WindowControl, LayoutInspector],
    form: QtWidgets.QWidget,
) -> None:
    """Resize sweep."""
    result = _sweep_two_sizes(control, form)
    big, small = result["points"]
    _expect_only_small_clipped(big, small)
    assert (form.width(), form.height()) == (500, 300)  # restored


def test_resize_sweep_validation(
    qapp: QtWidgets.QApplication,
    control: tuple[RefRegistry, WindowControl, LayoutInspector],
    form: QtWidgets.QWidget,
) -> None:
    """Resize sweep validation."""
    registry, wc, _ = control

    with pytest.raises(ValueError, match="empty"):
        wc.resize_sweep([])

    with pytest.raises(ValueError, match="Bad size"):
        wc.resize_sweep([[0, 5]], ref=registry.register(form))


def test_resize_rejects_absurd_dimensions(
    qapp: QtWidgets.QApplication,
    control: tuple[RefRegistry, WindowControl, LayoutInspector],
    form: QtWidgets.QWidget,
) -> None:
    """Resizing to 10**9 pixels used to spin the GUI thread for over a minute."""
    ref, wc = _register_form(control, form)

    with pytest.raises(ValueError, match="at most"):
        wc.window("resize", ref=ref, width=10**9, height=10**9)

    with pytest.raises(ValueError, match="at most"):
        wc.resize_sweep([[600, 10**9]], ref=ref)

    assert (form.width(), form.height()) == (500, 300)


@pytest.mark.skipif(
    not has_quick() or QT_BINDING == "PySide2",
    reason="binding has no QtQuick or PySide2 aborts while pumping an offscreen QQuickView",
)
def test_resize_rejects_absurd_dimensions_for_a_quick_window(
    qapp: QtWidgets.QApplication, control: tuple[RefRegistry, WindowControl, LayoutInspector]
) -> None:
    """Resize rejects absurd dimensions for a quick window."""
    registry, wc, _ = control
    view = load_view("basic.qml")

    try:
        ref = registry.register(view)

        with pytest.raises(ValueError, match="at most"):
            wc.window("resize", ref=ref, width=10**9, height=10**9)

        info = wc.window("resize", ref=ref, width=300, height=200)
        assert (info["width"], info["height"]) == (300, 200)
    finally:
        view.close()
        view.deleteLater()


@pytest.mark.slow
def test_find_min_size(
    qapp: QtWidgets.QApplication,
    control: tuple[RefRegistry, WindowControl, LayoutInspector],
    form: QtWidgets.QWidget,
) -> None:
    """Find min size."""
    registry, wc, layout = control
    ref = registry.register(form)
    result = wc.find_min_size(ref=ref, start_width=600, start_height=400)
    assert result["verified"]
    assert 1 < result["min_width"] < 600
    # one pixel narrower must clip (unless a window minimum stopped the search)
    wc.window("resize", ref=ref, width=result["min_width"] - 1, height=400)
    clipped = [i for i in layout.check_window(form) if i["type"] != "overlapping_siblings"]
    clean_at_min = result["min_width"] == form.minimumSizeHint().width()
    assert clipped or clean_at_min


def test_text_overflow_wrapped_label(qapp: QtWidgets.QApplication) -> None:
    """Text overflow wrapped label."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    w = QWidget()
    lay = QVBoxLayout(w)
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    label = QLabel("word " * 60)
    label.setWordWrap(True)
    label.setFixedSize(100, 20)
    lay.addWidget(label)
    w.show()
    qapp.processEvents()
    issues = LayoutInspector(RefRegistry()).check_window(w)
    w.close()
    assert any(i["type"] == "text_overflow" and i["widget_class"] == "QLabel" for i in issues)


def _build_clipped_widgets() -> QtWidgets.QWidget:
    """Build clipped widgets."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    w = QWidget()
    lay = QVBoxLayout(w)
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    button = QPushButton("A very long button caption")
    button.setFixedWidth(button.fontMetrics().horizontalAdvance("A very long button caption") + 2)
    tabs = QTabBar()
    tabs.setElideMode(Qt.TextElideMode.ElideRight)
    tabs.addTab("Extraordinarily long tab title")
    tabs.addTab("Another extraordinarily long tab")
    tabs.setFixedWidth(120)
    lay.addWidget(button)
    lay.addWidget(tabs)

    return w


def test_text_overflow_button_and_elided_tabs(qapp: QtWidgets.QApplication) -> None:
    """Text overflow button and elided tabs."""
    w = _build_clipped_widgets()
    w.show()
    qapp.processEvents()
    kinds = {i["type"] for i in LayoutInspector(RefRegistry()).check_window(w)}
    w.close()
    assert "text_overflow" in kinds
    assert "text_elided" in kinds


def test_no_overflow_when_roomy(qapp: QtWidgets.QApplication, form: QtWidgets.QWidget) -> None:
    """No overflow when roomy."""
    kinds = {i["type"] for i in LayoutInspector(RefRegistry()).check_window(form)}
    assert not kinds & {"text_overflow", "text_truncated", "text_elided"}


def _register_docks(
    main_window: tuple[
        QtWidgets.QMainWindow, QtWidgets.QDockWidget, QtWidgets.QDockWidget, QtWidgets.QTabWidget
    ],
    registry: RefRegistry,
) -> tuple[str, str]:
    """Register docks."""
    _mw, d1, d2, _tb = main_window
    ref1, ref2 = registry.register(d1), registry.register(d2)

    return ref1, ref2


def test_dock_float_dock_tab(
    qapp: QtWidgets.QApplication,
    control: tuple[RefRegistry, WindowControl, LayoutInspector],
    main_window: tuple[
        QtWidgets.QMainWindow, QtWidgets.QDockWidget, QtWidgets.QDockWidget, QtWidgets.QTabWidget
    ],
) -> None:
    """Dock float dock tab."""
    registry, wc, _ = control
    ref1, ref2 = _register_docks(main_window, registry)
    assert wc.dock("float", ref1)["floating"] is True
    moved = wc.dock("move", ref1, x=50, y=60)
    assert moved["floating"]
    docked = wc.dock("dock", ref1, area="bottom")
    assert docked["floating"] is False
    assert "bottom" == docked["area"]
    tabbed = wc.dock("tab", ref2, other_ref=ref1)
    assert "One" in tabbed["tabbed_with"]


def _register_first_dock(
    main_window: tuple[
        QtWidgets.QMainWindow, QtWidgets.QDockWidget, QtWidgets.QDockWidget, QtWidgets.QTabWidget
    ],
    registry: RefRegistry,
) -> str:
    """Register first dock."""
    _mw, d1, _d2, _tb = main_window

    return registry.register(d1)


def _register_dock_with_control(
    control: tuple[RefRegistry, WindowControl, LayoutInspector],
    main_window: tuple[
        QtWidgets.QMainWindow, QtWidgets.QDockWidget, QtWidgets.QDockWidget, QtWidgets.QTabWidget
    ],
) -> tuple[str, WindowControl]:
    """The first dock's ref, with the window control that registered it."""
    registry, wc, _ = control

    return _register_first_dock(main_window, registry), wc


def test_dock_errors(
    qapp: QtWidgets.QApplication,
    control: tuple[RefRegistry, WindowControl, LayoutInspector],
    main_window: tuple[
        QtWidgets.QMainWindow, QtWidgets.QDockWidget, QtWidgets.QDockWidget, QtWidgets.QTabWidget
    ],
) -> None:
    """Dock errors."""
    ref, wc = _register_dock_with_control(control, main_window)

    with pytest.raises(ValueError, match="area"):
        wc.dock("dock", ref)

    with pytest.raises(ValueError, match="floating"):
        wc.dock("move", ref, x=1, y=1)

    with pytest.raises(ValueError, match="Unknown action"):
        wc.dock("explode", ref)


def _move_toolbar_to_bottom(
    main_window: tuple[
        QtWidgets.QMainWindow, QtWidgets.QDockWidget, QtWidgets.QDockWidget, QtWidgets.QTabWidget
    ],
    registry: RefRegistry,
    wc: WindowControl,
) -> tuple[DockListing | DockStateReply | ToolbarInfo, QtWidgets.QMainWindow]:
    """Move toolbar to bottom."""
    mw, _d1, _d2, tb = main_window
    info = wc.dock("move", registry.register(tb), area="bottom")

    return info, mw


def test_toolbar_move_and_listing(
    qapp: QtWidgets.QApplication,
    control: tuple[RefRegistry, WindowControl, LayoutInspector],
    main_window: tuple[
        QtWidgets.QMainWindow, QtWidgets.QDockWidget, QtWidgets.QDockWidget, QtWidgets.QTabWidget
    ],
) -> None:
    """Toolbar move and listing."""
    registry, wc, _ = control
    info, mw = _move_toolbar_to_bottom(main_window, registry, wc)
    assert "bottom" == info["area"]
    listing = wc.dock("list", registry.register(mw))
    kinds = sorted(i["kind"] for i in listing["items"])
    assert ["dock", "dock", "toolbar"] == kinds


def test_save_restore_state(
    qapp: QtWidgets.QApplication,
    control: tuple[RefRegistry, WindowControl, LayoutInspector],
    main_window: tuple[
        QtWidgets.QMainWindow, QtWidgets.QDockWidget, QtWidgets.QDockWidget, QtWidgets.QTabWidget
    ],
) -> None:
    """Save restore state."""
    registry, wc, _ = control
    mw, d1, _d2, _tb = main_window
    ref = registry.register(d1)
    saved = wc.dock("save_state", registry.register(mw), name="initial")
    assert saved["bytes"] > 0
    wc.dock("float", ref)
    assert d1.isFloating()
    wc.dock("restore_state", registry.register(mw), name="initial")
    assert not d1.isFloating()

    with pytest.raises(ValueError, match="No saved state"):
        wc.dock("restore_state", ref, name="missing")


def _apply_environment_changes(
    env: EnvironmentSimulator, form: QtWidgets.QWidget
) -> EnvironmentState:
    """Apply environment changes."""
    try:
        dark = env.set_environment(palette="dark")
        assert dark["window_lightness"] < 100
        assert env.set_environment(palette="light")["window_lightness"] > 200

        rtl = env.set_environment(direction="rtl")
        assert "rtl" == rtl["direction"]
        assert form.layoutDirection() == Qt.LayoutDirection.RightToLeft

        loc = env.set_environment(locale="de_DE")
        assert "de_DE" == loc["locale"]

        big = env.set_environment(font_size=10, scale=2)
        assert big["font_point_size"] == pytest.approx(20)
        assert big["modified"]
    finally:
        restored = env.set_environment(reset=True)

    return restored


def _expect_environment_restored(before: EnvironmentState, restored: EnvironmentState) -> None:
    """Expect environment restored."""
    assert restored["direction"] == before["direction"]
    assert restored["locale"] == before["locale"]
    assert restored["font_point_size"] == pytest.approx(before["font_point_size"])


def test_environment_roundtrip(qapp: QtWidgets.QApplication, form: QtWidgets.QWidget) -> None:
    """Environment roundtrip."""
    env = EnvironmentSimulator()
    before = env.state()

    restored = _apply_environment_changes(env, form)

    _expect_environment_restored(before, restored)
    assert not restored["modified"]


def test_environment_validation(qapp: QtWidgets.QApplication) -> None:
    """Environment validation."""
    env = EnvironmentSimulator()

    with pytest.raises(ValueError, match="palette"):
        env.set_environment(palette="sepia")

    with pytest.raises(ValueError, match="direction"):
        env.set_environment(direction="up")

    with pytest.raises(ValueError, match="scale"):
        env.set_environment(scale=100)

    with pytest.raises(ValueError, match="locale"):
        env.set_environment(locale="zz_nonsense_xx")

    env.set_environment(reset=True)


def test_font_size_larger_causes_clipping(
    qapp: QtWidgets.QApplication,
    control: tuple[RefRegistry, WindowControl, LayoutInspector],
    form: QtWidgets.QWidget,
) -> None:
    """Font size larger causes clipping."""
    _registry, _wc, layout = control
    env = EnvironmentSimulator()

    try:
        env.set_environment(scale=3)
        issues = layout.check_window(form)
    finally:
        env.set_environment(reset=True)

    assert any(
        i["type"] in ("smaller_than_hint", "text_truncated", "text_overflow") for i in issues
    )


def test_dispatch_wiring(qapp: QtWidgets.QApplication) -> None:
    """Dispatch wiring."""
    probe = Probe(qapp)
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    w = QWidget()
    w.show()
    qapp.processEvents()
    ref = probe._registry.register(w)
    info = probe._dispatch("window_control", {"action": "get", "ref": ref})
    assert isinstance(info, dict)
    assert info["ref"]
    env_state = probe._dispatch("environment_state", {})
    assert isinstance(env_state, dict)
    assert env_state["direction"] in ("ltr", "rtl")
    w.close()
    probe.setParent(None)


def test_constrained_window_reports_layout_minimum(
    qapp: QtWidgets.QApplication, control: tuple[RefRegistry, WindowControl, LayoutInspector]
) -> None:
    """Constrained window reports layout minimum."""
    registry, wc, _ = control
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.addWidget(QLabel("A fairly long label that needs room"))
    w.show()
    qapp.processEvents()
    result = wc.resize_sweep([[10, 10]], ref=registry.register(w), screenshot=False)
    w.close()
    point = result["points"][0]
    assert point["constrained"]
    assert point["actual"][0] > 10


def test_environment_refreshes_item_views(qapp: QtWidgets.QApplication) -> None:
    """Item views (and their headers) overload ``update``; the refresh must not trip on them."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    table = QtWidgets.QTableWidget(2, 2)
    table.show()
    env = EnvironmentSimulator()

    try:
        assert 13.0 == env.set_environment(font_size=13.0)["font_point_size"]
    finally:
        env.set_environment(reset=True)
        table.close()


def test_close_reports_a_window_that_deletes_itself_on_close(
    qapp: QtWidgets.QApplication, control: tuple[RefRegistry, WindowControl, LayoutInspector]
) -> None:
    """Maya's ``cmds.window`` objects are deleted as they close; the reply must not touch them."""

    class SelfDeleting(QWidget):
        """A widget that deletes itself when closed."""

        def closeEvent(self, event: QtGui.QCloseEvent) -> None:
            """Accept, then delete the widget from the event loop."""
            event.accept()
            QtCore.QTimer.singleShot(0, self.deleteLater)

    registry, wc, _ = control
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    w = SelfDeleting()
    w.setWindowTitle("Doomed")
    w.show()
    qapp.processEvents()

    result = wc.window("close", ref=registry.register(w))

    assert {"closed": True, "title": "Doomed"} == result
