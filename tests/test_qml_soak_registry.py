"""Verify the short PySide6 registry soak and recovery after a full snapshot."""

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

SCRIPT = Path(__file__).resolve().parent / "fixtures" / "qml_soak_registry.py"


@pytest.mark.parametrize("mode", ["app", "fixed", "idle", "find", "rooted", "full"])
def test_quick_registry_after_editor_replacement(mode: str) -> None:
    """Quick registry after editor replacement."""
    proc = run_native_case(SCRIPT, mode, "--cycles", "4", require_return=True)
    _, *cycles, cleared = [json.loads(line) for line in proc.stdout.splitlines()]
    assert len(cycles) == 4
    assert cycles[-1]["births"] - cycles[-1]["deaths"] == 100
    assert cycles[-1]["deaths"] == (0 if mode == "fixed" else 400)

    if mode == "app":
        assert cleared["phase"] == "final"
        assert cleared["deaths"] == 400

        return

    assert all(sample["refs"] == sample["reverse"] for sample in cycles)

    if mode != "idle":
        assert cycles[0]["held"] >= 100

    if mode in ("fixed", "idle", "full"):
        assert cycles[-1]["held"] == cycles[0]["held"]

    if mode in ("find", "rooted"):
        # Allow a few host wrappers while ruling out retention of even one old editor.
        assert max(sample["held"] for sample in cycles) < cycles[0]["held"] + 100

    assert cleared["phase"] == "after_clear"
    assert cleared["generation"] == cycles[-1]["generation"] + 1
    assert cleared["held"] == 0
    assert cleared["refs"] >= 100
