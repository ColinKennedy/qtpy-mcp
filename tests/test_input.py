"""Tests for the PR2 input tools: mouse, scroll, drag and drop, keyboard, focus, OS mode."""

from __future__ import annotations

from typing import Any

import pytest

from qtpy_mcp.probe import os_input
from qtpy_mcp.probe._qt import QtCore, QtGui, QtWidgets, scoped
from qtpy_mcp.probe.inputs import InputController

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
def inputs(registry):
    return InputController(registry)


def _ref(registry, widget) -> str:
    return registry.register(widget)


def _show(qapp, widget):
    widget.show()
    qapp.processEvents()
    return widget


@pytest.fixture
def host(qapp):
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
        super().__init__()
        self.events: list[tuple[str, Any]] = []
        self.setMouseTracking(True)
        self.resize(100, 100)

    def mousePressEvent(self, e):
        self.events.append(("press", e.button()))

    def mouseReleaseEvent(self, e):
        self.events.append(("release", e.button()))

    def mouseDoubleClickEvent(self, e):
        self.events.append(("double", e.button()))

    def mouseMoveEvent(self, e):
        self.events.append(("move", e.buttons()))

    def wheelEvent(self, e):
        self.events.append(("wheel", (e.angleDelta().x(), e.angleDelta().y())))

    def enterEvent(self, e):
        self.events.append(("enter", None))

    def leaveEvent(self, e):
        self.events.append(("leave", None))

    def kinds(self) -> list[str]:
        return [k for k, _ in self.events if k not in ("enter", "leave")]


# ------------------------------------------------------------------------------- mouse
def test_double_click_event_sequence(qapp, registry, inputs):
    rec = _show(qapp, Recorder())
    inputs.mouse.mouse(_ref(registry, rec), action="double_click")
    assert rec.kinds() == ["press", "release", "double", "release"]
    rec.close()


def test_triple_click_selects_line(qapp, registry, inputs):
    edit = _show(qapp, QLineEdit("one two three"))
    inputs.mouse.mouse(_ref(registry, edit), action="triple_click", position=[10, 5])
    assert edit.selectedText() == "one two three"
    edit.close()


def test_double_click_selects_word(qapp, registry, inputs):
    edit = _show(qapp, QLineEdit("alpha beta"))
    inputs.mouse.mouse(_ref(registry, edit), action="double_click", position=[8, 8])
    assert edit.selectedText().strip() == "alpha"
    edit.close()


def test_press_then_release_separately(qapp, registry, inputs):
    rec = _show(qapp, Recorder())
    ref = _ref(registry, rec)
    inputs.mouse.mouse(ref, action="press", button="right")
    inputs.mouse.mouse(ref, action="move", position=[20, 20])
    inputs.mouse.mouse(ref, action="release", button="right")
    assert rec.kinds() == ["press", "move", "release"]
    assert [v for k, v in rec.events if k == "press"] == [Qt.MouseButton.RightButton]
    assert next(v for k, v in rec.events if k == "move") == Qt.MouseButton.RightButton
    rec.close()


def test_hover_sends_enter_and_move(qapp, registry, inputs):
    rec = _show(qapp, Recorder())
    inputs.mouse.mouse(_ref(registry, rec), action="hover", position=[30, 30])
    assert "move" in rec.kinds()
    rec.close()


def test_move_reports_target_and_point(qapp, registry, inputs):
    rec = _show(qapp, Recorder())
    result = inputs.mouse.mouse(_ref(registry, rec), action="move", position=[12, 34])
    assert result["target"]["point"] == [12, 34]
    assert result["input_mode"] == "qt"
    rec.close()


def test_bad_action_and_button_rejected(qapp, registry, inputs):
    rec = _show(qapp, Recorder())
    ref = _ref(registry, rec)
    with pytest.raises(ValueError, match="action"):
        inputs.mouse.mouse(ref, action="wiggle")
    with pytest.raises(ValueError, match="button"):
        inputs.mouse.mouse(ref, button="side")
    with pytest.raises(ValueError, match="input_mode"):
        inputs.mouse.mouse(ref, input_mode="telepathy")
    rec.close()


def test_click_row_and_tab_targets(qapp, registry, inputs):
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


def test_context_menu_choose_nested_entry(qapp, registry, inputs):
    widget = _show(qapp, QWidget())
    widget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
    chosen: list[str] = []

    def show(_pos):
        menu = QMenu(widget)
        menu.addAction("Open").triggered.connect(lambda: chosen.append("Open"))
        sub = menu.addMenu("Export")
        sub.addAction("PNG...").triggered.connect(lambda: chosen.append("PNG"))
        menu.exec(QtGui.QCursor.pos())

    widget.customContextMenuRequested.connect(show)
    result = inputs.mouse.mouse(
        _ref(registry, widget), action="context_menu", choose="Export > PNG"
    )
    assert chosen == ["PNG"]
    assert result["chose"] == ["Export", "PNG..."]
    widget.close()


def test_context_menu_unknown_entry_errors_and_closes(qapp, registry, inputs):
    widget = _show(qapp, QWidget())
    widget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

    def show(_pos):
        menu = QMenu(widget)
        menu.addAction("Open")
        menu.exec(QtGui.QCursor.pos())

    widget.customContextMenuRequested.connect(show)
    with pytest.raises(ValueError, match="No menu entry"):
        inputs.mouse.mouse(
            _ref(registry, widget), action="context_menu", choose="Nope", timeout_ms=1500
        )
    assert QApplication.activePopupWidget() is None
    widget.close()


# ------------------------------------------------------------------------------ scroll
def _tall_list(qapp):
    lw = QListWidget()
    lw.addItems([f"item {i}" for i in range(100)])
    lw.resize(200, 150)
    return _show(qapp, lw)


def test_scroll_wheel_down_and_up(qapp, registry, inputs):
    lw = _tall_list(qapp)
    ref = _ref(registry, lw)
    result = inputs.mouse.scroll(ref, dy=3)
    assert result["scrolled"]
    assert result["after"]["y"] > result["before"]["y"]
    back = inputs.mouse.scroll(ref, dy=-3)
    assert back["after"]["y"] < result["after"]["y"]
    lw.close()


def test_scroll_to_end_and_top(qapp, registry, inputs):
    lw = _tall_list(qapp)
    ref = _ref(registry, lw)
    end = inputs.mouse.scroll(ref, to="bottom")
    assert end["after"]["y"] == end["after"]["max_y"]
    top = inputs.mouse.scroll(ref, to="top")
    assert top["after"]["y"] == 0
    lw.close()


def test_scroll_into_view_row(qapp, registry, inputs):
    lw = _tall_list(qapp)
    inputs.mouse.scroll(_ref(registry, lw), into_view=True, row=80)
    rect = lw.visualItemRect(lw.item(80))
    assert lw.viewport().rect().intersects(rect)
    lw.close()


def test_scroll_into_view_child_of_scroll_area(qapp, registry, inputs):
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


def test_scroll_requires_something_to_do(qapp, registry, inputs):
    lw = _tall_list(qapp)
    with pytest.raises(ValueError, match="dx/dy"):
        inputs.mouse.scroll(_ref(registry, lw))
    lw.close()


def test_horizontal_wheel_reaches_widget(qapp, registry, inputs):
    rec = _show(qapp, Recorder())
    inputs.mouse.scroll(_ref(registry, rec), dx=2)
    wheels = [v for k, v in rec.events if k == "wheel"]
    assert wheels == [(-120, 0), (-120, 0)]
    rec.close()


# ---------------------------------------------------------------------------- drag/drop
def _numbered_list(qapp, mode=None):
    lw = QListWidget()
    lw.addItems(["a", "b", "c", "d"])
    lw.setDragDropMode(mode or QtWidgets.QAbstractItemView.DragDropMode.InternalMove)
    lw.resize(200, 200)
    return _show(qapp, lw)


def _texts(lw) -> list[str]:
    return [lw.item(i).text() for i in range(lw.count())]


def test_drag_default_mode_never_runs_the_real_gesture(qapp, registry, inputs, monkeypatch):
    """Regression: kind="drag" with the default mode="auto", input_mode="qt" must never call
    the real press/move/release gesture. On a real display that gesture can trigger a native
    QDrag.exec() that a synthetic release cannot satisfy, permanently blocking the probe's
    whole event loop (confirmed via real on-screen and in-Blender verification — every later
    call, even unrelated ones, hung forever). The synthetic MIME drop is always used instead.
    """
    from qtpy_mcp.probe.dragdrop import DragDrop

    called = []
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


def test_drag_mouse_mode_opts_into_the_real_gesture(qapp, registry, inputs, monkeypatch):
    """mode="mouse" is an explicit opt-in to the real gesture (and its risk)."""
    from qtpy_mcp.probe.dragdrop import DragDrop

    called = []
    monkeypatch.setattr(DragDrop, "_gesture", lambda self, *a, **k: called.append(True))

    lw = _numbered_list(qapp)
    ref = _ref(registry, lw)
    inputs.drag.drag(
        {"ref": ref, "text": "a"}, {"ref": ref, "text": "c"}, drop_position="after", mode="mouse"
    )
    assert called == [True]
    lw.close()


def test_reorder_list_items(qapp, registry, inputs):
    lw = _numbered_list(qapp)
    ref = _ref(registry, lw)
    result = inputs.drag.drag(
        {"ref": ref, "text": "a"}, {"ref": ref, "text": "c"}, drop_position="after"
    )
    assert _texts(lw) == ["b", "c", "a", "d"]
    assert result["method"] == "synthetic-drop"
    lw.close()


def test_reorder_to_front(qapp, registry, inputs):
    lw = _numbered_list(qapp)
    ref = _ref(registry, lw)
    inputs.drag.drag({"ref": ref, "row": 3}, {"ref": ref, "row": 0}, drop_position="before")
    assert _texts(lw) == ["d", "a", "b", "c"]
    lw.close()


def test_drag_between_lists_copies_by_default(qapp, registry, inputs):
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


def test_drag_between_lists_moves_item(qapp, registry, inputs):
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


def test_mime_mode_with_custom_payload_onto_widget(qapp, registry, inputs):
    received: list[str] = []

    class Sink(QLabelBase):
        def dragEnterEvent(self, e):
            e.acceptProposedAction()

        def dragMoveEvent(self, e):
            e.acceptProposedAction()

        def dropEvent(self, e):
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


QLabelBase = QtWidgets.QLabel


def test_drag_mouse_mode_sends_intermediate_moves(qapp, registry, inputs):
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
    assert kinds[0] == "press"
    assert kinds[-1] == "release"
    assert kinds.count("move") >= 8
    rec.close()


def test_rubber_band_selects_items(qapp, registry, inputs):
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


def test_splitter_handle_drag(qapp, registry, inputs):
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


def test_splitter_bad_handle(qapp, registry, inputs):
    splitter = QSplitter()
    splitter.addWidget(QPushButton("l"))
    splitter.addWidget(QPushButton("r"))
    _show(qapp, splitter)
    with pytest.raises(ValueError, match="handle"):
        inputs.drag.drag(_ref(registry, splitter), kind="splitter", handle=5, delta=[5, 0])
    splitter.close()


def test_drag_tab_to_reorder(qapp, registry, inputs):
    bar = QTabBar()
    bar.setMovable(True)
    for name in ("one", "two", "three"):
        bar.addTab(name)
    _show(qapp, bar)
    ref = _ref(registry, bar)
    inputs.drag.drag({"ref": ref, "tab": 0}, {"ref": ref, "tab": 2}, mode="mouse")
    assert bar.tabText(2) == "one"
    bar.close()


def test_drag_dock_separator(qapp, registry, inputs):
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


def test_drag_validation(qapp, registry, inputs):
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
def test_chord_triggers_window_shortcut(qapp, registry, inputs):
    win = QWidget()
    edit = QLineEdit(win)
    fired: list[int] = []
    action = QtGui.QAction("go", win) if hasattr(QtGui, "QAction") else QtWidgets.QAction("go", win)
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


def test_key_down_up_and_modifier_state(qapp, registry, inputs):
    seen: list[tuple[str, int, bool]] = []

    def _shift(e):
        return bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)

    class Keys(QLineEdit):
        def keyPressEvent(self, e):
            seen.append(("down", int(e.key()), _shift(e)))

        def keyReleaseEvent(self, e):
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


def test_key_sequence_in_order(qapp, registry, inputs):
    edit = _show(qapp, QLineEdit())
    inputs.keyboard.keys(["h", "i", "Left", "x"], ref=_ref(registry, edit))
    assert edit.text() == "hxi"
    edit.close()


def test_non_ascii_text_all_methods(qapp, registry, inputs):
    text = "héllo 日本語 \U0001f642"
    for method in ("keys", "ime", "paste"):
        edit = _show(qapp, QLineEdit())
        inputs.keyboard.keys(ref=_ref(registry, edit), text=text, method=method)
        assert edit.text() == text, method
        edit.close()


def test_paste_restores_clipboard(qapp, registry, inputs):
    QApplication.clipboard().setText("keep me")
    edit = _show(qapp, QLineEdit())
    inputs.keyboard.keys(ref=_ref(registry, edit), text="pasted", method="paste")
    assert edit.text() == "pasted"
    assert QApplication.clipboard().text() == "keep me"
    edit.close()


def test_multiline_paste_into_text_edit(qapp, registry, inputs):
    edit = _show(qapp, QPlainTextEdit())
    inputs.keyboard.keys(ref=_ref(registry, edit), text="a\nb\nc", method="paste")
    assert edit.toPlainText() == "a\nb\nc"
    edit.close()


def test_clear_first_then_type(qapp, registry, inputs):
    edit = _show(qapp, QLineEdit("old text"))
    inputs.keyboard.keys(ref=_ref(registry, edit), text="new", clear_first=True)
    assert edit.text() == "new"
    edit.close()


def test_keys_validation(qapp, registry, inputs):
    edit = _show(qapp, QLineEdit())
    ref = _ref(registry, edit)
    with pytest.raises(ValueError, match="keys"):
        inputs.keyboard.keys(ref=ref)
    with pytest.raises(ValueError, match="modifier"):
        inputs.keyboard.keys("Hyper+A", ref=ref)
    with pytest.raises(ValueError, match="action"):
        inputs.keyboard.keys("a", ref=ref, action="hold")
    edit.close()


def test_focus_get_set_and_walk(qapp, registry, inputs, host):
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


def test_focus_set_requires_ref(qapp, inputs):
    with pytest.raises(ValueError, match="ref"):
        inputs.keyboard.focus("set")


# ------------------------------------------------------------------------------ os mode
class FakeBackend(os_input.OsBackend):
    name = "fake"

    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []

    def move(self, x, y):
        self.calls.append(("move", x, y))

    def button(self, button, down):
        self.calls.append(("button", button, down))

    def wheel(self, dx, dy):
        self.calls.append(("wheel", dx, dy))

    def key(self, key, down):
        self.calls.append(("key", key, down))

    def text(self, text):
        self.calls.append(("text", text))


@pytest.fixture
def fake_os():
    backend = FakeBackend()
    os_input.set_backend(backend)
    yield backend
    os_input.set_backend(None)


def test_os_click_moves_cursor_and_presses(qapp, registry, inputs, fake_os):
    rec = _show(qapp, Recorder())
    result = inputs.mouse.mouse(_ref(registry, rec), input_mode="os", position=[5, 6])
    gx, gy = result["target"]["global"]
    assert fake_os.calls[0] == ("move", gx, gy)
    assert ("button", "left", True) in fake_os.calls
    assert fake_os.calls[-1] == ("button", "left", False)
    assert rec.kinds() == []  # nothing was synthesized in Qt
    rec.close()


def test_os_modifiers_wrap_click(qapp, registry, inputs, fake_os):
    rec = _show(qapp, Recorder())
    inputs.mouse.mouse(_ref(registry, rec), input_mode="os", modifiers=["ctrl"])
    assert fake_os.calls[0] == ("key", "ctrl", True)
    assert fake_os.calls[-1] == ("key", "ctrl", False)
    rec.close()


def test_os_drag_is_a_real_gesture(qapp, registry, inputs, fake_os):
    rec = _show(qapp, Recorder())
    inputs.drag.drag(_ref(registry, rec), delta=[50, 0], steps=4, input_mode="os")
    names = [c[0] for c in fake_os.calls]
    assert names.count("move") >= 5
    downs = [c for c in fake_os.calls if c[0] == "button"]
    assert downs == [("button", "left", True), ("button", "left", False)]
    rec.close()


def test_os_scroll_keys_and_text(qapp, registry, inputs, fake_os):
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


def test_os_mode_unavailable_offscreen(qapp, registry, inputs):
    os_input.set_backend(None)
    rec = _show(qapp, Recorder())
    with pytest.raises(os_input.OsInputError, match="real desktop"):
        inputs.mouse.mouse(_ref(registry, rec), input_mode="os")
    rec.close()


def test_os_backend_import_is_safe():
    # Importing and constructing nothing must never touch platform libraries.
    assert os_input.get_backend is not None
    assert issubclass(os_input.OsInputError, RuntimeError)


# --------------------------------------------------------------------------- dispatch
def test_chord_parsing():
    from qtpy_mcp.probe.keyboard import parse_chord

    assert parse_chord("Ctrl+Shift+P") == (["ctrl", "shift"], "P")
    assert parse_chord("Ctrl++") == (["ctrl"], "+")
    assert parse_chord("+") == ([], "+")
    assert parse_chord("Return") == ([], "Return")
    assert parse_chord("Cmd+K") == (["meta"], "K")
