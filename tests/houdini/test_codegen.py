"""``qt_codegen`` records a session that spans a QML app docked in Houdini, and replays it."""

from __future__ import annotations

from pathlib import Path

from qtpy_mcp.client import QtClient
from tests.houdini.conftest import QmlPanel

TEST_NAME = "test_recorded_in_houdini"


def record_session(panel: QmlPanel, saved: Path) -> str:
    """Drive the QML panel while ``qt_codegen`` records, and return the generated script."""
    panel.text("qt_codegen", action="start")

    try:
        panel.text("qt_set_value", ref=panel.ref("amountSlider"), value=33)
        panel.text("qt_click", ref=panel.ref("nameField"))
        panel.text("qt_type", ref=panel.ref("nameField"), text="recorded")
    finally:
        panel.text("qt_codegen", action="stop", test_name=TEST_NAME, path=str(saved))

    return saved.read_text(encoding="utf-8")


def _assert_recorded_controls(script: str) -> None:
    """The script names the test and both controls it used."""
    assert f"def {TEST_NAME}" in script
    assert "amountSlider" in script
    assert "nameField" in script


def test_recording_a_qml_session_yields_a_valid_script(panel: QmlPanel, tmp_path: Path) -> None:
    """Recording a QML session yields a valid script."""
    script = record_session(panel, tmp_path / "test_recorded.py")

    _assert_recorded_controls(script)
    assert "recorded" in script
    compile(script, "<recorded>", "exec")


def test_recorded_script_replays_against_the_live_panel(panel: QmlPanel, tmp_path: Path) -> None:
    """Run the generated test with a client for the running Houdini in place of its launcher."""
    saved = tmp_path / "test_recorded.py"
    script = record_session(panel, saved)
    panel.text("qt_set_value", ref=panel.ref("amountSlider"), value=5)
    panel.text("qt_set_property", ref=panel.ref("nameField"), property_name="text", value="")
    namespace: dict[str, object] = {}
    exec(compile(script, str(saved), "exec"), namespace)  # the file is our own generated output
    client = QtClient.connect(panel.app.pid)

    try:
        replay = namespace[TEST_NAME]
        assert callable(replay)
        replay(lambda _command: client)
    finally:
        client.close()

    panel.text(
        "qt_expect",
        ref=panel.ref("amountSlider"),
        kind="property",
        property_name="value",
        expected=33,
        timeout_ms=3000,
    )
    assert "recorded" == panel.label("nameField")
