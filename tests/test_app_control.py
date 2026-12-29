"""Application control: signals, spies, settings, clipboard, animations, stubs."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from qtpy_mcp.probe._qt import QtCore, QtNetwork, QtWidgets
from qtpy_mcp.probe.app_control import AppControl
from qtpy_mcp.probe.ref_registry import RefRegistry


@pytest.fixture
def control(qapp: QtWidgets.QApplication, registry: RefRegistry) -> Iterator[AppControl]:
    """Provide an app controller."""
    ctl = AppControl(registry)

    yield ctl
    ctl.unstub()


def test_emit_signal_reaches_slot(
    control: AppControl, registry: RefRegistry, qapp: QtWidgets.QApplication
) -> None:
    """Emit signal reaches slot."""
    box = QtWidgets.QSpinBox()
    ref = registry.register(box)
    hits = []
    box.valueChanged.connect(lambda *a: hits.append(a))
    out = control.emit_signal(ref, "valueChanged(int)", [7])
    assert "valueChanged" == out["emitted"]
    assert [(7,)] == hits
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    button = QtWidgets.QPushButton("x")
    clicked = []
    button.clicked.connect(lambda *a: clicked.append(a))
    control.emit_signal(registry.register(button), "clicked")
    assert 1 == len(clicked)


def test_emit_unknown_signal_errors(control: AppControl, registry: RefRegistry) -> None:
    """Emit unknown signal errors."""
    ref = registry.register(QtWidgets.QPushButton())

    with pytest.raises(ValueError, match="no signal"):
        control.emit_signal(ref, "nope")


def test_spy_records_args_and_stops(
    control: AppControl, registry: RefRegistry, qapp: QtWidgets.QApplication
) -> None:
    """Spy records args and stops."""
    edit = QtWidgets.QLineEdit()
    ref = registry.register(edit)
    spy = control.spy_start(ref, "textChanged(QString)")
    edit.setText("ab")
    read = control.spy_read(spy["spy_id"])
    assert 1 == read["count"]
    assert ["ab"] == read["events"][0]["args"]
    control.spy_read(spy["spy_id"], clear=True)
    assert 0 == control.spy_read(spy["spy_id"])["count"]
    control.spy_stop(spy["spy_id"])
    edit.setText("abc")  # no longer recorded, and no error

    with pytest.raises(ValueError, match="Unknown spy"):
        control.spy_read(spy["spy_id"])


def test_settings_roundtrip_and_isolation(
    control: AppControl, tmp_path: Path, qapp: QtWidgets.QApplication
) -> None:
    """Settings roundtrip and isolation."""
    original = QtCore.QSettings.defaultFormat()

    try:
        out = control.settings_isolate(str(tmp_path))
        assert out["directory"] == str(tmp_path)
        QtCore.QCoreApplication.setOrganizationName("qtpymcp-test")
        QtCore.QCoreApplication.setApplicationName("qtpymcp-test")
        control.settings_write("a/b", "hello")
        read = control.settings_read("a/b")
        assert read["exists"] and read["value"] == "hello"
        assert str(tmp_path) in control.settings_read()["file"].replace("\\", "/").replace(
            "/", "\\" if "\\" in str(tmp_path) else "/"
        )
    finally:
        QtCore.QSettings.setDefaultFormat(original)


def test_settings_explicit_file(control: AppControl, tmp_path: Path) -> None:
    """Settings explicit file."""
    path = str(tmp_path / "x.ini")
    control.settings_write("k", "v", file=path)
    assert {"k": "v"} == control.settings_read(file=path)["values"]
    assert control.settings_read("missing", file=path)["exists"] is False


def test_clipboard(control: AppControl, qapp: QtWidgets.QApplication) -> None:
    """Clipboard."""
    assert "hello clip" == control.clipboard("hello clip")["text"]
    assert "hello clip" == control.clipboard()["text"]


def test_animations_advance_and_finish(
    control: AppControl, qapp: QtWidgets.QApplication, registry: RefRegistry
) -> None:
    """Animations advance and finish."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    parent = QtWidgets.QWidget()
    anim = QtCore.QPropertyAnimation(parent, b"windowOpacity", parent)
    anim.setDuration(1000)
    anim.setStartValue(1.0)
    anim.setEndValue(0.5)
    anim.start()

    try:
        out = control.animations("advance", 300)
        mine = [a for a in out["animations"] if a["total_ms"] == 1000]
        assert 1 == len(mine)
        assert mine[0]["current_ms"] >= 300
        control.animations("finish")
        assert 1000 == anim.currentTime()
    finally:
        anim.stop()
        parent.deleteLater()

    with pytest.raises(ValueError, match="action must be"):
        control.animations("bogus")


# wanna-split: ignore[WS204]
def test_stub_file_dialogs_and_unstub(control: AppControl, qapp: QtWidgets.QApplication) -> None:
    """Stub file dialogs and unstub."""
    dlg = QtWidgets.QFileDialog
    control.stub_file_dialogs(open=["/a.txt", "/b.txt"], save="/s.txt", directory="/d")
    assert ("/a.txt", "") == dlg.getOpenFileName(None, "Open")
    assert ["/a.txt", "/b.txt"] == dlg.getOpenFileNames(None, "Open")[0]
    assert "/s.txt" == dlg.getSaveFileName(None, "Save")[0]
    assert "/d" == dlg.getExistingDirectory(None, "Dir")
    calls = control.stub_calls()["dialogs"]
    assert ["open", "open_many", "save", "directory"] == [c["kind"] for c in calls]
    control.stub_file_dialogs(cancel=True)
    assert "" == dlg.getOpenFileName(None, "Open")[0]
    assert control.unstub()["restored"] >= 4
    assert "stub" not in getattr(dlg.getOpenFileName, "__name__", "")


def test_stub_network_replies(control: AppControl, qapp: QtWidgets.QApplication) -> None:
    """Stub network replies."""
    control.stub_network([{"url_contains": "/api/ok", "status": 200, "body": "hi there"}])
    mgr = QtNetwork.QNetworkAccessManager()
    got = {}

    def done(reply: QtNetwork.QNetworkReply) -> None:
        got["status"] = reply.attribute(QtNetwork.QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        got["body"] = bytes(reply.readAll()).decode()

    mgr.finished.connect(done)
    mgr.get(QtNetwork.QNetworkRequest(QtCore.QUrl("http://example.invalid/api/ok")))

    for _ in range(50):
        qapp.processEvents()

        if got:
            break

    assert {"status": 200, "body": "hi there"} == got

    got.clear()
    mgr.get(QtNetwork.QNetworkRequest(QtCore.QUrl("http://example.invalid/other")))

    for _ in range(50):
        qapp.processEvents()

        if got:
            break

    assert 404 == got["status"]
    calls = control.stub_calls()["network"]
    assert [200, 404] == [c["status"] for c in calls]
    control.unstub()
