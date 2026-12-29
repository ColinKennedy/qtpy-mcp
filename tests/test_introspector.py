"""Tests for the Introspector module."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest

from qtpy_mcp.probe.introspector import _MAX_PROPERTY_LENGTH

if TYPE_CHECKING:
    from qtpy_mcp.probe._qt import QtWidgets
    from qtpy_mcp.probe.introspector import Introspector
    from qtpy_mcp.probe.ref_registry import RefRegistry
    from qtpy_mcp.reply_types import MenuEntry, SnapshotReply, WidgetDetailsReply


LONG_STYLE_CHARS = _MAX_PROPERTY_LENGTH * 40
MAX_TRUNCATED_STYLE_LEN = _MAX_PROPERTY_LENGTH + 100


def test_snapshot_returns_tree(qapp, sample_window, introspector):
    """The snapshot counts widgets, names the window and assigns refs."""
    result = introspector.snapshot(max_depth=10)
    assert result["widget_count"] > 0
    tree = result["tree"]
    assert "MainWindow" in tree
    assert "[ref=w" in tree


def _assert_key_widgets(tree: str) -> None:
    """Assert the snapshot names the key widgets."""
    assert "ProjectExplorer" in tree
    assert "SearchField" in tree
    assert "IncrementButton" in tree


def test_snapshot_contains_key_widgets(qapp, sample_window, introspector):
    """The snapshot includes the named widgets of the sample app."""
    result = introspector.snapshot()
    tree = result["tree"]
    _assert_key_widgets(tree)
    assert "CounterLabel" in tree


def _assert_tree_items(tree: str) -> None:
    """Assert the snapshot lists the tree items."""
    assert "Wells" in tree
    assert "SGS-1" in tree
    assert "[ref=i" in tree


def test_snapshot_shows_tree_items(qapp, sample_window, introspector):
    """The snapshot includes tree items with item refs."""
    result = introspector.snapshot()
    tree = result["tree"]
    _assert_tree_items(tree)


def _assert_search_field(details: WidgetDetailsReply) -> None:
    """Assert the details describe the search field."""
    assert details["class"] == "QLineEdit"
    assert details["objectName"] == "SearchField"
    assert "geometry" in details


def _first_ref(tree: str, name: str) -> str | None:
    """Return the ref on the first snapshot line that mentions ``name``."""
    for line in tree.split("\n"):
        if name in line and "[ref=" in line:
            start = line.index("[ref=") + 5

            return line[start : line.index("]", start)]

    return None


def _search_field_details(introspector: Introspector) -> WidgetDetailsReply:
    """Return the details of the search field found in a snapshot."""
    ref = _search_field_ref(introspector)

    if ref is None:
        pytest.fail("SearchField not found in snapshot")

    return introspector.widget_details(ref)


def test_widget_details(qapp, sample_window, introspector, registry):
    # First take a snapshot to populate the registry
    """Details include class, properties and the parent chain."""
    introspector.snapshot()

    # Find the SearchField ref
    details = _search_field_details(introspector)
    _assert_search_field(details)
    assert "properties" in details
    assert len(details["parent_chain"]) > 0


def test_widget_details_unknown_ref(qapp, sample_window, introspector):
    """Details of a ref that does not exist raise."""
    introspector.snapshot()

    with pytest.raises(ValueError, match="not found"):
        introspector.widget_details("w9999")


def test_list_windows(qapp, sample_window, introspector):
    """The sample main window appears in the window list."""
    result = introspector.list_windows()
    windows = result["windows"]
    assert len(windows) >= 1
    main = [w for w in windows if w["objectName"] == "MainWindow" and w["visible"]]
    assert len(main) >= 1


def test_object_tree(qapp, sample_window, introspector):
    """The object tree reaches below the main window."""
    result = introspector.object_tree(max_depth=5)
    assert result["count"] > 1
    assert "MainWindow" in result["tree"]


def test_snapshot_returns_generation(qapp, sample_window, introspector):
    """Each snapshot has a higher generation than the one before."""
    r1 = introspector.snapshot()
    gen1 = r1["generation"]
    r2 = introspector.snapshot()
    gen2 = r2["generation"]
    assert gen2 > gen1


def _search_field_ref(introspector: Introspector) -> str | None:
    """Return the ref of the search field from a new snapshot."""
    tree = introspector.snapshot()["tree"]

    return _first_ref(tree, "SearchField")


def test_widget_details_does_not_invalidate_refs(qapp, sample_window, introspector, registry):
    """Refs stay valid after reading widget details."""
    ref = _search_field_ref(introspector)

    assert ref is not None

    introspector.widget_details(ref)

    # Ref should still resolve after widget_details
    assert registry.resolve(ref) is not None


def _main_window_ref(introspector: Introspector) -> str | None:
    """Return the ref of the main window from a new snapshot."""
    tree = introspector.snapshot()["tree"]

    return _first_ref(tree, "MainWindow")


def test_object_tree_with_root_ref_preserves_refs(qapp, sample_window, introspector, registry):
    """Refs stay valid after an object tree of one subtree."""
    ref = _main_window_ref(introspector)

    assert ref is not None

    introspector.object_tree(root_ref=ref, max_depth=3)

    # Original ref should still resolve
    assert registry.resolve(ref) is not None


def test_list_windows_does_not_invalidate_refs(qapp, sample_window, introspector, registry):
    """Refs stay valid after listing windows."""
    ref = _search_field_ref(introspector)

    assert ref is not None

    introspector.list_windows()

    assert registry.resolve(ref) is not None


def _left_panel(sample_window: QtWidgets.QMainWindow) -> QtWidgets.QWidget:
    """Return the left panel of the sample window."""
    from qtpy_mcp.probe._qt import QtWidgets as _QtWidgets

    QWidget = _QtWidgets.QWidget

    # Hide a panel to test skip_hidden
    return sample_window.findChild(QWidget, "LeftPanel")


def test_snapshot_skip_hidden(qapp, sample_window, introspector):
    """``skip_hidden`` leaves out a hidden panel's widgets."""
    left = _left_panel(sample_window)
    left.setVisible(False)
    qapp.processEvents()

    r_all = introspector.snapshot(skip_hidden=False)
    r_skip = introspector.snapshot(skip_hidden=True)

    # skip_hidden should produce fewer widgets
    assert r_skip["widget_count"] < r_all["widget_count"]

    # Restore
    left.setVisible(True)
    qapp.processEvents()


def _assert_right_panel_subtree(result: SnapshotReply) -> None:
    """Assert the snapshot covers only the right panel."""
    assert result["widget_count"] > 0
    # Subtree should contain RightPanel's children but not LeftPanel
    assert "SearchField" in result["tree"]
    assert "LeftPanel" not in result["tree"]


def _right_panel_ref(introspector: Introspector) -> str | None:
    """Return the ref of the right panel from a new snapshot."""
    tree = introspector.snapshot()["tree"]

    return _first_ref(tree, "RightPanel")


def test_snapshot_root_ref(qapp, sample_window, introspector, registry):
    """A snapshot from a ref covers only that subtree."""
    ref = _right_panel_ref(introspector)

    assert ref is not None

    result = introspector.snapshot(root_ref=ref, max_depth=3)
    _assert_right_panel_subtree(result)


def _toggle_button() -> QtWidgets.QPushButton:
    """Build a button labelled "Toggle"."""
    from qtpy_mcp.probe._qt import QtWidgets as _QtWidgets

    QPushButton = _QtWidgets.QPushButton

    return QPushButton("Toggle")


def test_checked_annotation(qapp, introspector):
    """A checked button is annotated in the snapshot."""
    btn = _toggle_button()
    btn.setObjectName("TestCheckedBtn")
    btn.setCheckable(True)
    btn.setChecked(True)
    btn.show()
    qapp.processEvents()

    result = introspector.snapshot()
    assert "[checked]" in result["tree"]

    btn.close()
    qapp.processEvents()


def test_active_popup_empty(qapp, sample_window, introspector):
    """With nothing open, both popup and modal are ``None``."""
    result = introspector.active_popup()
    assert result["popup"] is None
    assert result["modal"] is None


def _assert_menu_actions(actions: list[MenuEntry]) -> None:
    """Assert the four actions include Open and a separator."""
    assert len(actions) == 4
    assert actions[0]["text"] == "Open"
    assert actions[2]["separator"] is True


def _menu_actions(
    introspector: Introspector, menu: QtWidgets.QMenu, registry: RefRegistry
) -> list[MenuEntry]:
    """Register the menu and return its actions."""
    ref = registry.register(menu, prefix="w")
    result = introspector.menu_items(ref)

    return result["actions"]


def _test_menu() -> QtWidgets.QMenu:
    """Build an empty menu titled "TestMenu"."""
    from qtpy_mcp.probe._qt import QtWidgets as _QtWidgets

    QMenu = _QtWidgets.QMenu

    return QMenu("TestMenu")


def test_menu_items(qapp, sample_window, introspector, registry):
    """Menu items report their text, separators and checked state."""
    menu = _test_menu()
    menu.setObjectName("TestMenu")
    menu.addAction("Open")
    menu.addAction("Save")
    menu.addSeparator()
    action = menu.addAction("Bold")
    action.setCheckable(True)
    action.setChecked(True)

    actions = _menu_actions(introspector, menu, registry)
    _assert_menu_actions(actions)
    assert actions[3]["checked"] is True

    menu.deleteLater()
    qapp.processEvents()


def _style_sheet_property(
    introspector: Introspector, registry: RefRegistry, w: QtWidgets.QWidget
) -> object:
    """Return the reported ``styleSheet`` property of ``w``."""
    ref = registry.register(w, prefix="w")
    details = introspector.widget_details(ref)

    return details["properties"]["styleSheet"]


def _new_widget() -> QtWidgets.QWidget:
    """Build an empty widget."""
    from qtpy_mcp.probe._qt import QtWidgets as _QtWidgets

    QWidget = _QtWidgets.QWidget

    return QWidget()


def test_truncate_long_property(qapp, sample_window, introspector, registry):
    """A very long property is cut and says how much was left out."""
    w = _new_widget()
    w.setObjectName("BigStyleWidget")
    w.setStyleSheet("a" * LONG_STYLE_CHARS)
    w.show()
    qapp.processEvents()

    style = _style_sheet_property(introspector, registry, w)
    assert len(style) <= MAX_TRUNCATED_STYLE_LEN
    assert "more chars]" in style

    w.close()
    qapp.processEvents()


def _visible_window_names(introspector: Introspector) -> list[str]:
    """List windows with and without hidden ones and return the visible names."""
    r_all = introspector.list_windows(skip_hidden=False)
    r_vis = introspector.list_windows(skip_hidden=True)

    all_names = [w["objectName"] for w in r_all["windows"]]
    vis_names = [w["objectName"] for w in r_vis["windows"]]

    assert "HiddenWin" in all_names
    assert "HiddenWin" not in vis_names

    return vis_names


def _visible_and_hidden_windows() -> tuple[QtWidgets.QWidget, QtWidgets.QWidget]:
    """Build one shown and one hidden top-level window."""
    from qtpy_mcp.probe._qt import QtWidgets as _QtWidgets

    QWidget = _QtWidgets.QWidget

    w1 = QWidget()
    w1.setObjectName("VisibleWin")
    w1.show()
    w2 = QWidget()

    return w1, w2


def test_list_windows_skip_hidden(qapp, introspector):
    """``skip_hidden`` leaves hidden windows out of the list."""
    w1, w2 = _visible_and_hidden_windows()
    w2.setObjectName("HiddenWin")
    w2.show()
    w2.hide()
    qapp.processEvents()

    vis_names = _visible_window_names(introspector)
    assert "VisibleWin" in vis_names

    w1.close()
    w2.close()
    qapp.processEvents()


def test_snapshot_shows_tab_labels(qapp, sample_window, introspector):
    """Tab labels are listed with the current tab marked."""
    result = introspector.snapshot()
    tree = result["tree"]
    assert "[tabs: *Editor | Console | Help]" in tree


# --- find_widget tests ---


def test_find_widget_by_class_name(qapp, sample_window, introspector):
    """Matches by class come with usable widget refs."""
    result = introspector.find_widget(class_name="QPushButton")
    assert result["count"] > 0

    for w in result["widgets"]:
        assert w["class"] == "QPushButton"

    # Returned refs are usable
    assert all(w["ref"].startswith("w") for w in result["widgets"])


def test_find_widget_by_object_name(qapp, sample_window, introspector):
    """A widget is found by its object name."""
    result = introspector.find_widget(object_name="IncrementButton")
    assert result["count"] >= 1
    assert any(w["objectName"] == "IncrementButton" for w in result["widgets"])


def test_find_widget_by_text(qapp, sample_window, introspector):
    """A widget is found by its visible text."""
    result = introspector.find_widget(text="Count: 0")
    assert result["count"] >= 1
    assert any("Count: 0" in (w["text"] or "") for w in result["widgets"])


def test_find_widget_by_pattern(qapp, sample_window, introspector):
    # 'Increment' appears in objectName of the button
    """A widget is found by a text pattern."""
    result = introspector.find_widget(pattern="Increment")
    assert result["count"] >= 1


def test_find_widget_max_results(qapp, sample_window, introspector):
    """No more than ``max_results`` widgets are returned."""
    result = introspector.find_widget(class_name="QWidget", max_results=3)
    assert result["count"] <= 3


def test_find_widget_no_criteria_raises(qapp, sample_window, introspector):
    """A search without any criterion raises."""
    with pytest.raises(ValueError, match="At least one"):
        introspector.find_widget()


def _main_window_match(introspector: Introspector) -> re.Match[str] | None:
    """Find the main window ref in a new snapshot."""
    snap = introspector.snapshot()
    tree = snap["tree"]
    import re

    # Find root window ref — format is: - QMainWindow "MainWindow" [ref=wN] ...
    return re.search(r"- Q?MainWindow\b.*\[ref=(w\d+)\]", tree)


def test_find_widget_with_root_ref(qapp, sample_window, introspector):
    # First get a top-level ref via snapshot
    """A search can be limited to one window's subtree."""
    m = _main_window_match(introspector)
    assert m, "MainWindow not in snapshot"
    root_ref = m.group(1)

    result = introspector.find_widget(class_name="QPushButton", root_ref=root_ref)
    assert result["count"] > 0


def test_find_widget_returns_geometry(qapp, sample_window, introspector):
    """Matches report a non-empty geometry."""
    result = introspector.find_widget(object_name="IncrementButton")
    assert result["count"] >= 1
    w = result["widgets"][0]
    g = w["geometry"]
    assert g["width"] > 0 and g["height"] > 0


def _counter_label(sample_window: QtWidgets.QMainWindow) -> QtWidgets.QLabel:
    """Return the counter label of the sample window."""
    from qtpy_mcp.probe._qt import QtWidgets as _QtWidgets

    QLabel = _QtWidgets.QLabel

    return sample_window.findChild(QLabel, "CounterLabel")


def test_find_widget_refs_usable_for_interaction(qapp, sample_window, introspector, interactor):
    """A ref returned by a search can be clicked."""
    label = _counter_label(sample_window)
    assert label.text() == "Count: 0"

    result = introspector.find_widget(object_name="IncrementButton")
    assert result["count"] >= 1
    ref = result["widgets"][0]["ref"]

    interactor.click(ref)
    assert label.text() == "Count: 1"
