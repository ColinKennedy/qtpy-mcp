"""Compare project isolation and persisted edits across probe activity levels.

Set QTPY_MCP_PROJECT_SOAK_SECONDS=1800 for a 30-minute run per selected arm,
or QTPY_MCP_PROJECT_SOAK_CYCLES=100 for a fixed-size comparison.
Use QTPY_MCP_NATIVE_ARTIFACTS and pytest --basetemp to retain logs and journals.
"""

import json
import os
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

_DURATION = int(os.environ.get("QTPY_MCP_PROJECT_SOAK_SECONDS", "0"))
_CYCLES = int(os.environ.get("QTPY_MCP_PROJECT_SOAK_CYCLES", "4"))
_CHILD_TIMEOUT = max(_DURATION + 60, _CYCLES * 2)
SCRIPT = Path(__file__).resolve().parent / "fixtures" / "qml_soak_projects.py"


@pytest.mark.timeout(_CHILD_TIMEOUT + 60)
@pytest.mark.parametrize("mode", ["app", "idle", "read", "active"])
def test_project_workflow(mode: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("QTPY_MCP_PROBE", raising=False)
    journal = tmp_path / "project.jsonl"
    proc = run_native_case(
        SCRIPT,
        mode,
        str(journal),
        "--cycles",
        str(_CYCLES),
        "--seconds",
        str(_DURATION),
        require_return=True,
        timeout=_CHILD_TIMEOUT,
    )
    *cycles, complete = [json.loads(line) for line in proc.stdout.splitlines()]
    assert complete["kind"] == "complete" and complete["cycles"] == len(cycles)
    assert len(cycles) >= _CYCLES and complete["seconds"] >= _DURATION
    manifest, *journal_events = [
        json.loads(line) for line in journal.read_text(encoding="utf-8").splitlines()
    ]
    assert manifest["mode"] == mode

    expected = []
    revisions = {"projectA": 0, "projectB": 0}
    connected = dict.fromkeys(revisions, False)
    births = {"projectA": 1, "projectB": 1}
    for index, event in enumerate(cycles, 1):
        doc = "projectA" if index % 2 else "projectB"
        accept = (index - 1) % 4 < 2
        assert event["document"] == doc and event["accept"] == accept
        assert event["old_birth"] == births[doc]
        assert event["max_heartbeat_gap_ms"] > 0
        assert event["cycle_ms"] > 0
        if index <= 2 or index % 25 == 0:
            assert event["landmark"] == ("#59b6df" if doc == "projectA" else "#d68b56")
        else:
            assert event["landmark"] is None
        payload = {
            "document": doc,
            "key": "record-1",
            "value": f"draft-{index}-{doc}",
            "birth": births[doc],
            "edge": [] if connected[doc] else ["output-0", "input-1"],
        }
        expected.append({"kind": "attempt", "accept": accept, **payload})
        if accept:
            connected[doc] = not connected[doc]
            revisions[doc] += 1
            expected.append({"kind": "commit", "revision": revisions[doc], **payload})
        births[doc] += 1
        assert event["new_birth"] == births[doc]
    assert journal_events == expected
