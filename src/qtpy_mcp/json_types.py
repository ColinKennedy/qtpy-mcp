"""Shared type aliases for data that crosses the probe's JSON-RPC wire.

``JSON`` is the recursive type of any JSON value. ``JsonObject`` is an open mapping with
dynamic keys. Do not use these recursive aliases in the parameters of an ``@qt_tool`` function:
FastMCP turns those annotations into the published input schema and a recursive alias becomes
recursive ``$ref``/``$defs`` some MCP clients cannot read. Use ``object`` there instead.
"""

from __future__ import annotations

import inspect
import logging
import math
import re
from collections.abc import Mapping, Sequence
from typing import TypeAlias, TypeVar

from qtpy_mcp.untyped import AnyCallable, Factory

JSON: TypeAlias = "str | int | float | bool | Sequence[JSON] | Mapping[str, JSON] | None"
JsonObject: TypeAlias = "dict[str, JSON]"
JsonList: TypeAlias = "list[JSON]"

logger = logging.getLogger(__name__)

_R = TypeVar("_R")


_MAX_INT = 2**31 - 1  # the largest C ``int``: what Qt setters and counts take
_MAX_QVARIANT_INT = 2**63 - 1
_ANY_VALUE_NAMES = frozenset({"object", "JSON", "JsonValue"})
_MAX_FLOAT = 2**53  # beyond this a JSON number is no longer exact
_NUMBER_NAMES = frozenset({"int", "float"})
_SEQUENCE_PATTERN = re.compile(r"^(?:list|Sequence)\[(.+)\]$")
_TUPLE_PATTERN = re.compile(r"^tuple\[(.+)\]$")
_DICT_PATTERN = re.compile(r"^(?:dict|Mapping)\[(.+)\]$")


def call_with_params(func: Factory[_R], params: Mapping[str, JSON]) -> _R:
    """Call ``func`` with the keyword arguments of a JSON-RPC request.

    The wire format is dynamic, so the keys cannot be checked statically; this is the single
    place that unpacks them. Before the call the arguments are checked against ``func``'s
    signature: an unknown or missing parameter, a number that is NaN, infinite or too large for a
    C ``int``, or a value of the wrong type for a number, string or list-of-numbers parameter
    raises a ``ValueError`` that names the parameter (instead of a ``TypeError`` or
    ``OverflowError`` from deep inside Qt).
    """
    return func(**_checked_params(func, params))


def _split_before_last(separator: str, text: str) -> tuple[list[str], int]:
    """Split at unbracketed separators, leaving the last part for the caller."""
    parts: list[str] = []
    depth = 0
    start = 0

    for index, char in enumerate(text):
        if char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
        elif char == separator and depth == 0:
            parts.append(text[start:index].strip())
            start = index + 1

    return parts, start


def _split_top_level(text: str, separator: str) -> list[str]:
    """``text`` split on ``separator`` outside of any brackets, parts stripped."""
    parts, start = _split_before_last(separator, text)

    parts.append(text[start:].strip())

    return parts


def _require_finite_number(value: object, where: str, whole: bool) -> None:
    """Reject values that are not finite numbers within range."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{where} must be a number, got {value!r}")

    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"{where} must be a finite number, got {value}")

    if abs(value) > (_MAX_INT if whole else _MAX_FLOAT):
        limit = _MAX_INT if whole else _MAX_FLOAT

        raise ValueError(f"{where} is out of range (at most {limit}), got {value}")


def _checked_number(where: str, value: object, *, whole: bool) -> object:
    _require_finite_number(value, where, whole)

    if whole and isinstance(value, float):
        if not value.is_integer():
            raise ValueError(f"{where} must be a whole number, got {value}")

        return int(value)

    return value


def _checked_value(where: str, annotation: str, value: object) -> object:
    """``value`` checked against the string ``annotation`` where it is a simple JSON shape.

    Understood: ``int``, ``float``, ``str``, ``None``, ``X | Y``, ``list[X]``, ``Sequence[X]``,
    ``tuple[X, ...]`` and ``dict[str, X]`` built from those. Anything else (a class, ``object``,
    a ``Literal``) is passed through for the method itself to judge.
    """
    options = _split_top_level(annotation, "|")

    if "None" in options:
        if value is None:
            return value

        options = [option for option in options if option != "None"]
    elif value is None and all(_is_simple(option) for option in options):
        raise ValueError(f"{where} must not be null")

    if len(options) != 1:
        if set(options) <= _NUMBER_NAMES:
            return _checked_number(where, value, whole="float" not in options)

        shapes = [_shape_of(option) for option in options]

        if None in shapes:
            return value  # a class or Literal among the options: the method judges it

        matching = [o for o, shape in zip(options, shapes, strict=True) if _is_shape(shape, value)]

        if not matching:
            raise ValueError(f"{where} must be {' or '.join(options)}, got {value!r}")

        option = matching[0]

        return _checked_value(where, option, value)

    option = options[0]

    if option in _NUMBER_NAMES:
        return _checked_number(where, value, whole=option == "int")

    if option == "str":
        if not isinstance(value, str):
            raise ValueError(f"{where} must be a string, got {value!r}")

        return value

    if _SEQUENCE_PATTERN.match(option) or _TUPLE_PATTERN.match(option):
        return _checked_sequence(where, option, value)

    if option in _ANY_VALUE_NAMES:
        return _checked_any(where, value)

    if option == "JsonList":
        return _checked_sequence(where, "list[object]", value)

    if option == "JsonObject" and not isinstance(value, dict):
        raise ValueError(f"{where} must be an object, got {value!r}")

    match = _DICT_PATTERN.match(option)

    if match:
        if not isinstance(value, dict):
            raise ValueError(f"{where} must be an object, got {value!r}")

        element = _split_top_level(match.group(1), ",")[-1]

        return {
            str(key): _checked_value(f"{where}[{key!r}]", element, item)
            for key, item in value.items()
        }

    return value


def _checked_any(where: str, value: object) -> object:
    """``value`` of an unconstrained annotation, refused when a number could not reach Qt.

    Qt stores an integer in at most 64 bits; a bigger one raised ``OverflowError`` in the binding.
    """
    pending = [value]

    while pending:
        current = pending.pop()

        if isinstance(current, bool):
            continue

        if isinstance(current, int) and abs(current) > _MAX_QVARIANT_INT:
            raise ValueError(f"{where} holds an integer too large for Qt: {current}")

        if isinstance(current, Mapping):
            pending.extend(current.values())
        elif isinstance(current, (list, tuple)):
            pending.extend(current)

    return value


def _shape_of(option: str) -> str | None:
    """``number``, ``str``, ``list`` or ``dict`` for a simple annotation; None for anything else."""
    if option in _NUMBER_NAMES:
        return "number"

    if option == "str":
        return "str"

    if _SEQUENCE_PATTERN.match(option) or _TUPLE_PATTERN.match(option) or option == "JsonList":
        return "list"

    if _DICT_PATTERN.match(option) or option == "JsonObject":
        return "dict"

    return None


def _is_shape(shape: str | None, value: object) -> bool:
    if shape == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)

    if shape == "str":
        return isinstance(value, str)

    if shape == "list":
        return isinstance(value, Sequence) and not isinstance(value, (str, Mapping))

    return isinstance(value, dict)


def _is_simple(option: str) -> bool:
    return option in _NUMBER_NAMES or option == "str" or _SEQUENCE_PATTERN.match(option) is not None


def _sequence_elements(option: str) -> list[str]:
    """Return the element type names of a sequence or tuple annotation."""
    match = _SEQUENCE_PATTERN.match(option) or _TUPLE_PATTERN.match(option)
    inner = match.group(1) if match else ""

    return [part for part in _split_top_level(inner, ",") if part != "..."]


def _checked_sequence(where: str, option: str, value: object) -> object:
    if isinstance(value, (str, Mapping)) or not isinstance(value, Sequence):
        raise ValueError(f"{where} must be a list, got {value!r}")

    elements = _sequence_elements(option)

    return [
        _checked_value(f"{where}[{index}]", elements[min(index, len(elements) - 1)], item)
        for index, item in enumerate(value)
    ]


def _checked_param(func_name: str, name: str, annotation: object, value: object) -> object:
    if not isinstance(annotation, str):
        return value

    return _checked_value(f"{func_name}: {name}", annotation, value)


def _checked_params(func: AnyCallable, params: Mapping[str, JSON]) -> dict[str, JSON]:
    """``params`` validated against ``func``'s signature (see :func:`call_with_params`)."""
    func_name = getattr(func, "__name__", "call")

    try:
        signature = inspect.signature(func)
    except (TypeError, ValueError):
        logger.debug("no signature for %r; its parameters are passed unchecked", func)

        return dict(params)

    parameters = signature.parameters
    takes_any = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in parameters.values())
    checked: dict[str, JSON] = {}

    for name, value in params.items():
        parameter = parameters.get(name)

        if parameter is None:
            if not takes_any:
                accepted = ", ".join(sorted(parameters))

                raise ValueError(f"{func_name}: unknown parameter {name!r} (accepted: {accepted})")

            checked[name] = value

            continue

        # The checked value is a JSON number or list of numbers, still JSON.
        checked[name] = _checked_param(func_name, name, parameter.annotation, value)  # type: ignore[assignment]

    missing = [
        name
        for name, p in parameters.items()
        if p.default is inspect.Parameter.empty
        and p.kind in (p.POSITIONAL_OR_KEYWORD, p.KEYWORD_ONLY)
        and name not in checked
    ]

    if missing:
        raise ValueError(f"{func_name}: missing required parameter(s) {', '.join(missing)}")

    return checked


def as_shape(shape: Factory[_R], value: object, what: str) -> _R:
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
        try:
            return int(value)
        except (ValueError, OverflowError) as exc:
            raise ValueError(f"Expected a whole number, got {value!r}") from exc

    raise TypeError(f"Expected a number, got {type(value).__name__}: {value!r}")


def as_float(value: object, default: float = 0.0) -> float:
    """``value`` as a float for a Qt property read as ``object``; anything else is ``default``."""
    if isinstance(value, (bool, int, float)):
        return float(value)

    return default


def to_float(value: object) -> float:
    """``value`` (a Qt property read as ``object``) as a float; non-numbers raise ``TypeError``.

    A string or number that cannot be converted raises ``ValueError`` saying so.
    """
    if isinstance(value, (int, float, str)):
        try:
            return float(value)
        except (ValueError, OverflowError) as exc:
            raise ValueError(f"Expected a number, got {value!r}") from exc

    raise TypeError(f"Expected a number, got {type(value).__name__}: {value!r}")


def to_qt_int(value: object, name: str = "value") -> int:
    """``value`` as a whole number that fits a C ``int`` (what Qt setters take), else ValueError."""
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number, got {value}")

    number = to_int(value)

    if abs(number) > _MAX_INT:
        raise ValueError(f"{name} is out of range (at most {_MAX_INT}), got {number}")

    return number


def to_qt_float(value: object, name: str = "value") -> float:
    """``value`` as a finite float of sane size (what Qt setters take), else ValueError."""
    number = to_float(value)

    if not math.isfinite(number) or abs(number) > _MAX_FLOAT:
        raise ValueError(f"{name} must be a finite number up to {_MAX_FLOAT}, got {value!r}")

    return number


def json_int(value: JSON) -> int:
    """``value`` as an int; numbers and numeric strings are accepted, anything else raises."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError(f"Expected a number, got {value!r}")

    try:
        return int(value)
    except (ValueError, OverflowError) as exc:
        raise ValueError(f"Expected a finite whole number, got {value!r}") from exc


def _json_float(value: JSON) -> float:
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


# Typed accessor: reading the key and checking its type is the whole job.
def opt_str(mapping: Mapping[str, JSON], key: str) -> str | None:  # colint: ignore[API-002]
    """``mapping[key]`` as a string, or ``None`` when it is absent or ``null``."""
    value = mapping.get(key)

    return None if value is None else str(value)


# Typed accessor: reading the key and checking its type is the whole job.
def opt_int(mapping: Mapping[str, JSON], key: str) -> int | None:  # colint: ignore[API-002]
    """``mapping[key]`` as an int, or ``None`` when it is absent or ``null``."""
    value = mapping.get(key)

    return None if value is None else json_int(value)


# Typed accessor: reading the key and checking its type is the whole job.
def opt_int_list(  # colint: ignore[API-002]
    mapping: Mapping[str, JSON], key: str
) -> list[int] | None:
    """``mapping[key]`` as a list of ints, or ``None`` when it is absent or ``null``."""
    value = mapping.get(key)

    if value is None:
        return None

    if isinstance(value, (str, Mapping)) or not isinstance(value, Sequence):
        raise ValueError(f"Expected a list of numbers for {key!r}, got {value!r}")

    return [json_int(item) for item in value]


# Typed accessor: reading the key and checking its type is the whole job.
def opt_float_list(  # colint: ignore[API-002]
    mapping: Mapping[str, JSON], key: str
) -> list[float] | None:
    """``mapping[key]`` as a list of numbers, or ``None`` when it is absent or ``null``."""
    value = mapping.get(key)

    if value is None:
        return None

    if isinstance(value, (str, Mapping)) or not isinstance(value, Sequence):
        raise ValueError(f"Expected a list of numbers for {key!r}, got {value!r}")

    return [_json_float(item) for item in value]


# Typed accessor: reading the key and checking its type is the whole job.
def opt_tab(mapping: Mapping[str, JSON], key: str) -> int | str | None:  # colint: ignore[API-002]
    """``mapping[key]`` as a tab index or title fragment, or ``None`` when absent."""
    value = mapping.get(key)

    if value is None or isinstance(value, str):
        return value

    return json_int(value)
