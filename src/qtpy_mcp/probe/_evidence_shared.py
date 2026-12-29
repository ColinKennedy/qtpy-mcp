"""Shared helpers for the evidence/diagnostics modules (visual regression, trace folders).

Kept tiny and private (leading underscore, like ``_qt.py``) so :mod:`evidence` and
:mod:`trace` do not import each other's internals.
"""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

__all__ = ["evidence_root", "slugify"]


def evidence_root() -> Path:
    """Root directory for on-disk evidence (visual baselines, trace folders).

    Overridable with ``QTPY_MCP_EVIDENCE_DIR`` (e.g. to point at a CI artifacts
    directory, or to isolate a test run). Defaults to a subfolder of the system temp
    directory. Read fresh on every call — nothing caches this, so tests can set the
    environment variable per-test.
    """
    custom = os.environ.get("QTPY_MCP_EVIDENCE_DIR")

    if custom:
        return Path(custom)

    return Path(tempfile.gettempdir()) / "qtpy_mcp_evidence"


def slugify(name: str) -> str:
    """Filesystem-safe slug for a baseline/trace name."""
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", name).strip("_")

    return cleaned or "item"
