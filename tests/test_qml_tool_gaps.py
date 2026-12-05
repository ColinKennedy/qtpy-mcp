"""Qt Quick behaviour of the tools that were listed as unchecked or unsupported for QML.

Each tool here either works on Quick refs (window control, resize sweeps, timing, layout
check, key presses, signals) or rejects them with a message that names the right tool.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._qt import QT_BINDING
from qtpy_mcp.probe.api_inspector import ApiInspector
from qtpy_mcp.probe.graphics_qml import GraphicsQmlActions
from qtpy_mcp.probe.interactor import Interactor
from qtpy_mcp.probe.introspector import Introspector
from qtpy_mcp.probe.layout_inspector import LayoutInspector
from qtpy_mcp.probe.locators import LocatorService
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.scene_inspector import SceneInspector
from qtpy_mcp.probe.screenshotter import Screenshotter
from qtpy_mcp.probe.timing import TimingProbe
from qtpy_mcp.probe.trace import TraceRecorder
from qtpy_mcp.probe.vtk_inspector import VtkInspector
from qtpy_mcp.probe.widget_actions import WidgetActions
from qtpy_mcp.probe.window_control import WindowControl
from tests.qml_core_support import has_quick, load_view, pump

pytestmark = [
    pytest.mark.qt,
    pytest.mark.skipif(not has_quick(), reason="binding has no QtQuick/QtQml/QtQuickWidgets"),
]


@pytest.fixture
def view(qapp: Any) -> Iterator[Any]:
    v = load_view()
    yield v
    v.close()
    v.deleteLater()
    pump(20)


@pytest.fixture
def registry() -> RefRegistry:
    return RefRegistry()


def _obj(registry: RefRegistry, ref: str) -> Any:
    return registry.resolve_or_raise(ref)


def _item_ref(view: Any, registry: RefRegistry, name: str) -> str:
    for item in _quick.iter_items(_quick.content_item(view)):
        if item.objectName() == name:
            return registry.register(item)
    raise AssertionError(f"no item {name}")


@pytest.fixture
def control(registry: RefRegistry) -> WindowControl:
    layout = LayoutInspector(registry)
    return WindowControl(registry, layout, Screenshotter(registry))


# -------------------------------------------------------------- window control
def test_window_get_and_resize_a_quick_window(
    view: Any, registry: RefRegistry, control: WindowControl
) -> None:
    ref = _item_ref(view, registry, "saveButton")  # an item resolves to its window
    info = control.window("get", ref)
    assert info["state"] == ["normal"]
    assert info["visible"] is True
    assert info["width"] == view.width()
    resized = control.window("resize", ref, width=400, height=500)
    assert (resized["width"], resized["height"]) == (400, 500)
    assert (view.width(), view.height()) == (400, 500)


def test_window_with_no_ref_finds_a_quick_window(view: Any, control: WindowControl) -> None:
    assert control.window("get")["visible"] is True


def test_window_rejects_a_non_window_ref(registry: RefRegistry, control: WindowControl) -> None:
    from qtpy_mcp.probe._qt import QtCore

    ref = registry.register(QtCore.QObject())
    with pytest.raises(ValueError, match="not a QWidget or Quick item"):
        control.window("get", ref)


def test_resize_sweep_reports_items_the_window_cuts_off(
    view: Any, registry: RefRegistry, control: WindowControl
) -> None:
    ref = registry.register(view)
    out = control.resize_sweep([[500, 740], [100, 100]], ref, screenshot=False)
    roomy, tiny = out["points"]
    assert roomy["clipping"] == 0
    assert tiny["clipping"] > 0
    assert {i["type"] for i in tiny["issues"]} == {"clipped_by_window"}
    assert (view.width(), view.height()) == (500, 740)  # restored


def test_find_min_size_on_a_quick_window(
    view: Any, registry: RefRegistry, control: WindowControl
) -> None:
    out = control.find_min_size(registry.register(view))
    assert out["verified"] is True
    assert 0 < out["min_width"] < 800
    assert 0 < out["min_height"] < 600


def test_dock_rejects_a_quick_ref(view: Any, registry: RefRegistry, control: WindowControl) -> None:
    with pytest.raises(ValueError, match="Qt Quick object, not a dock or toolbar"):
        control.dock("list", _item_ref(view, registry, "saveButton"))


# -------------------------------------------------------------------- layout
def test_layout_check_scans_quick_windows(view: Any, registry: RefRegistry) -> None:
    result = LayoutInspector(registry).layout_check()
    assert result["scanned"] > 10
    view.resize(100, 100)
    pump(50)
    cut = LayoutInspector(registry).layout_check()["issues"]
    assert any(i["type"] == "clipped_by_window" and i.get("qml") for i in cut)


# -------------------------------------------------------------------- timing
def test_paint_time_measures_a_quick_frame(view: Any, registry: RefRegistry) -> None:
    out = TimingProbe(registry).paint_time(_item_ref(view, registry, "saveButton"), repaints=2)
    assert out["qml"] is True
    assert len(out["samples_ms"]) == 2


def test_paint_time_rejects_a_ref_that_is_not_shown(registry: RefRegistry) -> None:
    from qtpy_mcp.probe._qt import QtCore

    with pytest.raises(ValueError, match="not a QWidget"):
        TimingProbe(registry).paint_time(registry.register(QtCore.QObject()))


# ------------------------------------------------------------- keys, signals
def test_key_press_goes_to_the_focused_quick_item(view: Any, registry: RefRegistry) -> None:
    ref = _item_ref(view, registry, "nameField")
    _quick.write_property(_obj(registry, ref), "focus", True)
    pump(30)
    out = Interactor(registry).key_press("a", ref)
    assert out["ok"] is True
    assert out["qml"] is True
    assert _obj(registry, ref).property("text") == "a"


def test_signals_lists_qml_signals(view: Any, registry: RefRegistry) -> None:
    ref = _item_ref(view, registry, "saveButton")
    names = {s["name"] for s in ApiInspector(registry).signals(ref)["signals"]}
    assert {"clicked", "pressed", "textChanged"} <= names


def test_invoke_slot_calls_a_qml_function(view: Any, registry: RefRegistry) -> None:
    ref = _item_ref(view, registry, "card_0")
    before = _obj(registry, ref).property("clicks")
    out = Interactor(registry).invoke_slot(ref, "bump", [3])
    assert out["ok"] is True
    assert _obj(registry, ref).property("clicks") == before + 3


def test_trace_captures_a_quick_window(
    view: Any, registry: RefRegistry, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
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
            "qt_generate_locator",
            lambda r, ref: LocatorService(r).generate_locator(ref),
            "Locators for QML items are not supported",
        ),
        (
            "qt_read_hint tooltip",
            lambda r, ref: WidgetActions(r).read_hint("tooltip", ref),
            "ToolTip.text",
        ),
        (
            "qt_menu",
            lambda r, ref: WidgetActions(r).menu_path("File", ref),
            "context_menu",
        ),
        (
            "qt_menu_items",
            lambda r, ref: Introspector(r).menu_items(ref),
            "not a QMenu",
        ),
        (
            "qt_trigger_action",
            lambda r, ref: Interactor(r).trigger_action(ref, action_index=0),
            "qt_click",
        ),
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
    view: Any, registry: RefRegistry, label: str, call: Any, match: str
) -> None:
    with pytest.raises(ValueError, match=f"Qt Quick object.*{match}|{match}"):
        call(registry, _item_ref(view, registry, "saveButton"))


def test_resolve_quick_is_the_one_resolver(view: Any, registry: RefRegistry) -> None:
    from qtpy_mcp.probe import _quick_input

    ref = _item_ref(view, registry, "saveButton")
    assert _quick.resolve_quick(registry, ref) is _quick_input.QuickInput(registry).resolve(ref)
    from qtpy_mcp.probe._qt import QtCore

    plain = registry.register(QtCore.QObject())
    with pytest.raises(ValueError, match="not a QQuickItem/QQuickWindow"):
        _quick.resolve_quick(registry, plain)


# ------------------------------------------------------ environment, dead items
@pytest.mark.skipif(
    QT_BINDING in ("PyQt5", "PySide2"), reason="Qt 5 Quick controls do not follow app palette"
)
def test_environment_palette_reaches_live_quick_controls_and_font_new_ones(
    view: Any, registry: RefRegistry
) -> None:
    from qtpy_mcp.probe.environment import EnvironmentSimulator

    button = _obj(registry, _item_ref(view, registry, "saveButton"))
    light = _quick.qml_eval(button, "palette.button.toString()")
    before = button.property("font").pointSizeF()
    sim = EnvironmentSimulator()
    sim.set_environment(palette="dark", font_size=before + 7)
    try:
        pump(50)
        assert _quick.qml_eval(button, "palette.button.toString()") != light
        # Quick copies the app font when an item is created: live items keep theirs.
        assert button.property("font").pointSizeF() == before
        fresh = load_view()
        try:
            new_button = _obj(registry, _item_ref(fresh, registry, "saveButton"))
            assert new_button.property("font").pointSizeF() == before + 7
        finally:
            fresh.close()
            fresh.deleteLater()
    finally:
        sim.set_environment(reset=True)
    pump(300)
    assert _quick.qml_eval(button, "palette.button.toString()") == light


def test_snapshot_reports_destroyed_items_instead_of_skipping(
    view: Any, registry: RefRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = _quick.is_alive

    def pretend_dead(obj: Any) -> bool:
        return real(obj) and not (_quick.is_item(obj) and obj.objectName() == "statusLabel")

    monkeypatch.setattr(_quick, "is_alive", pretend_dead)
    tree = Introspector(registry).snapshot()["tree"]
    assert "destroyed item(s) skipped" in tree
    assert "statusLabel" not in tree
