"""Optional audit log of what the MCP server did, with secrets redacted.

Set ``QTPY_MCP_AUDIT_LOG=<path>`` to append one JSON object per line for every probe call
the server makes (method and redacted parameters, never results) and every attach attempt.
The file is created readable by its owner only (POSIX; on Windows it inherits the folder's
permissions). Nothing is logged when the variable is
unset. Standard library only.

Redaction: parameter values under keys that look like credentials are replaced by
``[REDACTED]``; typed or pasted text is reduced to its length; long strings are truncated.
Calls made straight through :mod:`qtpy_mcp.client` bypass the MCP server and are not logged.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from qtpy_mcp.json_types import JSON

if TYPE_CHECKING:
    from qtpy_mcp.json_types import JsonObject

__all__ = ["ENV_AUDIT_LOG", "REDACTED", "JsonValue", "audit_path", "record", "redact_params"]

ENV_AUDIT_LOG = "QTPY_MCP_AUDIT_LOG"
REDACTED = "[REDACTED]"
_MAX_STRING = 200
_MAX_DEPTH = 6

logger = logging.getLogger(__name__)

JsonValue = JSON

_SECRET_KEY = re.compile(
    r"token|password|passwd|passphrase|secret|credential|authorization|api[_-]?key", re.I
)
# Parameters that carry text typed or pasted into the app, per probe method.
_TEXT_PARAMS: dict[str, frozenset[str]] = {
    "type_text": frozenset({"text"}),
    "set_property": frozenset({"value"}),
    "set_value": frozenset({"value"}),
    "keys": frozenset({"text"}),
    "dialog": frozenset({"value"}),
    "clipboard": frozenset({"text", "value"}),
}

_lock = threading.Lock()
_warned = False


def audit_path() -> Path | None:
    """The configured audit log path, or ``None`` when auditing is off."""
    value = os.environ.get(ENV_AUDIT_LOG, "").strip()

    return Path(value) if value else None


def _clean(value: object, depth: int = 0) -> JsonValue:
    if depth > _MAX_DEPTH:
        return "[...]"

    if value is None or isinstance(value, bool | int | float):
        return value

    if isinstance(value, str):
        return (
            value if len(value) <= _MAX_STRING else f"{value[:_MAX_STRING]}...[{len(value)} chars]"
        )

    if isinstance(value, dict):
        return {
            str(k): REDACTED if _SECRET_KEY.search(str(k)) else _clean(v, depth + 1)
            for k, v in value.items()
        }

    if isinstance(value, list | tuple):
        return [_clean(v, depth + 1) for v in value]

    return f"<{type(value).__name__}>"


def _redact_entries(params: Mapping[str, object], text_keys: frozenset[str]) -> JsonObject:
    """Copy the parameters with secrets and private text masked."""
    out: dict[str, JsonValue] = {}

    for key, value in params.items():
        if _SECRET_KEY.search(key):
            out[key] = REDACTED
        elif key in text_keys and isinstance(value, str):
            out[key] = f"[{len(value)} chars]"
        else:
            out[key] = _clean(value)

    return out


def redact_params(method: str, params: Mapping[str, object]) -> dict[str, JsonValue]:
    """A log-safe copy of ``params`` for probe ``method``."""
    text_keys = _TEXT_PARAMS.get(method, frozenset())

    return _redact_entries(params, text_keys)


def record(event: str, **fields: JsonValue) -> None:
    """Append one event to the audit log (no-op when ``QTPY_MCP_AUDIT_LOG`` is unset)."""
    global _warned
    path = audit_path()

    if path is None:
        return

    entry: dict[str, JsonValue] = {"ts": round(time.time(), 3), "pid": os.getpid(), "event": event}
    entry.update(fields)
    line = json.dumps(entry, ensure_ascii=False) + "\n"

    try:
        with _lock:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)

            with os.fdopen(fd, "a", encoding="utf-8") as fh:
                fh.write(line)
    except OSError as exc:
        if not _warned:
            _warned = True
            logger.warning("cannot write audit log '%s': '%s'", path, exc)
