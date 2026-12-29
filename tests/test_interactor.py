"""Tests for the Interactor module."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest

from qtpy_mcp.probe._qt import QtWidgets as _QtWidgets

if TYPE_CHECKING:
    from qtpy_mcp.json_types import JsonObject
    from qtpy_mcp.probe._qt import QtGui, QtWidgets


QLabel = _QtWidgets.QLabel
QLineEdit = _QtWidgets.QLineEdit
QTextEdit = _QtWidgets.QTextEdit

WAIT_TIMEOUT_SHORT_MS = 200
_REF_PATTERN = re.compile(r"\[ref=([^\]]+)\]")


def _snapshot_and_find_ref(introspector, name):
    """Take snapshot and find ref for widget with given objectName."""
    tree = introspector.snapshot()["tree"]

    for row in tree.splitlines():
        if name not in row:
            continue

        match = _REF_PATTERN.search(row)

        if match:
            return match.group(1)

    raise ValueError(f"Widget '{name}' not found in snapshot")


def test_click_button(qapp, sample_window, introspector, interactor):
    """Click button."""
    btn_ref = _snapshot_and_find_ref(introspector, "IncrementButton")
    label = sample_window.findChild(QLabel, "CounterLabel")
    assert label.text() == "Count: 0"

    interactor.click(btn_ref)
    assert label.text() == "Count: 1"

    interactor.click(btn_ref)
    assert label.text() == "Count: 2"


def test_type_text(qapp, sample_window, introspector, interactor):
    """Type text."""
    edit_ref = _snapshot_and_find_ref(introspector, "SearchField")
    edit = sample_window.findChild(QLineEdit, "SearchField")

    interactor.type_text(edit_ref, "hello world")
    assert edit.text() == "hello world"


def test_type_text_use_clipboard_line_edit(qapp, sample_window, introspector, interactor):
    """Type text use clipboard line edit."""
    edit_ref = _snapshot_and_find_ref(introspector, "SearchField")
    edit = sample_window.findChild(QLineEdit, "SearchField")

    interactor.type_text(edit_ref, "clipboard text", use_clipboard=True)
    assert edit.text() == "clipboard text"


def _notes_field(sample_window: QtWidgets.QMainWindow) -> QtWidgets.QTextEdit:
    """Return the notes field of the sample window."""
    from qtpy_mcp.probe._qt import QtWidgets as _QtWidgets

    _QTE = _QtWidgets.QTextEdit

    return sample_window.findChild(_QTE, "NotesField")


def test_type_text_use_clipboard_multiline_text_edit(qapp, sample_window, introspector, interactor):
    """Multiline clipboard text reaches a text edit unchanged."""
    text_edit = _notes_field(sample_window)

    if text_edit is None:
        pytest.skip("NotesField not in sample_app")

    edit_ref = _snapshot_and_find_ref(introspector, "NotesField")
    multiline = "line one\nline two\nline three"
    interactor.type_text(edit_ref, multiline, use_clipboard=True)
    assert text_edit.toPlainText() == multiline


def _application_clipboard() -> QtGui.QClipboard:
    """Return the application clipboard."""
    from qtpy_mcp.probe._qt import QtWidgets as _QtWidgets

    _QApp = _QtWidgets.QApplication

    return _QApp.clipboard()


def test_type_text_clipboard_restores_previous(qapp, sample_window, introspector, interactor):
    """Clipboard content before the call should be restored after."""
    clipboard = _application_clipboard()
    clipboard.setText("sentinel")

    edit_ref = _snapshot_and_find_ref(introspector, "SearchField")
    interactor.type_text(edit_ref, "new content", use_clipboard=True)

    assert clipboard.text() == "sentinel"


def test_type_text_clear_first(qapp, sample_window, introspector, interactor):
    """``clear_first`` replaces the field's text instead of appending."""
    edit_ref = _snapshot_and_find_ref(introspector, "SearchField")
    edit = sample_window.findChild(QLineEdit, "SearchField")

    interactor.type_text(edit_ref, "old text")
    assert edit.text() == "old text"

    interactor.type_text(edit_ref, "new text", clear_first=True)
    assert edit.text() == "new text"


def test_key_press(qapp, sample_window, introspector, interactor):
    """Single key presses type into the field in order."""
    edit_ref = _snapshot_and_find_ref(introspector, "SearchField")
    edit = sample_window.findChild(QLineEdit, "SearchField")

    interactor.type_text(edit_ref, "abc")
    interactor.key_press("Backspace", ref=edit_ref)
    assert edit.text() == "ab"


def test_click_unknown_ref(qapp, sample_window, introspector, interactor):
    """Clicking a ref that does not exist raises."""
    introspector.snapshot()

    with pytest.raises(ValueError, match="not found"):
        interactor.click("w9999")


def test_set_property(qapp, sample_window, introspector, interactor):
    """Setting a property changes the live widget."""
    edit_ref = _snapshot_and_find_ref(introspector, "SearchField")
    result = interactor.set_property(edit_ref, "placeholderText", "New placeholder")
    assert result["ok"]
    edit = sample_window.findChild(QLineEdit, "SearchField")
    assert edit.placeholderText() == "New placeholder"


def test_invoke_slot_with_args(qapp, sample_window, introspector, interactor):
    """A slot invoked with an argument changes the widget."""
    edit_ref = _snapshot_and_find_ref(introspector, "SearchField")
    edit = sample_window.findChild(QLineEdit, "SearchField")

    result = interactor.invoke_slot(edit_ref, "setText", args=["via invoke"])
    assert result["ok"]
    assert edit.text() == "via invoke"


def test_wait_for_widget_visible(qapp, sample_window, interactor):
    """Waiting for a visible widget succeeds and reports the elapsed time."""
    result = interactor.wait_for(
        condition="widget_visible",
        object_name="MainWindow",
        timeout_ms=1000,
    )
    assert result["ok"] is True
    assert result["elapsed_ms"] >= 0


def test_wait_for_timeout(qapp, sample_window, interactor):
    """Waiting for a widget that never appears raises ``TimeoutError``."""
    with pytest.raises(TimeoutError, match="Timed out"):
        interactor.wait_for(
            condition="widget_visible",
            object_name="NonexistentWidget",
            timeout_ms=WAIT_TIMEOUT_SHORT_MS,
        )


# --- get_text tests ---


def test_get_text_line_edit(qapp, sample_window, introspector, interactor):
    """A line edit's text and length are returned."""
    edit_ref = _snapshot_and_find_ref(introspector, "SearchField")
    edit = sample_window.findChild(QLineEdit, "SearchField")
    edit.setText("hello test")
    qapp.processEvents()

    result = interactor.get_text(edit_ref)
    assert result["text"] == "hello test"
    assert result["length"] == 10


def test_get_text_label(qapp, sample_window, introspector, interactor):
    """A label's text is returned."""
    ref = _snapshot_and_find_ref(introspector, "CounterLabel")
    result = interactor.get_text(ref)
    assert result["text"] == "Count: 0"


def test_get_text_unsupported(qapp, sample_window, introspector, interactor):
    """Reading text from a plain panel raises."""
    ref = _snapshot_and_find_ref(introspector, "LeftPanel")

    with pytest.raises(ValueError, match="does not support text extraction"):
        interactor.get_text(ref)


def _assert_two_line_text(expected_text: str, result: JsonObject) -> None:
    """Assert the reply holds the whole two-line text."""
    assert result["text"] == expected_text
    assert result["length"] == len(expected_text)
    assert result["line_count"] == 2


def test_get_text_text_edit(qapp, registry, interactor):
    """A text edit reply includes the length and line count."""
    editor = QTextEdit()
    expected_text = "line one\nline two"
    editor.setPlainText(expected_text)
    ref = registry.register(editor, prefix="w")

    result = interactor.get_text(ref)
    _assert_two_line_text(expected_text, result)

    editor.deleteLater()
    qapp.processEvents()


# --- trigger_action tests ---


def test_trigger_action_by_text(qapp, registry, interactor):
    """Choosing an action by text triggers only that action."""
    from qtpy_mcp.probe._qt import QtWidgets as _QtWidgets

    QMenu = _QtWidgets.QMenu

    triggered = []
    menu = QMenu("Test")
    menu.addAction("Open")
    save = menu.addAction("Save")
    save.triggered.connect(lambda: triggered.append("Save"))

    ref = registry.register(menu, prefix="w")
    result = interactor.trigger_action(ref, action_text="Save")
    assert result["ok"] is True
    assert triggered == ["Save"]

    menu.deleteLater()
    qapp.processEvents()


def test_trigger_action_by_index(qapp, registry, interactor):
    """Choosing an action by index triggers that entry."""
    from qtpy_mcp.probe._qt import QtWidgets as _QtWidgets

    QMenu = _QtWidgets.QMenu

    triggered = []
    menu = QMenu("Test")
    open_act = menu.addAction("Open")
    open_act.triggered.connect(lambda: triggered.append("Open"))
    menu.addAction("Save")

    ref = registry.register(menu, prefix="w")
    interactor.trigger_action(ref, action_index=0)
    assert triggered == ["Open"]

    menu.deleteLater()
    qapp.processEvents()


def test_trigger_action_ampersand_stripping(qapp, registry, interactor):
    """The ``&`` mnemonic is ignored when matching action text."""
    from qtpy_mcp.probe._qt import QtWidgets as _QtWidgets

    QMenu = _QtWidgets.QMenu

    triggered = []
    menu = QMenu("Test")
    act = menu.addAction("&Save")
    act.triggered.connect(lambda: triggered.append("Save"))

    ref = registry.register(menu, prefix="w")
    interactor.trigger_action(ref, action_text="Save")
    assert triggered == ["Save"]

    menu.deleteLater()
    qapp.processEvents()


def _test_menu() -> QtWidgets.QMenu:
    """Build an empty menu titled "Test"."""
    from qtpy_mcp.probe._qt import QtWidgets as _QtWidgets

    QMenu = _QtWidgets.QMenu

    return QMenu("Test")


def test_trigger_action_disabled(qapp, registry, interactor):
    """A disabled action is refused."""
    menu = _test_menu()
    act = menu.addAction("Save")
    act.setEnabled(False)

    ref = registry.register(menu, prefix="w")

    with pytest.raises(ValueError, match="disabled"):
        interactor.trigger_action(ref, action_text="Save")

    menu.deleteLater()
    qapp.processEvents()


def test_trigger_action_not_found(qapp, registry, interactor):
    """Text that matches no action raises."""
    menu = _test_menu()
    menu.addAction("Open")

    ref = registry.register(menu, prefix="w")

    with pytest.raises(ValueError, match="No action matching"):
        interactor.trigger_action(ref, action_text="Nonexistent")

    menu.deleteLater()
    qapp.processEvents()


def test_trigger_action_requires_exactly_one_selector(qapp, registry, interactor):
    """Giving both or neither selector raises."""
    menu = _test_menu()
    menu.addAction("Open")

    ref = registry.register(menu, prefix="w")

    with pytest.raises(ValueError, match="exactly one"):
        interactor.trigger_action(ref, action_text="Open", action_index=0)

    menu.deleteLater()
    qapp.processEvents()
