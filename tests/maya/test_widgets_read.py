"""Discovery and reading tools against Maya's own Qt widgets and a ``maya.cmds`` window."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

from qtpy_mcp.client import QtClient
from qtpy_mcp.client.codegen import locate
from tests.maya.conftest import MayaApp
from tests.maya.widgets_support import build_windows, cmds, ref_in


@pytest.fixture(scope="module")
def ui(maya: MayaApp) -> MayaApp:
    build_windows(maya)
    return maya


@pytest.fixture(scope="module")
def client(ui: MayaApp) -> Iterator[QtClient]:
    qt = QtClient.connect(ui.pid)
    yield qt
    qt.close()


def test_snapshot_of_main_window_has_the_main_panels(ui: MayaApp) -> None:
    main = ui.ref(object_name="MayaWindow", class_name="QWidget")

    out = ui.text("qt_snapshot", root_ref=main, max_depth=30, skip_hidden=True)

    assert "QMenuBar" in out
    assert 'QTableView "mainChannelBox"' in out
    assert 'QWidget "TimeSlider"' in out
    assert "helpLine1" in out


def test_snapshot_of_cmds_window_lists_its_controls(ui: MayaApp) -> None:
    panel = ui.ref(object_name="qtmcpPanel")

    out = ui.text("qt_snapshot", root_ref=panel, max_depth=3)

    for name in ("qtmcpButton", "qtmcpText", "qtmcpCheck", "qtmcpMenu", "qtmcpList"):
        assert f'"{name}"' in out


def test_find_widget_by_class_name_object_name_and_text(ui: MayaApp) -> None:
    by_class = ui.text("qt_find_widget", class_name="QCheckBox", visible_only=True)
    by_name = ui.text("qt_find_widget", object_name="qtmcpButton")
    by_text = ui.text("qt_find_widget", text="Count Click")

    assert 'QCheckBox "qtmcpCheck"' in by_class
    assert 'QPushButton "qtmcpButton"' in by_name
    assert ref_in(ui, ui.ref(object_name="qtmcpPanel"), text="Count Click") in by_text


def test_find_widget_visible_only_hides_the_unselected_tab(ui: MayaApp) -> None:
    hidden = ui.text("qt_find_widget", text="second tab", visible_only=True)
    shown = ui.text("qt_find_widget", text="second tab", visible_only=False)

    assert "No widgets found" in hidden
    assert "QLabel" in shown


def test_find_anywhere_finds_maya_editors(ui: MayaApp) -> None:
    channel_box = ui.text("qt_find_anywhere", describe="Channel Box")
    time_slider = ui.text("qt_find_anywhere", describe="Time Slider")
    outliner = ui.text("qt_find_anywhere", describe="Outliner")

    assert "mainChannelBox" in channel_box
    assert 'QWidget "TimeSlider"' in time_slider
    assert "utliner" in outliner


def test_widget_details_match_what_maya_reports(ui: MayaApp) -> None:
    ref = ui.ref(object_name="qtmcpButton")

    out = ui.text("qt_widget_details", ref=ref)

    assert out.startswith("Class: QPushButton")
    assert "Name: qtmcpButton" in out
    assert "toolTip: counts clicks" in out
    width = cmds(ui, "button('qtmcpButton', query=True, width=True)")
    assert f"{width}x" in out


def test_object_tree_shows_non_widget_objects(ui: MayaApp) -> None:
    panel = ui.ref(object_name="qtmcpPanel")

    out = ui.text("qt_object_tree", root_ref=panel, max_depth=3)

    assert "QVBoxLayout" in out
    assert 'QSlider "slider"' in out
    assert "QStandardItemModel" in out


def test_list_windows_names_the_main_window_and_the_panel(ui: MayaApp) -> None:
    out = ui.text("qt_list_windows")

    assert 'QWidget "MayaWindow"' in out
    assert 'QWidget "qtmcpPanel"' in out
    assert "qtmcpExtra" in out


def test_get_text_reads_cmds_values(ui: MayaApp) -> None:
    ui.py_exec(
        "import maya.cmds as c; c.textField('qtmcpText', e=True, text='from maya');"
        "c.scrollField('qtmcpNotes', e=True, text='line one\\nline two')"
    )

    button = ui.text("qt_get_text", ref=ui.ref(object_name="qtmcpButton"))
    field = ui.text("qt_get_text", ref=ui.ref(object_name="qtmcpText"))
    notes = ui.text("qt_get_text", ref=ui.ref(object_name="qtmcpNotes"))

    assert button.endswith("Count Click")
    assert field.endswith("from maya")
    assert "2 lines" in notes
    assert "line two" in notes


def test_neighbors_follow_the_column_layout(ui: MayaApp) -> None:
    out = ui.text("qt_neighbors", ref=ui.ref(object_name="qtmcpText"))

    assert re.search(r'above: QPushButton "qtmcpButton"', out)
    assert re.search(r'below: QCheckBox "qtmcpCheck"', out)


def test_describe_layout_lists_rows_and_tab_order(ui: MayaApp) -> None:
    out = ui.text("qt_describe_layout", ref=ui.ref(object_name="qtmcpButton"))

    assert out.startswith('Window QWidget "qtmcp panel"')
    assert 'QPushButton "qtmcpButton"' in out
    assert "Tab order:" in out
    assert 'QLineEdit "qtmcpText"' in out


def test_describe_layout_by_window_title(ui: MayaApp) -> None:
    out = ui.text("qt_describe_layout", window_title="qtmcp extra")

    assert 'Window QWidget "qtmcp extra"' in out
    assert 'QLineEdit "qtmcpIntField"' in out


def test_check_visible_distinguishes_shown_and_hidden_widgets(ui: MayaApp) -> None:
    shown = ui.text("qt_check_visible", ref=ui.ref(object_name="qtmcpButton"))
    hidden_label = ref_in(ui, ui.ref(object_name="qtmcpPanel"), text="second tab")

    hidden = ui.text("qt_check_visible", ref=hidden_label)

    assert "fully visible" in shown
    assert "100% visible" in shown
    assert "NOT visible" in hidden


def test_layout_check_reports_cmds_widgets(ui: MayaApp) -> None:
    out = ui.text("qt_layout_check")

    assert out.startswith("Layout issues")
    assert 'smaller_than_hint: QPlainTextEdit "qtmcpNotes"' in out


def test_read_hint_tooltip_is_the_cmds_annotation(ui: MayaApp) -> None:
    ref = ui.ref(object_name="qtmcpButton")

    out = json.loads(ui.text("qt_read_hint", kind="tooltip", ref=ref))

    assert out["tooltip"] == "counts clicks"
    assert out["status_tip"] == "counts clicks"


def test_read_hint_tooltip_of_a_shelf_button(ui: MayaApp) -> None:
    ui.run_script(Path(__file__).resolve().parents[1] / "fixtures/maya/scripts/shelf_button.py")
    ref = ui.text("qt_find_anywhere", describe="qtmcp shelf sphere")
    match = re.search(r"\[ref=([^\]]+)\]", ref)
    assert match, ref

    out = json.loads(ui.text("qt_read_hint", kind="tooltip", ref=match.group(1)))

    assert out["tooltip"] == "qtmcp shelf sphere"


def test_read_hint_status_of_main_window(ui: MayaApp) -> None:
    ui.py_exec(
        "from PySide6 import QtWidgets;"
        "main = [w for w in QtWidgets.QApplication.topLevelWidgets()"
        " if w.objectName() == 'MayaWindow'][0];"
        "main.findChildren(QtWidgets.QStatusBar, 'helpLine1')[0].showMessage('qtmcp status', 0)"
    )

    reply = json.loads(ui.text("qt_read_hint", kind="status"))

    assert reply["text"] == "qtmcp status"
    assert reply["visible"] is True


def test_read_hint_status_with_a_ref_into_the_main_window(ui: MayaApp) -> None:
    ref = ui.ref(object_name="mainChannelBox", class_name="QTableView")

    reply = json.loads(ui.text("qt_read_hint", kind="status", ref=ref))

    assert reply["text"] == "qtmcp status"


def test_read_hint_status_of_a_plain_window_says_there_is_no_status_bar(ui: MayaApp) -> None:
    result = ui.call("qt_read_hint", kind="status", ref=ui.ref(object_name="qtmcpButton"))

    assert result.is_error
    assert "no status bar" in str(result.content[0].text)


def test_generate_locator_resolves_back_to_the_widget(ui: MayaApp, client: QtClient) -> None:
    ref = ui.ref(object_name="qtmcpButton")

    out = ui.text("qt_generate_locator", ref=ref)

    assert "Chose object_name" in out
    locator = json.loads(out[out.index("{") : out.index("\n}\n") + 2])
    assert locator["object_name"] == "qtmcpButton"
    assert locate(client, locator) == ref


def test_generate_locator_for_a_widget_with_a_shared_name(ui: MayaApp, client: QtClient) -> None:
    slider_grp = ui.ref(object_name="qtmcpSlider")
    field = ref_in(ui, slider_grp, class_name="QLineEdit", object_name="field")

    out = ui.text("qt_generate_locator", ref=field)

    locator = json.loads(out[out.index("{") : out.index("\n}\n") + 2])
    assert locator["strategy"] != "object_name" or "parent" in locator
    assert locate(client, locator) == field


def test_accessibility_audit_flags_the_unlabelled_button(ui: MayaApp) -> None:
    ref = ui.ref(object_name="qtmcpNoLabel")

    report = json.loads(ui.text("qt_accessibility_audit"))

    assert report["scanned"] > 100
    flagged = {issue["ref"]: issue for issue in report["issues"]}
    assert flagged[ref]["type"] == "missing_accessible_name"
    assert ui.ref(object_name="qtmcpButton") not in flagged


def test_thread_check_lists_a_worker_thread(ui: MayaApp) -> None:
    ui.py_exec(
        "from PySide6 import QtCore; import __main__;"
        "t = QtCore.QThread(__main__.qtmcp_qt_window); t.setObjectName('qtmcpWorker'); t.start();"
        "__main__.qtmcp_thread = t"
    )
    try:
        out = ui.text("qt_thread_check")
    finally:
        ui.py_exec(
            "import __main__; t = __main__.qtmcp_thread; t.quit(); t.wait(2000);"
            "__main__.qtmcp_thread = None"
        )

    assert out.startswith("GUI thread:")
    assert "qtmcpWorker" in out


def test_messages_return_qt_warnings_by_level(ui: MayaApp) -> None:
    ui.text("qt_messages", level="debug")  # reading empties the buffer
    ui.py_exec("from PySide6 import QtCore; QtCore.qWarning('qtmcp-warning-marker')")
    ui.py_exec("from PySide6 import QtCore; QtCore.qCritical('qtmcp-critical-marker')")

    critical = ui.text("qt_messages", level="critical")
    ui.py_exec("from PySide6 import QtCore; QtCore.qWarning('qtmcp-warning-marker')")
    ui.py_exec("from PySide6 import QtCore; QtCore.qCritical('qtmcp-critical-marker')")
    warnings = ui.text("qt_messages", level="warning")
    again = ui.text("qt_messages", level="debug")

    assert "[CRITICAL] qtmcp-critical-marker" in critical
    assert "qtmcp-warning-marker" not in critical
    assert "[WARNING] qtmcp-warning-marker" in warnings
    assert "[CRITICAL] qtmcp-critical-marker" in warnings
    assert "qtmcp-" not in again


def test_signals_report_connections_of_cmds_button(ui: MayaApp) -> None:
    ref = ui.ref(object_name="qtmcpButton")

    out = ui.text("qt_signals", ref=ref)

    assert "clicked(): connected" in out
    assert "pressed(): not connected" in out


def test_settings_read_lists_mayas_own_keys(ui: MayaApp) -> None:
    reply = json.loads(ui.text("qt_settings", action="read"))

    assert "Maya" in reply["file"]
    assert reply["values"]


def test_settings_write_and_read_back_an_ini_file(ui: MayaApp, tmp_path: Path) -> None:
    ini = tmp_path / "qtmcp.ini"

    ui.text("qt_settings", action="write", key="widgets/answer", value="42", file=str(ini))
    reply = json.loads(ui.text("qt_settings", action="read", key="widgets/answer", file=str(ini)))

    assert "42" in json.dumps(reply)
    assert "answer=42" in ini.read_text(encoding="utf-8")


def test_environment_changes_and_resets_the_application_font(ui: MayaApp) -> None:
    before = ui.py(
        "__import__('PySide6.QtWidgets', fromlist=['x']).QApplication.font().pointSizeF()"
    )
    try:
        out = ui.text("qt_environment", font_size=17)
        changed = ui.py(
            "__import__('PySide6.QtWidgets', fromlist=['x']).QApplication.font().pointSizeF()"
        )
        direction = ui.text("qt_environment", direction="rtl")
        rtl = ui.py(
            "int(__import__('PySide6.QtWidgets', fromlist=['x'])"
            ".QApplication.layoutDirection().value)"
        )
    finally:
        reset = ui.text("qt_environment", reset=True)
    after = ui.py(
        "__import__('PySide6.QtWidgets', fromlist=['x']).QApplication.font().pointSizeF()"
    )
    ltr = ui.py(
        "int(__import__('PySide6.QtWidgets', fromlist=['x']).QApplication.layoutDirection().value)"
    )

    assert "17.0pt" in out
    assert float(changed) == 17.0
    assert "direction rtl" in direction
    assert rtl == "1"
    assert "modified" not in reset
    assert float(after) == float(before)
    assert ltr == "0"
