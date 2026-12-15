r"""Start a Maya for development and print the ``QTPY_MCP_MAYA_REUSE`` value that selects it.

    QTPY_MCP_MAYA="C:\Program Files\Autodesk\Maya2027" python -m tests.maya.dev_launch <work dir>

Launching Maya takes minutes, so several test runs can share one: set the printed value in the
environment and run ``pytest tests/maya -m maya``. The suite never stops a reused Maya; stop it
with ``taskkill /PID <pid> /T /F`` when done.
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

from tests.maya.conftest import (
    ATTACH_TIMEOUT,
    clean_environment,
    maya_executable,
    window_titles,
)


def main(work: Path) -> None:
    (work / "registry").mkdir(parents=True, exist_ok=True)
    (work / "app").mkdir(exist_ok=True)
    with (work / "stdout.txt").open("wb") as out, (work / "stderr.txt").open("wb") as err:
        proc = subprocess.Popen(
            [str(maya_executable())],
            env=clean_environment(work / "registry", work / "app"),
            stdout=out,
            stderr=err,
        )
    deadline = time.monotonic() + ATTACH_TIMEOUT
    while time.monotonic() < deadline and not any("Maya" in t for t in window_titles(proc.pid)):
        time.sleep(1)
    print(f"{proc.pid}:{work / 'registry'}", flush=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
