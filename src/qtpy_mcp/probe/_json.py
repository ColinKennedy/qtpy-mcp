"""JSON-typed values in and out of Qt: argument coercion and result conversion.

``qt_invoke_slot`` receives JSON arguments and must hand a slot the types it declared
(``int``, ``double``, ``QString``, ``QStringList``, ``QVariantList`` ...). Results travel the
other way, so :func:`to_json` turns whatever a slot or snippet returned into JSON, falling
back to ``repr`` (and saying so) for objects JSON cannot express.
"""

from __future__ import annotations

import logging
import math
from typing import TypeAlias

from qtpy_mcp.json_types import JSON

JsonValue: TypeAlias = JSON

logger = logging.getLogger(__name__)

_MAX_DEPTH = 8
_MAX_ITEMS = 10_000
#: One ``to_json`` call stops after this many values (containers and leaves together), however
#: the items nest: ten thousand items per level, eight levels deep, is otherwise 10**32 values.
_MAX_NODES = 100_000
#: ... and after this many characters of string content in total.
_MAX_TOTAL_CHARS = 2_000_000
#: One string longer than this is cut (``get_text`` and ``clipboard`` use the same limit).
_MAX_TEXT_CHARS = 1_000_000
_TRUNCATED = "<truncated: output budget exceeded>"

_INT_TYPES = frozenset(
    {
        "int",
        "uint",
        "unsigned int",
        "short",
        "ushort",
        "unsigned short",
        "long",
        "ulong",
        "unsigned long",
        "qlonglong",
        "qulonglong",
        "long long",
        "unsigned long long",
        "qint8",
        "qint16",
        "qint32",
        "qint64",
        "quint8",
        "quint16",
        "quint32",
        "quint64",
    }
)
_FLOAT_TYPES = frozenset({"double", "float", "qreal"})
_STRING_TYPES = frozenset({"QString", "QByteArray"})


class ArgumentError(ValueError):
    """A JSON argument cannot be converted to the declared parameter type."""


class _Budget:
    """What one :func:`to_json` call may still produce."""

    def __init__(self) -> None:
        self.nodes = _MAX_NODES
        self.chars = _MAX_TOTAL_CHARS


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def coerce_arg(value: JsonValue, type_name: str) -> object:
    """Convert a JSON value to the Python value for a Qt parameter type name.

    Strict on purpose: a string is never silently turned into a number, and ``true`` is not
    accepted for an ``int``. Raises :class:`ArgumentError` with the expected type.
    """
    if type_name == "bool":
        if isinstance(value, bool):
            return value
    elif type_name in _INT_TYPES:
        if isinstance(value, int) and not isinstance(value, bool):
            return value

        if isinstance(value, float) and value.is_integer():
            return int(value)
    elif type_name in _FLOAT_TYPES:
        if _is_number(value):
            return float(value)  # type: ignore[arg-type]
    elif type_name in _STRING_TYPES:
        if isinstance(value, str):
            return value
    elif type_name == "QStringList":
        if isinstance(value, list) and all(isinstance(item, str) for item in value):
            return list(value)
    elif type_name == "QVariantList":
        if isinstance(value, list):
            return list(value)
    elif type_name == "QVariantMap":
        if isinstance(value, dict):
            return dict(value)
    elif type_name == "QVariant":
        return value
    else:
        raise ArgumentError(
            f"parameter type {type_name!r} cannot be given as JSON "
            "(supported: bool, integers, double/float, QString, QStringList, QVariantList, "
            "QVariantMap, QVariant)"
        )

    raise ArgumentError(f"expected {type_name}, got {type(value).__name__}: {value!r}")


def safe_repr(value: object) -> str:
    """``repr(value)``, or a note saying why it failed.

    A ``__repr__`` (a Python subclass, or an evaluated snippet's object) can raise, and
    ``SystemExit`` and its kin are not ``Exception`` subclasses: left alone they would leave
    the RPC boundary and end the host application.
    """
    try:
        return repr(value)
    except (Exception, SystemExit, KeyboardInterrupt, GeneratorExit) as exc:
        logger.warning("repr() of a '%s' raised '%s'", type(value).__name__, type(exc).__name__)

        return f"<{type(value).__name__}: repr() raised {type(exc).__name__}: {exc}>"


def limit_text(text: str, limit: int = _MAX_TEXT_CHARS) -> tuple[str, bool]:
    """``(text, truncated)``: ``text`` cut to ``limit`` characters, with a marker when it was."""
    if len(text) <= limit:
        return text, False

    return f"{text[:limit]}\n<truncated: {len(text) - limit} more characters>", True


def to_json(
    value: object, _depth: int = 0, _budget: _Budget | None = None
) -> tuple[JsonValue, bool]:
    """``(json_value, exact)``. ``exact`` is False when something was replaced by its ``repr``.

    Non-finite floats, unknown objects, over-deep nesting, oversized containers and anything
    past the call's total size budget are replaced by a string or cut short; the rest converts
    one to one (tuples and sets become lists).
    """
    budget = _budget or _Budget()
    budget.nodes -= 1

    if budget.nodes < 0 or budget.chars <= 0:
        return _TRUNCATED, False

    if isinstance(value, str):
        budget.chars -= len(value)

        if len(value) > _MAX_TEXT_CHARS:
            return limit_text(value)[0], False

        return value, True

    if value is None or isinstance(value, (bool, int)):
        return value, True

    if isinstance(value, float):
        if math.isfinite(value):
            return value, True

        return safe_repr(value), False

    if _depth >= _MAX_DEPTH:
        return safe_repr(value), False

    if isinstance(value, (list, tuple, set, frozenset)):
        items = list(value)
        exact = len(items) <= _MAX_ITEMS
        out: list[JsonValue] = []

        for item in items[:_MAX_ITEMS]:
            converted, item_exact = to_json(item, _depth + 1, budget)
            out.append(converted)
            exact = exact and item_exact

        return out, exact

    if isinstance(value, dict):
        exact = len(value) <= _MAX_ITEMS
        mapping: dict[str, JsonValue] = {}

        for key, item in list(value.items())[:_MAX_ITEMS]:
            converted, item_exact = to_json(item, _depth + 1, budget)
            mapping[key if isinstance(key, str) else safe_repr(key)] = converted
            exact = exact and item_exact and isinstance(key, str)

        return mapping, exact

    return safe_repr(value), False
