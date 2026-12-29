"""Tests for the PR2 input tools: mouse, scroll, drag and drop, keyboard, focus, OS mode."""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING, TypeVar

import pytest

from qtpy_mcp.probe import os_input
from qtpy_mcp.probe._qt import QT_BINDING, QtCore, QtGui, QtWidgets, scoped
from qtpy_mcp.probe.inputs import InputController
from qtpy_mcp.probe.ref_registry import RefRegistry

if TYPE_CHECKING:
    from collections.abc import Callable

    from qtpy_mcp.json_types import JsonObject


Qt = scoped(QtCore.Qt)
QApplication = QtWidgets.QApplication
QLineEdit = QtWidgets.QLineEdit
QListWidget = QtWidgets.QListWidget
QMenu = QtWidgets.QMenu
QPlainTextEdit = QtWidgets.QPlainTextEdit
QPushButton = QtWidgets.QPushButton
QSplitter = QtWidgets.QSplitter
QTabBar = QtWidgets.QTabBar
QVBoxLayout = QtWidgets.QVBoxLayout
QWidget = QtWidgets.QWidget


@pytest.fixture
def inputs(registry: RefRegistry) -> InputController:
    """Provide an input controller over the registry."""
    return InputController(registry)


_WidgetT = TypeVar("_WidgetT", bound=QtWidgets.QWidget)


def _ref(registry: RefRegistry, widget: QtCore.QObject) -> str:
    return str(registry.register(widget))


def _show(qapp: QtWidgets.QApplication, widget: _WidgetT) -> _WidgetT:
    widget.show()
    qapp.processEvents()

    return widget


@pytest.fixture
def host(qapp: QtWidgets.QApplication) -> Iterator[QWidget]:
    """A plain top-level window for building ad-hoc widgets."""
    win = QWidget()
    win.resize(400, 400)
    QVBoxLayout(win)

    yield win
    win.close()
    qapp.processEvents()


class Recorder(QWidget):
    """Records every mouse and wheel event it receives."""

    def __init__(self) -> None:
        """Set up the object."""
        super().__init__()
        self.events: list[tuple[str, object]] = []
        self.setMouseTracking(True)
        self.resize(100, 100)

    def mousePressEvent(self, e: QtGui.QMouseEvent) -> None:
        """Record the press."""
        self.events.append(("press", e.button()))

    def mouseReleaseEvent(self, e: QtGui.QMouseEvent) -> None:
        """Record the release."""
        self.events.append(("release", e.button()))

    def mouseDoubleClickEvent(self, e: QtGui.QMouseEvent) -> None:
        """Record the double click."""
        self.events.append(("double", e.button()))

    def mouseMoveEvent(self, e: QtGui.QMouseEvent) -> None:
        """Record the move."""
        self.events.append(("move", e.buttons()))

    def wheelEvent(self, e: QtGui.QWheelEvent) -> None:
        """Record the wheel delta."""
        self.events.append(("wheel", (e.angleDelta().x(), e.angleDelta().y())))

    def enterEvent(self, e: QtCore.QEvent) -> None:
        """Record the pointer entering."""
        self.events.append(("enter", None))

    def leaveEvent(self, e: QtCore.QEvent) -> None:
        """Record the pointer leaving."""
        self.events.append(("leave", None))

    def kinds(self) -> list[str]:
        """Return the recorded kinds, without enter and leave."""
        return [k for k, _ in self.events if k not in ("enter", "leave")]


# ------------------------------------------------------------------------------- mouse
def test_double_click_event_sequence(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """A double click delivers press, release, double click, release."""
    rec = _show(qapp, Recorder())
    inputs.mouse.mouse(_ref(registry, rec), action="double_click")
    assert rec.kinds() == ["press", "release", "double", "release"]
    rec.close()


def test_triple_click_selects_line(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """A triple click selects the whole line."""
    edit = _show(qapp, QLineEdit("one two three"))
    inputs.mouse.mouse(_ref(registry, edit), action="triple_click", position=[10, 5])
    assert edit.selectedText() == "one two three"
    edit.close()


def test_double_click_selects_word(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """A double click selects only the word under the pointer."""
    edit = _show(qapp, QLineEdit("alpha beta"))
    inputs.mouse.mouse(_ref(registry, edit), action="double_click", position=[8, 8])
    assert edit.selectedText().strip() == "alpha"
    edit.close()


def test_press_then_release_separately(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """Separate press and release actions keep the right button held during a move."""
    rec = _show(qapp, Recorder())
    ref = _ref(registry, rec)
    inputs.mouse.mouse(ref, action="press", button="right")
    inputs.mouse.mouse(ref, action="move", position=[20, 20])
    inputs.mouse.mouse(ref, action="release", button="right")
    assert rec.kinds() == ["press", "move", "release"]
    assert [v for k, v in rec.events if k == "press"] == [Qt.MouseButton.RightButton]
    assert next(v for k, v in rec.events if k == "move") == Qt.MouseButton.RightButton
    rec.close()


def test_hover_sends_enter_and_move(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """Hovering delivers a move event to the widget."""
    rec = _show(qapp, Recorder())
    inputs.mouse.mouse(_ref(registry, rec), action="hover", position=[30, 30])
    assert "move" in rec.kinds()
    rec.close()


def test_move_reports_target_and_point(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """The reply names the target point and says Qt input was used."""
    rec = _show(qapp, Recorder())
    result = inputs.mouse.mouse(_ref(registry, rec), action="move", position=[12, 34])
    assert result["target"]["point"] == [12, 34]
    assert result["input_mode"] == "qt"
    rec.close()


def test_bad_action_and_button_rejected(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """Unknown action, button and input mode each raise ``ValueError``."""
    rec = _show(qapp, Recorder())
    ref = _ref(registry, rec)

    with pytest.raises(ValueError, match="action"):
        inputs.mouse.mouse(ref, action="wiggle")

    with pytest.raises(ValueError, match="button"):
        inputs.mouse.mouse(ref, button="side")

    with pytest.raises(ValueError, match="input_mode"):
        inputs.mouse.mouse(ref, input_mode="telepathy")

    rec.close()


def test_click_row_and_tab_targets(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """A click can name a list item by text or row, or a tab by index."""
    lw = QListWidget()
    lw.addItems(["a", "b", "c"])
    _show(qapp, lw)
    inputs.mouse.mouse(_ref(registry, lw), action="click", text="b")
    assert lw.currentItem().text() == "b"
    inputs.mouse.mouse(_ref(registry, lw), action="click", row=2)
    assert lw.currentRow() == 2

    bar = QTabBar()

    for name in ("one", "two", "three"):
        bar.addTab(name)

    _show(qapp, bar)
    inputs.mouse.mouse(_ref(registry, bar), action="click", tab="three")
    assert bar.currentIndex() == 2
    lw.close()
    bar.close()


def test_context_menu_choose_nested_entry(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """``choose`` follows a submenu path in a context menu."""
    widget = _show(qapp, QWidget())
    widget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
    chosen: list[str] = []

    def show(_pos: QtCore.QPoint) -> None:
        menu = QMenu(widget)
        menu.addAction("Open").triggered.connect(lambda: chosen.append("Open"))
        sub = menu.addMenu("Export")
        sub.addAction("PNG...").triggered.connect(lambda: chosen.append("PNG"))
        pos = QtGui.QCursor.pos()
        menu.exec(pos) if hasattr(menu, "exec") else menu.exec_(pos)

    widget.customContextMenuRequested.connect(show)
    result = inputs.mouse.mouse(
        _ref(registry, widget), action="context_menu", choose="Export > PNG"
    )
    assert chosen == ["PNG"]
    assert result["chose"] == ["Export", "PNG..."]
    widget.close()


def test_context_menu_unknown_entry_errors_and_closes(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """A missing menu entry raises and leaves no popup open."""
    widget = _show(qapp, QWidget())
    widget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

    def show(_pos: QtCore.QPoint) -> None:
        menu = QMenu(widget)
        menu.addAction("Open")
        pos = QtGui.QCursor.pos()
        menu.exec(pos) if hasattr(menu, "exec") else menu.exec_(pos)

    widget.customContextMenuRequested.connect(show)

    with pytest.raises(ValueError, match="No menu entry"):
        inputs.mouse.mouse(
            _ref(registry, widget), action="context_menu", choose="Nope", timeout_ms=1500
        )

    assert QApplication.activePopupWidget() is None
    widget.close()


# ------------------------------------------------------------------------------ scroll
def _tall_list(qapp: QtWidgets.QApplication) -> QtWidgets.QListWidget:
    lw = QListWidget()
    lw.addItems([f"item {i}" for i in range(100)])
    lw.resize(200, 150)

    return _show(qapp, lw)


def test_scroll_wheel_down_and_up(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """Positive ``dy`` scrolls down and negative ``dy`` scrolls back."""
    lw = _tall_list(qapp)
    ref = _ref(registry, lw)
    result = inputs.mouse.scroll(ref, dy=3)
    assert result["scrolled"]
    assert result["after"]["y"] > result["before"]["y"]
    back = inputs.mouse.scroll(ref, dy=-3)
    assert back["after"]["y"] < result["after"]["y"]
    lw.close()


def test_scroll_to_end_and_top(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """``to`` jumps to the maximum and back to zero."""
    lw = _tall_list(qapp)
    ref = _ref(registry, lw)
    end = inputs.mouse.scroll(ref, to="bottom")
    assert end["after"]["y"] == end["after"]["max_y"]
    top = inputs.mouse.scroll(ref, to="top")
    assert top["after"]["y"] == 0
    lw.close()


def test_scroll_into_view_row(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """``into_view`` with a row brings that list row into the viewport."""
    lw = _tall_list(qapp)
    inputs.mouse.scroll(_ref(registry, lw), into_view=True, row=80)
    rect = lw.visualItemRect(lw.item(80))
    assert lw.viewport().rect().intersects(rect)
    lw.close()


def test_scroll_into_view_child_of_scroll_area(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """Scrolling a child into view moves its enclosing scroll area."""
    area = QtWidgets.QScrollArea()
    inner = QWidget()
    layout = QVBoxLayout(inner)
    buttons = [QPushButton(f"b{i}") for i in range(60)]

    for b in buttons:
        layout.addWidget(b)

    area.setWidget(inner)
    area.resize(200, 150)
    _show(qapp, area)
    inputs.mouse.scroll(_ref(registry, buttons[55]), into_view=True)
    assert area.verticalScrollBar().value() > 0
    area.close()


def test_scroll_requires_something_to_do(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """A scroll with no delta, target or ``into_view`` raises."""
    lw = _tall_list(qapp)

    with pytest.raises(ValueError, match="dx/dy"):
        inputs.mouse.scroll(_ref(registry, lw))

    lw.close()


def test_horizontal_wheel_reaches_widget(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """Positive ``dx`` arrives as negative horizontal wheel deltas."""
    rec = _show(qapp, Recorder())
    inputs.mouse.scroll(_ref(registry, rec), dx=2)
    wheels = [v for k, v in rec.events if k == "wheel"]
    assert wheels == [(-120, 0), (-120, 0)]
    rec.close()


# ---------------------------------------------------------------------------- drag/drop
def _numbered_list(
    qapp: QtWidgets.QApplication, mode: QtWidgets.QAbstractItemView.DragDropMode | None = None
) -> QtWidgets.QListWidget:
    lw = QListWidget()
    lw.addItems(["a", "b", "c", "d"])
    lw.setDragDropMode(mode or QtWidgets.QAbstractItemView.DragDropMode.InternalMove)
    lw.resize(200, 200)

    return _show(qapp, lw)


def _texts(lw: QtWidgets.QListWidget) -> list[str]:
    return [lw.item(i).text() for i in range(lw.count())]


def test_drag_default_mode_never_runs_the_real_gesture(
    qapp: QtWidgets.QApplication,
    registry: RefRegistry,
    inputs: InputController,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A qt-mode drag uses a synthetic drop and never starts a real drag."""
    from qtpy_mcp.probe.dragdrop import DragDrop

    called: list[bool] = []
    monkeypatch.setattr(DragDrop, "_gesture", lambda self, *a, **k: called.append(True))

    lw = _numbered_list(qapp)
    ref = _ref(registry, lw)
    result = inputs.drag.drag(
        {"ref": ref, "text": "a"}, {"ref": ref, "text": "c"}, drop_position="after"
    )
    assert called == [], "the real gesture must not run for mode='auto', input_mode='qt'"
    assert result["method"] == "synthetic-drop"
    assert _texts(lw) == ["b", "c", "a", "d"]
    lw.close()


def test_drag_mouse_mode_opts_into_the_real_gesture(
    qapp: QtWidgets.QApplication,
    registry: RefRegistry,
    inputs: InputController,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """mode="mouse" is an explicit opt-in to the real gesture (and its risk)."""
    from qtpy_mcp.probe.dragdrop import DragDrop

    called: list[bool] = []
    monkeypatch.setattr(DragDrop, "_gesture", lambda self, *a, **k: called.append(True))

    lw = _numbered_list(qapp)
    ref = _ref(registry, lw)
    inputs.drag.drag(
        {"ref": ref, "text": "a"}, {"ref": ref, "text": "c"}, drop_position="after", mode="mouse"
    )
    assert called == [True]
    lw.close()


def test_reorder_list_items(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """Dragging one item after another reorders the list."""
    lw = _numbered_list(qapp)
    ref = _ref(registry, lw)
    result = inputs.drag.drag(
        {"ref": ref, "text": "a"}, {"ref": ref, "text": "c"}, drop_position="after"
    )
    assert _texts(lw) == ["b", "c", "a", "d"]
    assert result["method"] == "synthetic-drop"
    lw.close()


def test_reorder_to_front(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """Dropping before the first item moves a row to the front."""
    lw = _numbered_list(qapp)
    ref = _ref(registry, lw)
    inputs.drag.drag({"ref": ref, "row": 3}, {"ref": ref, "row": 0}, drop_position="before")
    assert _texts(lw) == ["d", "a", "b", "c"]
    lw.close()


def test_drag_between_lists_copies_by_default(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """A drag between lists copies unless the source defaults to moving."""
    left = _numbered_list(qapp, QtWidgets.QAbstractItemView.DragDropMode.DragDrop)
    right = QListWidget()
    right.setDragDropMode(QtWidgets.QAbstractItemView.DragDropMode.DragDrop)
    right.resize(200, 200)
    right.move(300, 0)
    _show(qapp, right)
    inputs.drag.drag(
        {"ref": _ref(registry, left), "text": "b"},
        {"ref": _ref(registry, right), "position": [50, 50]},
    )
    assert _texts(left) == ["a", "b", "c", "d"]
    assert _texts(right) == ["b"]
    left.close()
    right.close()


def test_drag_between_lists_moves_item(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """A move drop action removes the item from the source list."""
    left = _numbered_list(qapp, QtWidgets.QAbstractItemView.DragDropMode.DragDrop)
    left.setDefaultDropAction(Qt.DropAction.MoveAction)
    right = QListWidget()
    right.setDragDropMode(QtWidgets.QAbstractItemView.DragDropMode.DragDrop)
    right.addItem("x")
    right.resize(200, 200)
    right.move(300, 0)
    _show(qapp, right)
    inputs.drag.drag(
        {"ref": _ref(registry, left), "text": "b"},
        {"ref": _ref(registry, right), "text": "x"},
        drop_position="after",
    )
    assert _texts(left) == ["a", "c", "d"]
    assert sorted(_texts(right)) == ["b", "x"]
    left.close()
    right.close()


QLabelBase = QtWidgets.QLabel


def test_mime_mode_with_custom_payload_onto_widget(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """A custom MIME payload reaches a widget's own drop handler."""
    received: list[str] = []

    class Sink(QLabelBase):
        def dragEnterEvent(self, e: QtGui.QDragEnterEvent) -> None:
            e.acceptProposedAction()

        def dragMoveEvent(self, e: QtGui.QDragMoveEvent) -> None:
            e.acceptProposedAction()

        def dropEvent(self, e: QtGui.QDropEvent) -> None:
            received.append(e.mimeData().text())
            e.acceptProposedAction()

    src = _show(qapp, QPushButton("src"))
    sink = Sink("drop here")
    sink.setAcceptDrops(True)
    _show(qapp, sink)
    result = inputs.drag.drag(
        _ref(registry, src), _ref(registry, sink), mode="mime", mime={"text/plain": "payload"}
    )
    assert received == ["payload"]
    assert result["accepted"]
    src.close()
    sink.close()


def _assert_stepped_drag(kinds: list[str]) -> None:
    """Assert a press, several moves and a release."""
    assert kinds[0] == "press"
    assert kinds[-1] == "release"
    assert kinds.count("move") >= 8


def test_drag_mouse_mode_sends_intermediate_moves(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """Mouse mode presses, moves several times and releases."""
    rec = _show(qapp, Recorder())
    rec.resize(200, 200)
    qapp.processEvents()
    inputs.drag.drag(
        {"ref": _ref(registry, rec), "position": [10, 10]},
        delta=[100, 0],
        steps=8,
        mode="mouse",
    )
    kinds = rec.kinds()
    _assert_stepped_drag(kinds)
    rec.close()


def test_rubber_band_selects_items(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """A delta drag over a list selects several items."""
    lw = QListWidget()
    lw.addItems([f"i{i}" for i in range(6)])
    lw.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
    lw.resize(200, 300)
    _show(qapp, lw)
    viewport = lw.viewport()
    bottom = lw.visualItemRect(lw.item(2)).bottom()
    inputs.drag.drag(
        {"ref": _ref(registry, viewport), "position": [150, 2]},
        {"ref": _ref(registry, viewport), "position": [150, bottom - 2]},
        kind="rubber_band",
    )
    assert len(lw.selectedItems()) >= 2
    lw.close()


def test_delta_drag_resolves_inside_the_source_window_not_the_one_on_top(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """A delta drag stays in the source's window even when another covers it."""
    lw = QListWidget()
    lw.addItems([f"row {i}" for i in range(30)])
    lw.setGeometry(100, 100, 300, 300)
    _show(qapp, lw)
    cover = QPushButton("cover")
    cover.setGeometry(50, 50, 500, 500)
    _show(qapp, cover)
    cover.raise_()
    qapp.processEvents()

    result = inputs.drag.drag(_ref(registry, lw), delta=[0, 20])

    assert result["target"]["object_name"] == "qt_scrollarea_viewport"
    cover.close()
    lw.close()


def test_splitter_handle_drag(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """Dragging a splitter handle changes the sizes and reports them."""
    splitter = QSplitter(Qt.Orientation.Horizontal)
    splitter.addWidget(QPushButton("l"))
    splitter.addWidget(QPushButton("r"))
    splitter.resize(400, 100)
    _show(qapp, splitter)
    before = splitter.sizes()
    result = inputs.drag.drag(_ref(registry, splitter), kind="splitter", handle=1, delta=[60, 0])
    assert splitter.sizes()[0] > before[0]
    assert result["sizes"] == splitter.sizes()
    splitter.close()


def test_splitter_bad_handle(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """A handle index the splitter lacks raises."""
    splitter = QSplitter()
    splitter.addWidget(QPushButton("l"))
    splitter.addWidget(QPushButton("r"))
    _show(qapp, splitter)

    with pytest.raises(ValueError, match="handle"):
        inputs.drag.drag(_ref(registry, splitter), kind="splitter", handle=5, delta=[5, 0])

    splitter.close()


def _three_tab_bar() -> QTabBar:
    """Build a movable tab bar with three tabs."""
    bar = QTabBar()
    bar.setMovable(True)

    for name in ("one", "two", "three"):
        bar.addTab(name)

    return bar


def test_drag_tab_to_reorder(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """Dragging a movable tab changes the tab order."""
    bar = _three_tab_bar()

    _show(qapp, bar)
    ref = _ref(registry, bar)
    inputs.drag.drag({"ref": ref, "tab": 0}, {"ref": ref, "tab": 2}, mode="mouse")
    assert bar.tabText(2) == "one"
    bar.close()


def test_drag_dock_separator(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """Dragging a dock's separator widens the dock."""
    win = QtWidgets.QMainWindow()
    win.setCentralWidget(QPushButton("center"))
    dock = QtWidgets.QDockWidget("dock", win)
    dock.setWidget(QPushButton("inside"))
    win.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, dock)
    win.resize(600, 300)
    _show(qapp, win)
    before = dock.width()
    edge = dock.geometry().right() + 2
    inputs.drag.drag(
        {"ref": _ref(registry, win), "position": [edge, 150]}, delta=[80, 0], mode="mouse"
    )
    assert dock.width() > before
    win.close()


def test_drag_validation(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """A drag without a destination, or with a bad kind or mode, raises."""
    rec = _show(qapp, Recorder())
    ref = _ref(registry, rec)

    with pytest.raises(ValueError, match="target"):
        inputs.drag.drag(ref)

    with pytest.raises(ValueError, match="kind"):
        inputs.drag.drag(ref, delta=[1, 1], kind="yank")

    with pytest.raises(ValueError, match="mode"):
        inputs.drag.drag(ref, delta=[1, 1], mode="telekinesis")

    rec.close()


# --------------------------------------------------------------------------- keyboard
def test_chord_triggers_window_shortcut(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """A key chord fires the window's shortcut action."""
    win = QWidget()
    edit = QLineEdit(win)
    fired: list[int] = []
    # Qt5 bindings keep QAction in QtWidgets (the stubs only know the Qt6 location).
    action = (
        QtGui.QAction("go", win) if hasattr(QtGui, "QAction") else QtWidgets.QAction("go", win)  # type: ignore[attr-defined]
    )
    action.setShortcut(QtGui.QKeySequence("Ctrl+Shift+P"))
    action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
    action.triggered.connect(lambda: fired.append(1))
    win.addAction(action)
    _show(qapp, win)
    win.activateWindow()
    qapp.processEvents()
    inputs.keyboard.keys("Ctrl+Shift+P", ref=_ref(registry, edit))
    assert fired == [1]
    win.close()


def test_key_down_up_and_modifier_state(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """``down`` and ``up`` send separate events with the modifier state applied."""
    seen: list[tuple[str, int, bool]] = []

    def _shift(e: QtGui.QKeyEvent) -> bool:
        return bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)

    class Keys(QLineEdit):
        def keyPressEvent(self, e: QtGui.QKeyEvent) -> None:
            seen.append(("down", int(e.key()), _shift(e)))

        def keyReleaseEvent(self, e: QtGui.QKeyEvent) -> None:
            seen.append(("up", int(e.key()), _shift(e)))

    edit = _show(qapp, Keys())
    ref = _ref(registry, edit)
    inputs.keyboard.keys("Shift+A", ref=ref, action="down")
    assert [s[0] for s in seen] == ["down", "down"]
    assert seen[0][1] == int(Qt.Key.Key_Shift)
    assert seen[1][1] == ord("A")
    assert seen[1][2]
    inputs.keyboard.keys("Shift+A", ref=ref, action="up")
    assert [s[0] for s in seen] == ["down", "down", "up", "up"]
    assert seen[-1][1] == int(Qt.Key.Key_Shift)
    edit.close()


def test_key_sequence_in_order(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """A list of keys is sent in order, including cursor movement."""
    edit = _show(qapp, QLineEdit())
    inputs.keyboard.keys(["h", "i", "Left", "x"], ref=_ref(registry, edit))
    assert edit.text() == "hxi"
    edit.close()


def test_non_ascii_text_all_methods(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """Every text method delivers non-ASCII text, including an emoji where supported."""
    text = "héllo 日本語 \U0001f642"

    for method in ("keys", "ime", "paste"):
        if method == "keys" and QT_BINDING == "PySide2":
            # PySide2/Qt5: a raw QKeyEvent carrying a character outside the BMP (the emoji)
            # is silently dropped by QLineEdit's default key handling; confirmed on CI and
            # reproduced directly against qtpy_mcp.probe.keyboard, independent of this test.
            # ime and paste do not go through that code path and are unaffected.
            continue

        edit = _show(qapp, QLineEdit())
        inputs.keyboard.keys(ref=_ref(registry, edit), text=text, method=method)
        assert edit.text() == text, method
        edit.close()


def test_paste_restores_clipboard(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """Pasting puts the previous clipboard text back."""
    QApplication.clipboard().setText("keep me")
    edit = _show(qapp, QLineEdit())
    inputs.keyboard.keys(ref=_ref(registry, edit), text="pasted", method="paste")
    assert edit.text() == "pasted"
    assert QApplication.clipboard().text() == "keep me"
    edit.close()


def test_multiline_paste_into_text_edit(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """Pasted newlines stay as separate lines."""
    edit = _show(qapp, QPlainTextEdit())
    inputs.keyboard.keys(ref=_ref(registry, edit), text="a\nb\nc", method="paste")
    assert edit.toPlainText() == "a\nb\nc"
    edit.close()


def test_clear_first_then_type(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """``clear_first`` replaces the old text."""
    edit = _show(qapp, QLineEdit("old text"))
    inputs.keyboard.keys(ref=_ref(registry, edit), text="new", clear_first=True)
    assert edit.text() == "new"
    edit.close()


def test_keys_validation(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """Missing keys, bad modifiers and bad actions raise ``ValueError``."""
    edit = _show(qapp, QLineEdit())
    ref = _ref(registry, edit)

    with pytest.raises(ValueError, match="keys"):
        inputs.keyboard.keys(ref=ref)

    with pytest.raises(ValueError, match="modifier"):
        inputs.keyboard.keys("Hyper+A", ref=ref)

    with pytest.raises(ValueError, match="action"):
        inputs.keyboard.keys("a", ref=ref, action="hold")

    edit.close()


def test_focus_get_set_and_walk(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController, host: QWidget
) -> None:
    """Focus can be read, set and walked forwards and backwards."""
    first, second, third = QLineEdit(), QLineEdit(), QLineEdit()

    for i, w in enumerate((first, second, third)):
        w.setObjectName(f"field{i}")
        host.layout().addWidget(w)

    _show(qapp, host)
    host.activateWindow()
    qapp.processEvents()

    set_result = inputs.keyboard.focus("set", ref=_ref(registry, first))
    assert set_result["focus"]["object_name"] == "field0"
    walked = inputs.keyboard.focus("next", steps=2)
    assert [p["object_name"] for p in walked["path"]] == ["field1", "field2"]
    back = inputs.keyboard.focus("prev")
    assert back["focus"]["object_name"] == "field1"
    assert inputs.keyboard.focus("get")["focus"]["object_name"] == "field1"


def test_focus_set_requires_ref(qapp: QtWidgets.QApplication, inputs: InputController) -> None:
    """``focus("set")`` without a ref raises."""
    with pytest.raises(ValueError, match="ref"):
        inputs.keyboard.focus("set")


# ------------------------------------------------------------------------------ os mode
class FakeBackend(os_input.OsBackend):
    """OS input backend that records calls instead of injecting them."""

    name = "fake"

    def __init__(self) -> None:
        """Set up the object."""
        self.calls: list[tuple[object, ...]] = []

    def move(self, x: int, y: int) -> None:
        """Record a pointer move."""
        self.calls.append(("move", x, y))

    def button(self, button: str, down: bool) -> None:
        """Record a button press or release."""
        self.calls.append(("button", button, down))

    def wheel(self, dx: int, dy: int) -> None:
        """Record a wheel turn."""
        self.calls.append(("wheel", dx, dy))

    def key(self, key: str, down: bool) -> None:
        """Record a key press or release."""
        self.calls.append(("key", key, down))

    def text(self, text: str) -> None:
        """Record typed text."""
        self.calls.append(("text", text))


@pytest.fixture
def fake_os() -> Iterator[FakeBackend]:
    """Install a recording OS input backend."""
    backend = FakeBackend()
    os_input._set_backend(backend)

    yield backend
    os_input._set_backend(None)


def _assert_os_click(fake_os: FakeBackend, gx: int, gy: int) -> None:
    """Assert the backend moved to the point, then pressed and released."""
    assert fake_os.calls[0] == ("move", gx, gy)
    assert ("button", "left", True) in fake_os.calls
    assert fake_os.calls[-1] == ("button", "left", False)


def test_os_click_moves_cursor_and_presses(
    qapp: QtWidgets.QApplication,
    registry: RefRegistry,
    inputs: InputController,
    fake_os: FakeBackend,
) -> None:
    """An OS click goes to the backend and synthesizes nothing in Qt."""
    rec = _show(qapp, Recorder())
    result = inputs.mouse.mouse(_ref(registry, rec), input_mode="os", position=[5, 6])
    gx, gy = result["target"]["global"]
    _assert_os_click(fake_os, gx, gy)
    assert rec.kinds() == []  # nothing was synthesized in Qt
    rec.close()


def test_os_modifiers_wrap_click(
    qapp: QtWidgets.QApplication,
    registry: RefRegistry,
    inputs: InputController,
    fake_os: FakeBackend,
) -> None:
    """Modifiers are held down around an OS click."""
    rec = _show(qapp, Recorder())
    inputs.mouse.mouse(_ref(registry, rec), input_mode="os", modifiers=["ctrl"])
    assert fake_os.calls[0] == ("key", "ctrl", True)
    assert fake_os.calls[-1] == ("key", "ctrl", False)
    rec.close()


def test_os_drag_is_a_real_gesture(
    qapp: QtWidgets.QApplication,
    registry: RefRegistry,
    inputs: InputController,
    fake_os: FakeBackend,
) -> None:
    """An OS drag presses once, moves several times and releases once."""
    rec = _show(qapp, Recorder())
    inputs.drag.drag(_ref(registry, rec), delta=[50, 0], steps=4, input_mode="os")
    names = [c[0] for c in fake_os.calls]
    assert names.count("move") >= 5
    downs = [c for c in fake_os.calls if c[0] == "button"]
    assert downs == [("button", "left", True), ("button", "left", False)]
    rec.close()


def test_os_scroll_keys_and_text(
    qapp: QtWidgets.QApplication,
    registry: RefRegistry,
    inputs: InputController,
    fake_os: FakeBackend,
) -> None:
    """OS scroll, key chords and text reach the backend."""
    lw = _tall_list(qapp)
    inputs.mouse.scroll(_ref(registry, lw), dy=2, input_mode="os")
    assert ("wheel", 0, 2) in fake_os.calls
    inputs.keyboard.keys("Ctrl+S", ref=_ref(registry, lw), input_mode="os")
    assert [c for c in fake_os.calls if c[0] == "key"] == [
        ("key", "ctrl", True),
        ("key", "S", True),
        ("key", "S", False),
        ("key", "ctrl", False),
    ]
    inputs.keyboard.keys(ref=_ref(registry, lw), text="héllo", input_mode="os")
    assert ("text", "héllo") in fake_os.calls
    lw.close()


def _two_windows(
    qapp: QtWidgets.QApplication, target: QWidget
) -> tuple[QtWidgets.QLineEdit, QWidget]:
    """Show ``target`` (with a line edit) and a separate sink window that holds the foreground."""
    edit = QLineEdit(target)
    _show(qapp, target)
    sink = QWidget()
    _show(qapp, sink)
    sink.activateWindow()

    for _ in range(10):
        qapp.processEvents()

    assert sink.isActiveWindow()
    assert not target.isActiveWindow()

    return edit, sink


def _assert_typed_into_target(fake_os: FakeBackend, result: JsonObject, target: QWidget) -> None:
    """Assert the target was activated and the text was injected."""
    assert result["ok"] is True
    assert target.isActiveWindow()
    assert fake_os.calls == [("text", "abc")]


def test_os_keys_activate_target_window_before_injecting(
    qapp: QtWidgets.QApplication,
    registry: RefRegistry,
    inputs: InputController,
    fake_os: FakeBackend,
) -> None:
    """OS keys first bring the target window to the foreground."""
    target = QWidget()
    edit, sink = _two_windows(qapp, target)
    result = inputs.keyboard.keys(ref=_ref(registry, edit), text="abc", input_mode="os")
    _assert_typed_into_target(fake_os, result, target)
    target.close()
    sink.close()


def test_os_keys_refuse_when_target_cannot_become_foreground(
    qapp: QtWidgets.QApplication,
    registry: RefRegistry,
    inputs: InputController,
    fake_os: FakeBackend,
) -> None:
    """If activation is denied, no OS input is sent."""

    class Stubborn(QWidget):
        def activateWindow(self) -> None:  # the OS denied the focus change
            return

    target = Stubborn()
    edit, sink = _two_windows(qapp, target)

    with pytest.raises(ValueError, match="not the OS foreground"):
        inputs.keyboard.keys(ref=_ref(registry, edit), text="abc", input_mode="os")

    assert fake_os.calls == []  # nothing leaked into the window that does hold the foreground
    target.close()
    sink.close()


def test_os_mode_unavailable_offscreen(
    qapp: QtWidgets.QApplication, registry: RefRegistry, inputs: InputController
) -> None:
    """Without a real desktop, OS input raises a clear error."""
    os_input._set_backend(None)
    rec = _show(qapp, Recorder())

    with pytest.raises(os_input._OsInputError, match="real desktop"):
        inputs.mouse.mouse(_ref(registry, rec), input_mode="os")

    rec.close()


def test_os_backend_import_is_safe() -> None:
    # Importing and constructing nothing must never touch platform libraries.
    """The OS input module loads and its error type is a ``RuntimeError``."""
    assert os_input.get_backend is not None
    assert issubclass(os_input._OsInputError, RuntimeError)


def _assert_chords(parse_chord: Callable[[str], tuple[list[str], str]]) -> None:
    """Assert the modifier and key split of several chords."""
    assert parse_chord("Ctrl+Shift+P") == (["ctrl", "shift"], "P")
    assert parse_chord("Ctrl++") == (["ctrl"], "+")
    assert parse_chord("+") == ([], "+")


# --------------------------------------------------------------------------- dispatch
def test_chord_parsing() -> None:
    """Chord strings split into modifiers and key, including a literal plus."""
    from qtpy_mcp.probe.keyboard import parse_chord

    _assert_chords(parse_chord)
    assert parse_chord("Return") == ([], "Return")
    assert parse_chord("Cmd+K") == (["meta"], "K")
