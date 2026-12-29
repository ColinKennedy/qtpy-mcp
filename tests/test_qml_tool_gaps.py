"""Qt Quick behaviour of the tools that were listed as unchecked or unsupported for QML.

Each tool here either works on Quick refs (window control, resize sweeps, timing, layout
check, key presses, signals) or rejects them with a message that names the right tool.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._qt import QT_BINDING, QtGui, QtWidgets
from qtpy_mcp.probe._quick_protocols import QuickItemLike
from qtpy_mcp.probe.api_inspector import ApiInspector
from qtpy_mcp.probe.graphics_qml import GraphicsQmlActions
from qtpy_mcp.probe.interactor import Interactor
from qtpy_mcp.probe.introspector import Introspector
from qtpy_mcp.probe.layout_inspector import LayoutInspector
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.scene_inspector import SceneInspector
from qtpy_mcp.probe.screenshotter import Screenshotter
from qtpy_mcp.probe.timing import TimingProbe
from qtpy_mcp.probe.trace import TraceRecorder
from qtpy_mcp.probe.vtk_inspector import VtkInspector
from qtpy_mcp.probe.window_control import WindowControl
from qtpy_mcp.reply_types import InputReply, MinSizeReply, SweepPoint, WindowClosedReply, WindowInfo
from tests.qml_core_support import LoadedView, has_quick, load_view, pump

pytestmark = [
    pytest.mark.qt,
    pytest.mark.skipif(not has_quick(), reason="binding has no QtQuick/QtQml/QtQuickWidgets"),
]


@pytest.fixture
def view(qapp: QtWidgets.QApplication) -> Iterator[LoadedView]:
    """A shown ``QQuickView``, closed after the test."""
    v = load_view()

    yield v
    v.close()
    v.deleteLater()
    pump(20)


@pytest.fixture
def registry() -> RefRegistry:
    """An empty ref registry."""
    return RefRegistry()


def _obj(registry: RefRegistry, ref: str) -> QuickItemLike:
    obj = registry.resolve_or_raise(ref)
    assert _quick.is_item(obj)

    return obj


def _item_ref(view: LoadedView, registry: RefRegistry, name: str) -> str:
    for item in _quick.iter_items(_quick.content_item(view)):
        if item.objectName() == name:
            return registry.register(item)

    raise AssertionError(f"no item {name}")


@pytest.fixture
def control(registry: RefRegistry) -> WindowControl:
    """A window control sharing the registry."""
    layout = LayoutInspector(registry)

    return WindowControl(registry, layout, Screenshotter(registry))


def _expect_normal_window_info(info: WindowInfo | WindowClosedReply, view: LoadedView) -> None:
    """Expect normal window info."""
    assert info["state"] == ["normal"]
    assert info["visible"] is True
    assert info["width"] == view.width()


# -------------------------------------------------------------- window control
def test_window_get_and_resize_a_quick_window(
    view: LoadedView, registry: RefRegistry, control: WindowControl
) -> None:
    """Window get and resize a quick window."""
    ref = _item_ref(view, registry, "saveButton")  # an item resolves to its window
    info = control.window("get", ref)
    _expect_normal_window_info(info, view)
    resized = control.window("resize", ref, width=400, height=500)
    assert (resized["width"], resized["height"]) == (400, 500)
    assert (view.width(), view.height()) == (400, 500)


def test_window_with_no_ref_finds_a_quick_window(view: LoadedView, control: WindowControl) -> None:
    """Window with no ref finds a quick window."""
    assert control.window("get")["visible"] is True


def test_window_rejects_a_non_window_ref(registry: RefRegistry, control: WindowControl) -> None:
    """Window rejects a non window ref."""
    from qtpy_mcp.probe._qt import QtCore

    ref = registry.register(QtCore.QObject())

    with pytest.raises(ValueError, match="not a QWidget or Quick item"):
        control.window("get", ref)


def _resize_to_two_sizes(
    control: WindowControl, registry: RefRegistry, view: LoadedView
) -> tuple[SweepPoint, SweepPoint]:
    """Resize to two sizes."""
    ref = registry.register(view)
    out = control.resize_sweep([[500, 740], [100, 100]], ref, screenshot=False)
    roomy, tiny = out["points"]

    return roomy, tiny


def _expect_only_tiny_clipped(roomy: SweepPoint, tiny: SweepPoint) -> None:
    """Expect only tiny clipped."""
    assert roomy["clipping"] == 0
    assert tiny["clipping"] > 0
    assert {i["type"] for i in tiny["issues"]} == {"clipped_by_window"}


def test_resize_sweep_reports_items_the_window_cuts_off(
    view: LoadedView, registry: RefRegistry, control: WindowControl
) -> None:
    """Resize sweep reports items the window cuts off."""
    roomy, tiny = _resize_to_two_sizes(control, registry, view)
    _expect_only_tiny_clipped(roomy, tiny)
    assert (view.width(), view.height()) == (500, 740)  # restored


def _expect_verified_minimum(out: MinSizeReply) -> None:
    """Expect verified minimum."""
    assert out["verified"] is True
    assert 0 < out["min_width"] < 800
    assert 0 < out["min_height"] < 600


@pytest.mark.slow
def test_find_min_size_on_a_quick_window(
    view: LoadedView, registry: RefRegistry, control: WindowControl
) -> None:
    """Find min size on a quick window."""
    out = control.find_min_size(registry.register(view))
    _expect_verified_minimum(out)


def test_dock_rejects_a_quick_ref(
    view: LoadedView, registry: RefRegistry, control: WindowControl
) -> None:
    """Dock rejects a quick ref."""
    with pytest.raises(ValueError, match="Qt Quick object, not a dock or toolbar"):
        control.dock("list", _item_ref(view, registry, "saveButton"))


# -------------------------------------------------------------------- layout
def test_layout_check_scans_quick_windows(view: LoadedView, registry: RefRegistry) -> None:
    """Layout check scans quick windows."""
    result = LayoutInspector(registry).layout_check()
    assert result["scanned"] > 10
    view.resize(100, 100)
    pump(50)
    cut = LayoutInspector(registry).layout_check()["issues"]
    assert any(i["type"] == "clipped_by_window" and i.get("qml") for i in cut)


# -------------------------------------------------------------------- timing
def test_paint_time_measures_a_quick_frame(view: LoadedView, registry: RefRegistry) -> None:
    """Paint time measures a quick frame."""
    out = TimingProbe(registry).paint_time(_item_ref(view, registry, "saveButton"), repaints=2)
    assert out["qml"] is True
    assert len(out["samples_ms"]) == 2


def test_paint_time_rejects_a_repaint_count_that_would_freeze_the_gui(
    view: LoadedView, registry: RefRegistry
) -> None:
    """Paint time rejects a repaint count that would freeze the GUI."""
    ref = _item_ref(view, registry, "saveButton")

    with pytest.raises(ValueError, match="repaints must be between"):
        TimingProbe(registry).paint_time(ref, repaints=10**9)


def test_paint_time_rejects_a_ref_that_is_not_shown(registry: RefRegistry) -> None:
    """Paint time rejects a ref that is not shown."""
    from qtpy_mcp.probe._qt import QtCore

    with pytest.raises(ValueError, match="not a QWidget"):
        TimingProbe(registry).paint_time(registry.register(QtCore.QObject()))


def _expect_key_typed(out: InputReply, ref: str, registry: RefRegistry) -> None:
    """Expect key typed."""
    assert out["ok"] is True
    assert out["qml"] is True
    assert _obj(registry, ref).property("text") == "a"


# ------------------------------------------------------------- keys, signals
def test_key_press_goes_to_the_focused_quick_item(view: LoadedView, registry: RefRegistry) -> None:
    """Key press goes to the focused quick item."""
    ref = _item_ref(view, registry, "nameField")
    _quick.write_property(_obj(registry, ref), "focus", True)
    pump(30)
    out = Interactor(registry).key_press("a", ref)
    _expect_key_typed(out, ref, registry)


def test_signals_lists_qml_signals(view: LoadedView, registry: RefRegistry) -> None:
    """Signals lists QML signals."""
    ref = _item_ref(view, registry, "saveButton")
    names = {s["name"] for s in ApiInspector(registry).signals(ref)["signals"]}
    assert {"clicked", "pressed", "textChanged"} <= names


def test_invoke_slot_calls_a_qml_function(view: LoadedView, registry: RefRegistry) -> None:
    """Invoke slot calls a QML function."""
    ref = _item_ref(view, registry, "card_0")
    before = _obj(registry, ref).property("clicks")
    out = Interactor(registry).invoke_slot(ref, "bump", [3])
    assert out["ok"] is True
    assert _obj(registry, ref).property("clicks") == before + 3


def test_trace_captures_a_quick_window(
    view: LoadedView, registry: RefRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Trace captures a quick window."""
    monkeypatch.setenv("QTPY_MCP_EVIDENCE_DIR", str(tmp_path))
    shots = Screenshotter(registry)
    tracer = TraceRecorder(registry, shots, Introspector(registry))
    trace = tracer.trace_start("quick")
    step = tracer.trace_capture(trace["trace_id"], "initial", ref=registry.register(view))
    assert step["width"] > 0
    assert step["widget_count"] > 0


# ----------------------------------------------------- documented rejections
@pytest.mark.parametrize(
    ("label", "call", "match"),
    [
        (
            "qt_scene_snapshot",
            lambda r, ref: SceneInspector(r).scene_snapshot(ref),
            "qt_snapshot",
        ),
        (
            "qt_graphics",
            lambda r, ref: GraphicsQmlActions(r).graphics(ref),
            "qt_click",
        ),
        (
            "qt_vtk_scene_info",
            lambda r, ref: VtkInspector(r).vtk_scene_info(ref),
            "qt_screenshot",
        ),
        (
            "qt_vtk_screenshot",
            lambda r, ref: VtkInspector(r).vtk_screenshot(ref),
            "qt_screenshot",
        ),
    ],
)
def test_widget_only_tools_reject_quick_refs_with_a_pointer(
    view: LoadedView,
    registry: RefRegistry,
    label: str,
    call: Callable[[RefRegistry, str], object],
    match: str,
) -> None:
    """Widget only tools reject quick refs with a pointer."""
    with pytest.raises(ValueError, match=f"Qt Quick object.*{match}|{match}"):
        call(registry, _item_ref(view, registry, "saveButton"))


def test_resolve_quick_is_the_one_resolver(view: LoadedView, registry: RefRegistry) -> None:
    """Resolve quick is the one resolver."""
    from qtpy_mcp.probe import _quick_input

    ref = _item_ref(view, registry, "saveButton")
    assert _quick.resolve_quick(registry, ref) is _quick_input.QuickInput(registry).resolve(ref)
    from qtpy_mcp.probe._qt import QtCore

    plain = registry.register(QtCore.QObject())

    with pytest.raises(ValueError, match="not a QQuickItem/QQuickWindow"):
        _quick.resolve_quick(registry, plain)


# ------------------------------------------------------ environment, dead items
def _point_size(item: QuickItemLike) -> float:
    """The point size of ``item``'s font."""
    font = item.property("font")
    assert isinstance(font, QtGui.QFont)

    return font.pointSizeF()


@pytest.mark.skipif(
    QT_BINDING in ("PyQt5", "PySide2"), reason="Qt 5 Quick controls do not follow app palette"
)
def test_environment_palette_reaches_live_quick_controls_and_font_new_ones(
    view: LoadedView, registry: RefRegistry
) -> None:
    """Environment palette reaches live quick controls and font new ones."""
    from qtpy_mcp.probe.environment import EnvironmentSimulator

    button = _obj(registry, _item_ref(view, registry, "saveButton"))
    light = _quick.qml_eval(button, "palette.button.toString()")
    before = _point_size(button)
    sim = EnvironmentSimulator()
    sim.set_environment(palette="dark", font_size=before + 7)

    try:
        pump(50)
        assert _quick.qml_eval(button, "palette.button.toString()") != light
        # Quick copies the app font when an item is created: live items keep theirs.
        assert _point_size(button) == before
        fresh = load_view()

        try:
            new_button = _obj(registry, _item_ref(fresh, registry, "saveButton"))
            assert _point_size(new_button) == before + 7
        finally:
            fresh.close()
            fresh.deleteLater()
    finally:
        sim.set_environment(reset=True)

    pump(300)
    assert _quick.qml_eval(button, "palette.button.toString()") == light


def test_snapshot_reports_destroyed_items_instead_of_skipping(
    view: LoadedView, registry: RefRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Snapshot reports destroyed items instead of skipping."""
    real = _quick.is_alive

    def pretend_dead(obj: object) -> bool:
        """Report the status label as destroyed."""
        return real(obj) and not (_quick.is_item(obj) and obj.objectName() == "statusLabel")

    monkeypatch.setattr(_quick, "is_alive", pretend_dead)
    tree = Introspector(registry).snapshot()["tree"]
    assert "destroyed item(s) skipped" in tree
    assert "statusLabel" not in tree
