"""Verify the process supervisor's failure reporting without crashing Qt."""

from pathlib import Path

import pytest

from tests.native_crash_support import run_native_case


def test_native_case_rejects_a_fatal_diagnostic_with_zero_exit(tmp_path: Path) -> None:
    script = tmp_path / "fatal.py"
    script.write_text(
        'import sys\nprint("Windows fatal exception: access violation", file=sys.stderr)\n',
        encoding="utf-8",
    )
    with pytest.raises(AssertionError, match="Windows fatal exception"):
        run_native_case(script)


def test_native_case_preserves_last_phase_on_timeout(tmp_path: Path) -> None:
    script = tmp_path / "hang.py"
    script.write_text(
        'import time\nprint("waiting for first frame", flush=True)\ntime.sleep(30)\n',
        encoding="utf-8",
    )
    with pytest.raises(pytest.fail.Exception, match="waiting for first frame"):
        run_native_case(script, timeout=2)
