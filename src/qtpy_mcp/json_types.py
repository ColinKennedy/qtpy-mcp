"""Shared type aliases for data that crosses the probe's JSON-RPC wire.

``JSON`` is the recursive type of any JSON value. ``JsonObject`` is an open mapping with
dynamic keys. Do not use these recursive aliases in the parameters of an ``@qt_tool`` function:
FastMCP turns those annotations into the published input schema and a recursive alias becomes
recursive ``$ref``/``$defs`` some MCP clients cannot read. Use ``object`` there instead.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import TypeAlias, TypeVar

JSON: TypeAlias = "str | int | float | bool | Sequence[JSON] | Mapping[str, JSON] | None"
JsonObject: TypeAlias = "dict[str, JSON]"
JsonList: TypeAlias = "list[JSON]"

_R = TypeVar("_R")


def call_with_params(func: Callable[..., _R], params: Mapping[str, JSON]) -> _R:
    """Call ``func`` with the keyword arguments of a JSON-RPC request.

    The wire format is dynamic, so the keys cannot be checked statically; this is the single
    place that unpacks them. A wrong key or value type surfaces as a ``TypeError`` from ``func``.
    """
    return func(**params)


def as_shape(shape: Callable[..., _R], value: object, what: str) -> _R:
    """``value`` (a decoded reply) as the ``TypedDict`` ``shape``, after checking its keys.

    Passing the class itself as ``shape`` makes the result typed as that ``TypedDict``. Only the
    top level is checked: it must be an object holding every required key. Values are trusted to
    be what the probe sends; a probe from a different version fails here instead of later.
    """
    if not isinstance(value, dict):
        raise TypeError(f"{what} returned {type(value).__name__}, expected an object")
    required = shape.__required_keys__ if hasattr(shape, "__required_keys__") else ()
    missing = sorted(key for key in required if key not in value)
    if missing:
        raise TypeError(f"{what} reply is missing {missing}")
    return shape(**value)


def as_int(value: object, default: int = 0) -> int:
    """``value`` as an int for a Qt property read as ``object``; anything else is ``default``."""
    if isinstance(value, (bool, int, float)):
        return int(value)
    return default


def to_int(value: object) -> int:
    """``value`` (a Qt property read as ``object``) as an int; non-numbers raise ``TypeError``."""
    if isinstance(value, (int, float, str)):
        return int(value)
    raise TypeError(f"Expected a number, got {type(value).__name__}: {value!r}")


def as_float(value: object, default: float = 0.0) -> float:
    """``value`` as a float for a Qt property read as ``object``; anything else is ``default``."""
    if isinstance(value, (bool, int, float)):
        return float(value)
    return default


def to_float(value: object) -> float:
    """``value`` (a Qt property read as ``object``) as a float; non-numbers raise ``TypeError``."""
    if isinstance(value, (int, float, str)):
        return float(value)
    raise TypeError(f"Expected a number, got {type(value).__name__}: {value!r}")


def json_int(value: JSON) -> int:
    """``value`` as an int; numbers and numeric strings are accepted, anything else raises."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError(f"Expected a number, got {value!r}")
    return int(value)


def json_float(value: JSON) -> float:
    """``value`` as a float; numbers and numeric strings are accepted, anything else raises."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError(f"Expected a number, got {value!r}")
    return float(value)


def as_json_object(value: object) -> JsonObject:
    """``value`` as a JSON object (``as_json``), or ``TypeError`` when it is another JSON type."""
    result = as_json(value)
    if not isinstance(result, dict):
        raise TypeError(f"Expected a JSON object, got {type(value).__name__}")
    return result


def as_json(value: object) -> JSON:
    """``value`` (a result a probe method returned) as JSON, recursively.

    Dicts, lists and tuples are walked; scalars pass through. Anything else raises ``TypeError``
    because it could not be sent over the wire anyway.
    """
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Mapping):
        return {str(key): as_json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [as_json(item) for item in value]
    raise TypeError(f"Not JSON-serialisable: {type(value).__name__}: {value!r}")


def opt_str(mapping: Mapping[str, JSON], key: str) -> str | None:
    """``mapping[key]`` as a string, or ``None`` when it is absent or ``null``."""
    value = mapping.get(key)
    return None if value is None else str(value)


def opt_int(mapping: Mapping[str, JSON], key: str) -> int | None:
    """``mapping[key]`` as an int, or ``None`` when it is absent or ``null``."""
    value = mapping.get(key)
    return None if value is None else json_int(value)


def opt_int_list(mapping: Mapping[str, JSON], key: str) -> list[int] | None:
    """``mapping[key]`` as a list of ints, or ``None`` when it is absent or ``null``."""
    value = mapping.get(key)
    if value is None:
        return None
    if isinstance(value, (str, Mapping)) or not isinstance(value, Sequence):
        raise ValueError(f"Expected a list of numbers for {key!r}, got {value!r}")
    return [json_int(item) for item in value]


def opt_float_list(mapping: Mapping[str, JSON], key: str) -> list[float] | None:
    """``mapping[key]`` as a list of numbers, or ``None`` when it is absent or ``null``."""
    value = mapping.get(key)
    if value is None:
        return None
    if isinstance(value, (str, Mapping)) or not isinstance(value, Sequence):
        raise ValueError(f"Expected a list of numbers for {key!r}, got {value!r}")
    return [json_float(item) for item in value]


def opt_tab(mapping: Mapping[str, JSON], key: str) -> int | str | None:
    """``mapping[key]`` as a tab index or title fragment, or ``None`` when absent."""
    value = mapping.get(key)
    if value is None or isinstance(value, str):
        return value
    return json_int(value)


def req_str(mapping: Mapping[str, JSON], key: str) -> str:
    """``mapping[key]`` as a string; a missing key or another type raises ``ValueError``."""
    value = mapping.get(key)
    if not isinstance(value, str):
        raise ValueError(f"Expected {key!r} to be a string, got {value!r}")
    return value


def req_int(mapping: Mapping[str, JSON], key: str) -> int:
    """``mapping[key]`` as an int; a missing key or a non-number raises ``ValueError``."""
    if key not in mapping:
        raise ValueError(f"Missing {key!r}")
    return json_int(mapping[key])
