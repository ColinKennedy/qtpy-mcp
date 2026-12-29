"""Tests for PR5: widget-specific actions (values, containers, menus, item views, dialogs)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from qtpy_mcp.probe import Probe
from qtpy_mcp.probe._qt import QtCore, QtGui, QtWidgets, scoped
from qtpy_mcp.probe.dialogs import DialogActions
from qtpy_mcp.probe.graphics_qml import GraphicsQmlActions
from qtpy_mcp.probe.itemviews import ItemViewActions
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.widget_actions import WidgetActions
from qtpy_mcp.reply_types import (
    DialogInfo,
    ItemViewReply,
    PopupClickReply,
    PopupInfo,
    QmlItem,
    QmlItemsReply,
)

if TYPE_CHECKING:
    from PySide6.QtQuickWidgets import QQuickWidget


W = QtWidgets
Qt = scoped(QtCore.Qt)


class _HitWindow(QtWidgets.QMainWindow):
    """A main window that records which menu actions fired."""

    _hits: list[str]


def _font_families() -> list[str]:
    """The font family names, from whichever call the binding accepts.

    PySide6/PyQt6 want
    the static call (PyQt6 instantiation raises "not enough arguments"); PyQt5/PySide2 want
    an instance (their static call raises "unbound method ... needs an argument").
    """
    try:
        return list(QtGui.QFontDatabase.families())
    except TypeError:
        return list(QtGui.QFontDatabase().families())


def _build_scroll_content() -> QtWidgets.QWidget:
    """Build scroll content."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    inner = W.QWidget()
    inner_lay = W.QVBoxLayout(inner)

    for i in range(30):
        inner_lay.addWidget(W.QLabel(f"row {i}"))

    return inner


def _build_stack() -> QtWidgets.QStackedWidget:
    """A stack with pages ``pageA`` and ``pageB``."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    stack = W.QStackedWidget()

    for name in ("pageA", "pageB"):
        # NOTE: test fixture widget; a tooltip would change what the tools under test see.
        page = W.QWidget()
        page.setObjectName(name)
        stack.addWidget(page)

    return stack


def _build_scroll_area() -> QtWidgets.QScrollArea:
    """A short scroll area over the tall content."""
    scroll = W.QScrollArea()
    scroll.setFixedHeight(60)
    scroll.setWidget(_build_scroll_content())

    return scroll


def _add_sample_widgets(lay: QtWidgets.QVBoxLayout) -> None:
    """Add one named widget of each kind under test to ``lay``."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    combo = W.QComboBox()
    combo.addItems(["Red", "Green", "Blue"])
    spin = W.QSpinBox()
    spin.setRange(0, 10)
    dspin = W.QDoubleSpinBox()
    slider = W.QSlider()
    slider.setRange(0, 100)
    dial = W.QDial()
    date = W.QDateEdit()
    time = W.QTimeEdit()
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    tabs = W.QTabWidget()
    tabs.addTab(W.QLabel("a"), "First")
    tabs.addTab(W.QLabel("b"), "Second")
    stack = _build_stack()
    group = W.QGroupBox("Opts")
    group.setCheckable(True)
    scroll = _build_scroll_area()
    tip = W.QPushButton("Tip")
    tip.setToolTip("hello tip")

    for widget in (combo, spin, dspin, slider, dial, date, time, tabs, stack, group, scroll, tip):
        lay.addWidget(widget)

    for name, named in {
        "combo": combo, "spin": spin, "dspin": dspin, "slider": slider, "dial": dial,
        "date": date, "time": time, "tabs": tabs, "stack": stack, "group": group,
        "scroll": scroll, "tip": tip,
    }.items():  # fmt: skip
        named.setObjectName(name)


@pytest.fixture
def win(qapp: QtWidgets.QApplication) -> Iterator[_HitWindow]:
    """A main window with one of each widget kind under test."""
    w = _HitWindow()
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    central = W.QWidget()
    lay = W.QVBoxLayout(central)
    w.setCentralWidget(central)

    _add_sample_widgets(lay)

    # Menu bar: File > Export > PNG
    self_hits: list[str] = []
    w._hits = self_hits  # read back by the tests
    file_menu = w.menuBar().addMenu("&File")
    export = file_menu.addMenu("Export")
    png = export.addAction("PNG")
    png.triggered.connect(lambda: self_hits.append("png"))
    disabled = file_menu.addAction("Locked")
    disabled.setEnabled(False)
    w.statusBar().showMessage("Ready")

    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    tb = W.QToolButton()
    tb_menu = W.QMenu(tb)
    tb_menu.addAction("One").triggered.connect(lambda: self_hits.append("one"))
    tb.setMenu(tb_menu)
    lay.addWidget(tb)
    tb.setObjectName("toolbutton")

    w.show()
    qapp.processEvents()

    yield w
    w.close()
    qapp.processEvents()


def _ref_of(registry: RefRegistry, win: _HitWindow, name: str) -> str:
    """Register the named object and return its ref."""
    return str(registry.register(win.findChild(QtCore.QObject, name)))


@pytest.fixture
def actions(registry: RefRegistry) -> WidgetActions:
    """Widget actions over the registry."""
    return WidgetActions(registry)


# ------------------------------------------------------------------ set_value


def _expect_combo_selections(actions: WidgetActions, ref: str) -> None:
    """Expect combo selections."""
    assert "Blue" == actions.set_value(ref, "Blue")["new"]
    assert "Red" == actions.set_value(ref, 0)["new"]
    assert "Green" == actions.set_value(ref, step=1)["new"]


def test_combo_by_text_index_and_step(
    registry: RefRegistry, actions: WidgetActions, win: _HitWindow
) -> None:
    """Combo by text index and step."""
    ref = _ref_of(registry, win, "combo")
    _expect_combo_selections(actions, ref)
    assert "Green" == actions.set_value(ref, "green")["new"]

    with pytest.raises(ValueError, match="Items"):
        actions.set_value(ref, "Purple")


def test_spin_slider_dial(registry: RefRegistry, actions: WidgetActions, win: _HitWindow) -> None:
    """Spin slider dial."""
    spin = _ref_of(registry, win, "spin")
    assert 7 == actions.set_value(spin, 7)["new"]
    assert 5 == actions.set_value(spin, step=-2)["new"]
    slider = _ref_of(registry, win, "slider")
    assert 40 == actions.set_value(slider, 40)["new"]
    assert 42 == actions.set_value(slider, step=2)["new"]
    dial = _ref_of(registry, win, "dial")
    assert 3 == actions.set_value(dial, 3)["new"]
    d = _ref_of(registry, win, "dspin")
    assert 1.5 == actions.set_value(d, 1.5)["new"]


def test_date_and_time(registry: RefRegistry, actions: WidgetActions, win: _HitWindow) -> None:
    """Date and time."""
    date = _ref_of(registry, win, "date")
    actions.set_value(date, "2024-05-01")
    assert "2024-05-01" == win.findChild(W.QDateEdit, "date").date().toString("yyyy-MM-dd")
    time = _ref_of(registry, win, "time")
    actions.set_value(time, "13:45:00")
    assert "13:45:00" == win.findChild(W.QTimeEdit, "time").time().toString("HH:mm:ss")

    with pytest.raises(ValueError, match="parse"):
        actions.set_value(date, "not a date")


def test_set_value_needs_value_or_step(
    registry: RefRegistry, actions: WidgetActions, win: _HitWindow
) -> None:
    """Set value needs value or step."""
    with pytest.raises(ValueError, match="value or step"):
        actions.set_value(_ref_of(registry, win, "spin"))

    with pytest.raises(ValueError, match="does not support"):
        actions.set_value(_ref_of(registry, win, "tabs"), 1)


# ----------------------------------------------------------------- containers


def _expect_tab_selections(actions: WidgetActions, tabs: str) -> None:
    """Expect tab selections."""
    assert ["First", "Second"] == actions.container(tabs)["tabs"]
    assert 1 == actions.container(tabs, "select", "second")["current"]
    assert "First" == actions.container(tabs, "select", 0)["label"]


def test_tabs_and_stack(registry: RefRegistry, actions: WidgetActions, win: _HitWindow) -> None:
    """Tabs and stack."""
    tabs = _ref_of(registry, win, "tabs")
    _expect_tab_selections(actions, tabs)
    stack = _ref_of(registry, win, "stack")
    assert 1 == actions.container(stack, "select", "pageB")["current"]

    with pytest.raises(ValueError, match="No page"):
        actions.container(tabs, "select", "Nope")


def test_group_box_toggle_and_scroll(
    registry: RefRegistry, actions: WidgetActions, win: _HitWindow
) -> None:
    """Group box toggle and scroll."""
    group = _ref_of(registry, win, "group")
    assert actions.container(group, "toggle", checked=False)["checked"] is False
    assert actions.container(group, "toggle")["checked"] is True
    scroll = _ref_of(registry, win, "scroll")
    assert 50 == actions.container(scroll, "scroll", y=50)["y"]
    assert actions.container(scroll)["v"]["max"] > 0
    last = win.findChild(W.QScrollArea, "scroll").widget().layout().itemAt(29).widget()
    actions.container(scroll, "scroll", y=0)
    actions.container(scroll, "scroll", child_ref=registry.register(last))
    assert win.findChild(W.QScrollArea, "scroll").verticalScrollBar().value() > 50


# ---------------------------------------------------------------------- menus


def test_menu_path_triggers(actions: WidgetActions, win: _HitWindow) -> None:
    """Menu path triggers."""
    result = actions.menu_path("File > Export > PNG")
    assert ["File", "Export", "PNG"] == result["path"]
    assert ["png"] == win._hits


def test_menu_path_list_and_errors(actions: WidgetActions, win: _HitWindow) -> None:
    """Menu path list and errors."""
    listing = actions.menu_path("file", action="list")
    assert ["Export", "Locked"] == [i["text"] for i in listing["items"]]

    with pytest.raises(ValueError, match="disabled"):
        actions.menu_path("File > Locked")

    with pytest.raises(ValueError, match="Available"):
        actions.menu_path("File > Missing")


def test_tool_button_menu(registry: RefRegistry, actions: WidgetActions, win: _HitWindow) -> None:
    """Tool button menu."""
    ref = _ref_of(registry, win, "toolbutton")
    assert "One" == actions.menu_path("", ref=ref, action="list")["items"][0]["text"]
    actions.menu_path("One", ref=ref)
    assert ["one"] == win._hits


def test_status_and_tooltip(registry: RefRegistry, actions: WidgetActions, win: _HitWindow) -> None:
    """Status and tooltip."""
    assert "Ready" == actions.read_hint("status")["text"]
    tip = _ref_of(registry, win, "tip")
    assert "hello tip" == actions.read_hint("tooltip", tip)["tooltip"]
    assert "hello tip" == actions.read_hint("tooltip", tip)["text"]


# ----------------------------------------------------------------- item views


@pytest.fixture
def table(qapp: QtWidgets.QApplication) -> Iterator[QtWidgets.QTableView]:
    """A table view over a small model."""
    view = W.QTableView()
    model = QtGui.QStandardItemModel(3, 2, view)
    model.setHorizontalHeaderLabels(["Name", "Size"])

    for r, (n, s) in enumerate([("pear", "3"), ("apple", "10"), ("fig", "2")]):
        model.setItem(r, 0, QtGui.QStandardItem(n))
        model.setItem(r, 1, QtGui.QStandardItem(s))

    view.setModel(model)
    view.setSelectionBehavior(W.QAbstractItemView.SelectionBehavior.SelectRows)
    view.show()
    qapp.processEvents()

    yield view
    view.close()


@pytest.fixture
def tree(qapp: QtWidgets.QApplication) -> Iterator[QtWidgets.QTreeWidget]:
    """A tree widget with nested items."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    view = W.QTreeWidget()
    view.setHeaderLabels(["Name"])
    wells = W.QTreeWidgetItem(view, ["Wells"])
    W.QTreeWidgetItem(wells, ["SGS-1"])
    W.QTreeWidgetItem(wells, ["SGS-3"])
    W.QTreeWidgetItem(view, ["Volumes"])
    view.show()
    qapp.processEvents()

    yield view
    view.close()


@pytest.fixture
def listw(qapp: QtWidgets.QApplication) -> Iterator[QtWidgets.QListWidget]:
    """A list widget with three rows."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    view = W.QListWidget()

    for text in ("shot_010", "shot_020", "shot_030"):
        view.addItem(text)

    view.show()
    qapp.processEvents()

    yield view
    view.close()


def test_list_widget_count_and_read(registry: RefRegistry, listw: QtWidgets.QListWidget) -> None:
    """Regression: count and read work on a list model.

    QListWidget's model is a QAbstractListModel, whose columnCount() PySide6
    treats as private. count/read must not call model.columnCount() directly.
    """
    iv = ItemViewActions(registry)
    ref = registry.register(listw)
    counted = iv.item_view(action="count", ref=ref)
    assert 3 == counted["rows"]
    assert 1 == counted["columns"]
    data = iv.item_view(action="read", ref=ref)
    assert ["shot_010", "shot_020", "shot_030"] == [row["text"] for row in data["rows"]]
    found = iv.item_view(action="find", ref=ref, text="shot_020")
    assert [1] == found["matches"][0]["path"]


def _expect_table_matches(found: ItemViewReply, iv: ItemViewActions, ref: str) -> None:
    """Expect table matches."""
    assert [1] == found["matches"][0]["path"]
    assert 0 == iv.item_view(ref, "find", text="app", exact=True)["count"]
    assert 1 == iv.item_view(ref, "find", text="10", column=1)["count"]


def test_table_count_read_find(registry: RefRegistry, table: QtWidgets.QTableView) -> None:
    """Table count read find."""
    iv = ItemViewActions(registry)
    ref = registry.register(table)
    assert {"rows": 3, "total_rows": 3, "columns": 2} == iv.item_view(ref, "count")
    read = iv.item_view(ref, "read")
    assert ["Name", "Size"] == read["headers"]
    assert ["pear", "apple", "fig"] == [r["text"] for r in read["rows"]]
    found = iv.item_view(ref, "find", text="app")
    _expect_table_matches(found, iv, ref)


def _expect_selection_counts(iv: ItemViewActions, ref: str, sel: ItemViewReply) -> None:
    """Expect selection counts."""
    assert 2 == sel["count"]
    assert 3 == iv.item_view(ref, "select", row=1, mode="add")["count"]
    assert 1 == iv.item_view(ref, "select", row=1)["count"]


def test_table_select_multi_edit_sort(registry: RefRegistry, table: QtWidgets.QTableView) -> None:
    """Table select multi edit sort."""
    iv = ItemViewActions(registry)
    ref = registry.register(table)
    sel = iv.item_view(ref, "select", texts=["pear", "fig"])
    _expect_selection_counts(iv, ref, sel)
    edit = iv.item_view(ref, "edit", row=0, column=1, value="99")
    assert (edit["old"], edit["new"]) == ("3", "99")
    out = iv.item_view(ref, "sort", column=0)
    assert ["apple", "fig", "pear"] == out["first_values"]
    out = iv.item_view(ref, "sort", column=0, order="desc")
    assert "pear" == out["first_values"][0]

    with pytest.raises(ValueError, match="No row"):
        iv.item_view(ref, "select", text="kiwi")


def _expect_tree_expansion(iv: ItemViewActions, ref: str) -> None:
    """Expect tree expansion."""
    assert iv.item_view(ref, "expand", text="Wells")["rows"][0]["expanded"] is True
    assert iv.item_view(ref, "collapse", path=[0])["rows"][0]["expanded"] is False
    assert iv.item_view(ref, "expand", all=True)["all"] is True


def test_tree_expand_collapse_and_paths(registry: RefRegistry, tree: QtWidgets.QTreeWidget) -> None:
    """Tree expand collapse and paths."""
    iv = ItemViewActions(registry)
    ref = registry.register(tree)
    assert 4 == iv.item_view(ref, "count")["total_rows"]
    hit = iv.item_view(ref, "find", text="SGS-3")["matches"][0]
    assert [0, 1] == hit["path"]
    _expect_tree_expansion(iv, ref)
    sel = iv.item_view(ref, "select", path=hit["path"])
    assert "SGS-3" == sel["rows"][0]["text"]
    assert [0, 1] == sel["current"]


def test_item_view_rejects_non_views(registry: RefRegistry, win: _HitWindow) -> None:
    """Item view rejects non views."""
    iv = ItemViewActions(registry)

    with pytest.raises(ValueError, match="not an item view"):
        iv.item_view(_ref_of(registry, win, "combo"))


# -------------------------------------------------------------------- dialogs


def _expect_message_box(info: DialogInfo | PopupInfo | PopupClickReply) -> None:
    """Expect message box."""
    assert "message" == info["kind"]
    assert "Delete it?" == info["text"]
    assert {"Yes", "No"} == set(info["buttons"])


def test_message_box_detect_and_click(registry: RefRegistry, qapp: QtWidgets.QApplication) -> None:
    """Message box detect and click."""
    box = W.QMessageBox(W.QMessageBox.Icon.Question, "Sure?", "Delete it?")
    box.setStandardButtons(W.QMessageBox.StandardButton.Yes | W.QMessageBox.StandardButton.No)
    box.show()
    qapp.processEvents()
    d = DialogActions(registry)
    info = d.dialog("detect")
    _expect_message_box(info)

    with pytest.raises(ValueError, match="Buttons"):
        d.dialog("accept", button="Maybe")

    out = d.dialog("accept", button="Yes")
    assert "Yes" == out["clicked"]
    assert box.result() == int(W.QMessageBox.StandardButton.Yes)


def test_dialog_reject_and_none_open(registry: RefRegistry, qapp: QtWidgets.QApplication) -> None:
    """Dialog reject and none open."""
    d = DialogActions(registry)

    with pytest.raises(ValueError, match="No dialog"):
        d.dialog("detect")

    dlg = W.QDialog()
    dlg.show()
    qapp.processEvents()
    assert d.dialog("reject")["visible"] is False


def test_color_font_input_and_file_dialogs(
    registry: RefRegistry, qapp: QtWidgets.QApplication, tmp_path: Path
) -> None:
    """Color font input and file dialogs."""
    d = DialogActions(registry)

    color = W.QColorDialog()
    color.setOption(W.QColorDialog.ColorDialogOption.DontUseNativeDialog)
    color.show()
    qapp.processEvents()
    assert "#ff8000" == d.dialog("accept", color="#ff8000")["color"]

    font = W.QFontDialog()
    font.setOption(W.QFontDialog.FontDialogOption.DontUseNativeDialog)
    font.show()
    qapp.processEvents()
    assert "font" == d.dialog("detect")["kind"]

    if _font_families():  # offscreen on bare machines has no fonts
        d.dialog("fill", font_size=18)
        assert 18 == font.currentFont().pointSizeF()

    d.dialog("reject")

    inp = W.QInputDialog()
    inp.setLabelText("Name")
    inp.show()
    qapp.processEvents()
    assert "Zed" == d.dialog("fill", value="Zed")["value"]
    d.dialog("accept")

    target = tmp_path / "a.txt"
    target.write_text("x")
    fd = W.QFileDialog()
    fd.setOption(W.QFileDialog.Option.DontUseNativeDialog)
    fd.setDirectory(str(tmp_path))
    fd.show()
    qapp.processEvents()
    out = d.dialog("accept", path=str(target))
    assert out["selected"] == [str(target).replace("\\", "/")] or out["selected"] == [str(target)]
    inp2 = W.QInputDialog()
    inp2.show()

    with pytest.raises(ValueError, match="only applies"):
        d.dialog("fill", path="x")


# ------------------------------------------------------------ graphics / QML


def test_graphics_click_and_drag(registry: RefRegistry, qapp: QtWidgets.QApplication) -> None:
    """Graphics click and drag."""
    scene = W.QGraphicsScene(0, 0, 400, 300)
    rect = scene.addRect(0, 0, 40, 40)
    rect.setPos(50, 50)
    rect.setFlags(
        W.QGraphicsItem.GraphicsItemFlag.ItemIsMovable
        | W.QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
    )
    label = scene.addText("hello")
    label.setPos(300, 200)
    view = W.QGraphicsView(scene)
    view.resize(420, 320)
    view.show()
    qapp.processEvents()
    g = GraphicsQmlActions(registry)
    ref = registry.register(view)
    idx = scene.items().index(rect)

    assert g.graphics(ref, "click", item=idx)["selected"] is True
    out = g.graphics(ref, "drag", item=idx, to=[200, 150])
    assert out["pos"] == pytest.approx([180, 130], abs=3)
    # drag onto text item
    out = g.graphics(ref, "drag", text="hello", to=[100, 100])
    assert "QGraphicsTextItem" == out["class"]

    with pytest.raises(ValueError, match="out of range"):
        g.graphics(ref, "click", item=99)

    view.close()


def _qml_items_or_skip(g: GraphicsQmlActions) -> QmlItemsReply:
    """The QML items, skipping the test without QtQuick."""
    result = g.qml_items()

    if not result["available"]:
        assert "QtQuick" in result["reason"]
        pytest.skip("QtQuick not installed")

    return result


def test_qml_inspection_or_graceful_skip(
    registry: RefRegistry, qapp: QtWidgets.QApplication
) -> None:
    """QML inspection or graceful skip."""
    g = GraphicsQmlActions(registry)
    result = _qml_items_or_skip(g)

    assert [] == result["roots"]  # nothing open yet


def _write_qml(tmp_path: Path) -> Path:
    """Write a red rectangle with one text item to a QML file."""
    path = tmp_path / "t.qml"
    path.write_text(
        "import QtQuick\n"
        'Rectangle { width: 120; height: 80; color: "red"\n'
        '  Text { objectName: "title"; text: "Hi QML"; x: 5; y: 6 } }\n'
    )

    return path


def _quick_widget_showing(path: Path) -> QQuickWidget:
    """A ``QQuickWidget`` loading the QML file at ``path``."""
    # NOTE: Qt is optional; importing here lets this module load without a binding.
    from PySide6.QtCore import QUrl
    from PySide6.QtQuickWidgets import QQuickWidget

    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    widget = QQuickWidget()
    widget.setSource(QUrl.fromLocalFile(str(path)))

    return widget


def _first_qml_root(registry: RefRegistry, widget: QtWidgets.QWidget) -> QmlItem:
    """The first root item of the widget's QML tree."""
    g = GraphicsQmlActions(registry)
    result = g.qml_items(registry.register(widget))

    return result["roots"][0]


def _expect_rectangle_with_text(root: QmlItem) -> None:
    """Expect rectangle with text."""
    assert "QQuickRectangle" == root["class"]
    assert "Hi QML" == root["children"][0]["text"]
    assert "title" == root["children"][0]["objectName"]


def test_qml_item_tree(registry: RefRegistry, qapp: QtWidgets.QApplication, tmp_path: Path) -> None:
    """QML item tree."""
    pytest.importorskip("PySide6.QtQuickWidgets")
    widget = _quick_widget_showing(_write_qml(tmp_path))
    qapp.processEvents()

    if widget.rootObject() is None:
        pytest.skip("QML could not be loaded in this environment")

    root = _first_qml_root(registry, widget)
    _expect_rectangle_with_text(root)
    widget.close()


# ------------------------------------------------------------------ dispatch


def _expect_status_and_qml(hint_result: object, probe: Probe) -> None:
    """Expect status and qml."""
    assert isinstance(hint_result, dict)
    assert "Ready" == hint_result["text"]
    assert probe._dispatch("qml_items", {}) is not None


def test_probe_dispatch_routes_new_methods(qapp: QtWidgets.QApplication, win: _HitWindow) -> None:
    """Probe dispatch routes new methods."""
    probe = Probe(qapp)

    try:
        ref = probe._registry.register(win.findChild(W.QComboBox, "combo"))
        set_result = probe._dispatch("set_value", {"ref": ref, "value": "Green"})
        assert isinstance(set_result, dict)
        assert "Green" == set_result["new"]
        hint_result = probe._dispatch("read_hint", {"kind": "status"})
        _expect_status_and_qml(hint_result, probe)
    finally:
        probe.setParent(None)
