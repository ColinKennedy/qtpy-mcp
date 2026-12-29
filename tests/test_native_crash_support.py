"""Verify the process supervisor's failure reporting without crashing Qt."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.native_crash_support import run_native_case


def test_native_case_rejects_a_fatal_diagnostic_with_zero_exit(tmp_path: Path) -> None:
    """A Windows fatal exception on stderr fails the case despite exit zero."""
    script = tmp_path / "fatal.py"
    script.write_text(
        'import sys\nprint("Windows fatal exception: access violation", file=sys.stderr)\n',
        encoding="utf-8",
    )

    with pytest.raises(AssertionError, match="Windows fatal exception"):
        run_native_case(script)


def _assert_timed_out(directory: Path, stderr: str) -> None:
    """Assert the case recorded the phase reached and the timeout."""
    assert "script_started" in stderr
    assert "Timeout" in stderr
    assert json.loads((directory / "result.json").read_text())["status"] == "timeout"


def test_native_case_preserves_last_phase_on_timeout(tmp_path: Path) -> None:
    """A hung script fails with its last output saved."""
    script = tmp_path / "hang.py"
    script.write_text(
        'import time\nprint("waiting for first frame", flush=True)\ntime.sleep(30)\n',
        encoding="utf-8",
    )

    with pytest.raises(pytest.fail.Exception, match="waiting for first frame"):
        run_native_case(script, timeout=2, artifact_root=tmp_path / "artifacts")

    directory = next((tmp_path / "artifacts").iterdir())
    assert "waiting for first frame" in (directory / "stdout.txt").read_text(encoding="utf-8")
    stderr = (directory / "stderr.txt").read_text(encoding="utf-8")
    _assert_timed_out(directory, stderr)


def _assert_manifest(manifest: dict[str, object], script: Path) -> None:
    """Assert the manifest names the script, Python and environment."""
    assert manifest["script"] == str(script.resolve())
    assert manifest["python"]
    assert "QT_QPA_PLATFORM" in manifest["environment"]


def test_native_case_retains_manifest_and_normal_return(tmp_path: Path) -> None:
    """A normal run keeps its manifest, output and return code."""
    script = tmp_path / "normal.py"
    script.write_text('print("done", flush=True)\n', encoding="utf-8")
    proc = run_native_case(script, artifact_root=tmp_path / "artifacts", require_return=True)
    assert proc.stdout.strip() == "done"
    directory = next((tmp_path / "artifacts").iterdir())
    manifest = json.loads((directory / "manifest.json").read_text())
    _assert_manifest(manifest, script)
    assert "script_returned" in (directory / "stderr.txt").read_text()
    assert json.loads((directory / "result.json").read_text())["returncode"] == 0


def test_required_normal_return_rejects_immediate_exit(tmp_path: Path) -> None:
    """With ``require_return``, exiting before the script returns fails."""
    script = tmp_path / "immediate.py"
    script.write_text("import os\nos._exit(0)\n", encoding="utf-8")

    with pytest.raises(AssertionError, match="script_started"):
        run_native_case(script, require_return=True)
