"""Re-emit the tail of a command's output as a GitHub error annotation.

Job logs are not always reachable (for example from sandboxed tooling), annotations are:
they are served by the check-runs API. Usage: annotate.py TITLE FILE
"""

from __future__ import annotations

import sys
from pathlib import Path


def _failure_lines(path: Path) -> str:
    """Read the log without its passing, skipped and blank lines."""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    # Annotations are size-limited (a few KB), so drop the noise and keep the failures.
    interesting = [
        ln for ln in lines if " PASSED" not in ln and " SKIPPED" not in ln and ln.strip()
    ]

    return "\n".join(interesting)


def _annotation_body(path: Path) -> str:
    """Trim the log to its failures and escape it for a workflow command."""
    text = _failure_lines(path)

    if len(text) > 3500:
        text = text[:1200] + "\n...\n" + text[-2300:]

    return text.replace("%", "%25").replace("\r", "").replace("\n", "%0A")


def main() -> None:
    """Emit the failing part of a log as a GitHub error annotation."""
    title, path = sys.argv[1], Path(sys.argv[2])
    body = _annotation_body(path)
    print(f"::error title={title}::{body}")  # noqa: T201


if __name__ == "__main__":
    main()
