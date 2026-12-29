"""QML coverage for tools that only handled widgets: menus, actions, tooltips, windows, layout.

Real QtQuick scene from ``tests/fixtures/qml/parity.qml``; skipped when QtQuick is missing.
"""

from __future__ import annotations

import gc
import os
from collections.abc import Iterator

import pytest

from qtpy_mcp.probe._qt import QtCore, QtWidgets

os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

from qtpy_mcp.probe.interactor import Interactor
from qtpy_mcp.probe.introspector import Introspector
from qtpy_mcp.probe.layout_inspector import LayoutInspector
from qtpy_mcp.probe.locators import LocatorService
from qtpy_mcp.probe.screenshotter import Screenshotter
from qtpy_mcp.probe.window_control import WindowControl
from tests.test_qml_input import QtQuick, Scene, _destroy


class ParityScene(Scene):
    """A scene with the inspection tools as well."""

    def __init__(self, qapp: QtWidgets.QApplication) -> None:
        """Load the parity scene and its inspectors."""
        super().__init__(qapp, "parity.qml")
        self.introspector = Introspector(self.reg)
        self.layout = LayoutInspector(self.reg)
        self.windows = WindowControl(self.reg, self.layout, Screenshotter(self.reg))
        self.trigger = Interactor(self.reg).trigger_action


@pytest.fixture
def scene(qapp: QtWidgets.QApplication) -> Iterator[ParityScene]:
    """A loaded QML scene, destroyed after the test."""
    s = ParityScene(qapp)

    yield s
    _destroy(qapp, s.window, s.engine)


def test_set_value_slider_spin_combo(scene: ParityScene) -> None:
    """Set value slider spin combo."""
    assert scene.actions.set_value(scene.ref("slider"), 60)["ok"]
    assert scene.actions.set_value(scene.ref("spin"), 5)["value"] == 5
    assert scene.actions.set_value(scene.ref("combo"), "Blue")["text"] == "Blue"


def test_tooltip_is_read_from_a_quick_item(scene: ParityScene) -> None:
    """Tooltip is read from a quick item."""
    hint = scene.actions.read_hint("tooltip", scene.ref("hinted"))
    assert hint["text"] == "Does a thing"
    assert scene.actions.read_hint("tooltip", scene.ref("saveButton"))["text"] == ""


def test_menu_items_lists_a_qml_menu(scene: ParityScene) -> None:
    """Menu items lists a QML menu."""
    items = scene.introspector.menu_items(scene.ref("fileMenu"))["actions"]
    by_text = {i["text"]: i for i in items if not i["separator"]}
    assert set(by_text) >= {"Open", "Export", "Disabled"}
    assert by_text["Export"]["submenu"] is True
    assert by_text["Disabled"]["enabled"] is False
    assert any(i["separator"] for i in items)


def test_menu_path_walks_a_menu_bar(scene: ParityScene) -> None:
    """Menu path walks a menu bar."""
    result = scene.actions.menu_path("File > Export > PNG")
    assert result["ok"] and result["path"] == ["File", "Export", "PNG"]
    assert scene.prop("status") == "png"
    scene.actions.menu_path("File > Open", ref=scene.reg.register(scene.window))
    assert scene.prop("status") == "open"


def test_menu_path_lists_and_rejects(scene: ParityScene) -> None:
    """Menu path lists and rejects."""
    listing = scene.actions.menu_path("File", action="list")
    assert "Open" in [i["text"] for i in listing["items"]]

    with pytest.raises(ValueError, match="No menu item 'Nope'"):
        scene.actions.menu_path("File > Nope")

    with pytest.raises(ValueError, match="disabled"):
        scene.actions.menu_path("File > Disabled")


def test_trigger_action_on_menu_action_and_control(scene: ParityScene) -> None:
    """Trigger action on menu action and control."""
    scene.trigger(scene.ref("fileMenu"), action_text="Open")
    assert scene.prop("status") == "open"
    scene.interactor.trigger_action(scene.ref("saveButton"), action_text="Save")
    assert scene.prop("status") == "saved"

    with pytest.raises(ValueError, match="disabled"):
        scene.trigger(scene.ref("fileMenu"), action_text="Disabled")

    with pytest.raises(ValueError, match="No action matching"):
        scene.trigger(scene.ref("fileMenu"), action_text="Nope")


def test_locator_for_a_quick_item_round_trips(scene: ParityScene) -> None:
    """Locator for a quick item round trips."""
    from qtpy_mcp.probe.locators import LocatorService

    service = LocatorService(scene.reg)
    ref = scene.ref("saveButton")
    result = service.generate_locator(ref)
    assert result["locator"]["kind"] == "quick"
    assert result["strategy"] == "object_name" and result["unique"]
    resolved = service.resolve_locator(result["locator"])
    assert resolved["count"] == 1
    assert scene.reg.resolve(resolved["refs"][0]) is scene.reg.resolve(ref)


def test_locator_falls_back_to_tree_path_for_an_unnamed_item(scene: ParityScene) -> None:
    """Locator falls back to tree path for an unnamed item."""
    from qtpy_mcp.probe.locators import LocatorService

    service = LocatorService(scene.reg)
    hinted = scene.window.findChild(QtQuick.QQuickItem, "hinted")
    unnamed = hinted.parentItem()  # the unnamed Column that holds the controls
    assert not unnamed.objectName()
    ref = scene.reg.register(unnamed)
    result = service.generate_locator(ref)
    assert result["unique"]
    assert service.resolve_locator(result["locator"])["count"] == 1


def _resolve_locator_twice(
    LocatorService: type[LocatorService], scene: ParityScene, window_ref: str
) -> None:
    """Resolve locator twice."""
    service = LocatorService(scene.reg)

    for _ in range(2):
        found = service.resolve_locator(
            {"version": 1, "kind": "quick", "strategy": "object_name", "object_name": "saveButton"}
        )
        assert found["count"] == 1
        gc.collect()
        assert scene.reg.resolve(window_ref) is not None
        assert scene.window.title() == "QmlParity"


def test_window_ref_survives_a_locator_resolve(scene: ParityScene) -> None:
    """Walking items must not turn an earlier ref to their window into a deleted wrapper.

    PySide made ``item.window()`` a wrapper child of the item, so freeing the item wrappers at
    the end of a walk invalidated the window wrapper held by the registry.
    """
    from qtpy_mcp.probe.locators import LocatorService

    window_ref = scene.reg.register(scene.window)
    _resolve_locator_twice(LocatorService, scene, window_ref)


def test_qml_eval_keeps_the_scope_wrapper_valid(scene: ParityScene) -> None:
    """``qml_eval`` on a menu must not leave the menu's own wrapper deleted (PySide 6.5)."""
    from qtpy_mcp.probe import _quick

    menu = scene.window.findChild(QtCore.QObject, "fileMenu")
    assert menu is not None

    for _ in range(2):
        assert _quick.qml_eval(menu, "count") == 4
        gc.collect()
        assert menu.objectName() == "fileMenu"
