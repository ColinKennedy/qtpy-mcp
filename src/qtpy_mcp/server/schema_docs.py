"""Per-parameter descriptions for the tool list, taken from each tool's ``Args:`` block.

FastMCP puts the whole docstring into the tool description and leaves every property of the
input schema without a ``description``. Clients and schema-based graders read the property
descriptions, so :func:`split_args` moves the ``Args:`` block into them. The docstring stays
the single place where a parameter is documented.

Docstring format (Google style)::

    Summary line.

Args:
        ref: Widget ref from qt_snapshot.
        x, y: Several names may share one description.
        text: A description can continue
            on indented lines.

    Returns the thing.
"""

from __future__ import annotations

import inspect
import re
from collections.abc import Mapping

#: Descriptions for parameters that every tool has, used when a tool does not document them.
SHARED_PARAM_DOCS: Mapping[str, str] = {
    "instance": "Target app: id, pid, name or window-title words.",
}

_ENTRY = re.compile(r"^(?P<names>[A-Za-z_]\w*(?:\s*[,/]\s*[A-Za-z_]\w*)*):(?:\s+(?P<text>\S.*))?$")


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _entries(block: list[str]) -> dict[str, str]:
    """Parameter name -> description for the lines of one ``Args:`` block."""
    base = min(_indent(line) for line in block if line.strip())
    described: dict[str, list[str]] = {}
    current: list[str] | None = None

    for line in block:
        if not line.strip():
            continue

        match = _ENTRY.match(line.strip()) if _indent(line) == base else None

        if match:
            current = [match.group("text") or ""]

            for name in re.split(r"\s*[,/]\s*", match.group("names")):
                described[name] = current
        elif current is not None:  # colint: ignore[API-006]
            current.append(line.strip())

    return {name: " ".join(part for part in parts if part) for name, parts in described.items()}


def split_args(doc: str) -> tuple[str, dict[str, str]]:
    """``(description without the Args block, {parameter: description})`` for ``doc``."""
    lines = inspect.cleandoc(doc).splitlines()
    start = next((i for i, line in enumerate(lines) if line.strip() == "Args:"), None)

    if start is None:
        return "\n".join(lines), {}

    end = start + 1

    while end < len(lines) and (
        not lines[end].strip() or _indent(lines[end]) > _indent(lines[start])
    ):
        end += 1

    block = lines[start + 1 : end]

    if not any(line.strip() for line in block):
        return "\n".join(lines), {}

    rest = lines[:start] + lines[end:]

    return re.sub(r"\n{3,}", "\n\n", "\n".join(rest)).strip(), _entries(block)


def _param_descriptions(doc: str) -> dict[str, str]:
    """``{parameter: description}`` for ``doc``, including the shared ones it does not cover."""
    _, described = split_args(doc)

    return {**SHARED_PARAM_DOCS, **described}
