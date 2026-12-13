"""Check durable results and callback overlap when validation reenters the GUI loop."""

import json
from pathlib import Path

import pytest

from qtpy_mcp.probe._qt import QT_BINDING
from tests.native_crash_support import run_native_case
from tests.qml_core_support import has_quick

pytestmark = [
    pytest.mark.qt,
    pytest.mark.requires_socket,
    pytest.mark.skipif(QT_BINDING != "PySide6" or not has_quick(), reason="requires PySide6 Quick"),
]

SCRIPT = Path(__file__).resolve().parent / "fixtures" / "qml_soak_reentrant_save.py"


@pytest.mark.parametrize("dialog", ["qml", "nested"])
@pytest.mark.parametrize("decision", ["accept", "cancel"])
def test_second_save_during_validation(
    dialog: str, decision: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("QTPY_MCP_PROBE", raising=False)
    journal = tmp_path / "journal.jsonl"
    proc = run_native_case(SCRIPT, str(journal), dialog, decision, require_return=True, timeout=30)
    trace = [json.loads(line) for line in proc.stdout.splitlines()]
    phases = [event["phase"] for event in trace]
    finished = ["before_commit", "committed"] if decision == "accept" else ["cancelled"]
    assert phases == [
        "save_started",
        "validation_open",
        "duplicate_rejected",
        "response_entered",
        *finished,
        "save_finished",
    ]
    assert [event["depth"] for event in trace[1:4]] == [int(dialog == "nested")] * 3
    assert trace[-1]["revision"] == int(decision == "accept")
    if decision == "accept":
        rows = [json.loads(line) for line in journal.read_text(encoding="utf-8").splitlines()]
        assert rows == [{"document": "project-a", "revision": 1, "op": "save-a"}]
    else:
        assert not journal.exists()


def test_client_disconnect_after_durable_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("QTPY_MCP_PROBE", raising=False)
    journal = tmp_path / "journal.jsonl"
    proc = run_native_case(
        SCRIPT, str(journal), "qml", "disconnect", require_return=True, timeout=30
    )
    phases = [json.loads(line)["phase"] for line in proc.stdout.splitlines()]
    assert phases == [
        "save_started",
        "validation_open",
        "response_entered",
        "before_commit",
        "committed",
        "leave_after_commit",
        "save_finished",
    ]
    assert "dropped a reply for id 'stopped-after-commit': client disconnected" in proc.stderr
    rows = [json.loads(line) for line in journal.read_text(encoding="utf-8").splitlines()]
    assert rows == [{"document": "project-a", "revision": 1, "op": "save-a"}]
