"""Keep PySide6 QML invocations bounded when the editor is recreated."""

import json
from pathlib import Path

import pytest

from qtpy_mcp.probe._qt import QT_BINDING
from tests.native_crash_support import run_native_case
from tests.qml_core_support import has_quick

pytestmark = [
    pytest.mark.qt,
    pytest.mark.skipif(QT_BINDING != "PySide6" or not has_quick(), reason="requires PySide6 Quick"),
]

SCRIPT = Path(__file__).resolve().parent / "fixtures" / "qml_soak_invokable_lifetime.py"


def test_qml_invoker_does_not_accumulate_python_calls_for_destroyed_editors() -> None:
    """QML invoker does not accumulate python calls for destroyed editors."""
    proc = run_native_case(SCRIPT, "invoke", require_return=True, timeout=25)
    warm, final = [json.loads(row) for row in proc.stdout.splitlines()]
    assert warm["destroyed"] == warm["cycle"] == 100
    assert final["destroyed"] == final["cycle"] == 400
    retained = final["slot_bytes"] - warm["slot_bytes"]
    # Allow tracing noise and native argument holders. The old dynamic lookup
    # alone retains more than 100 KiB across these 300 replacement editors.
    assert retained < 48 * 1024, f"QML invocation retained {retained} Python bytes after warmup"
