"""``invoke_slot``: call a slot, signal or ``Q_INVOKABLE`` method with JSON arguments.

The method is looked up in the object's Qt meta-object, which gives the declared parameter
types; the JSON arguments are converted to them (see :mod:`qtpy_mcp.probe._json`) before the
call. Only meta-object methods can be called, never an arbitrary Python attribute.

QML: this module only handles ``QObject`` refs. When the QML branches land, QML refs should
route to ``qt_qml_property(action="call")`` instead of growing a second call path here
(parity plan, workstream 2).
"""

from __future__ import annotations

from typing import TypedDict

from qtpy_mcp.probe._json import ArgumentError, JsonValue, coerce_arg, to_json
from qtpy_mcp.probe._qt import Q_ARG, QT_BINDING, QtCore, native, require_object_thread, scoped
from qtpy_mcp.reply_types import InvokeResult

_QMetaMethod = QtCore.QMetaMethod
_QMetaObject = QtCore.QMetaObject
QObject = QtCore.QObject


class _Candidate(TypedDict):
    method: QtCore.QMetaMethod
    types: list[str]
    return_type: str
    is_signal: bool


_MethodType = scoped(_QMetaMethod).MethodType


def _candidates(obj: object, method_name: str) -> tuple[list[_Candidate], list[int]]:
    """Meta-object methods called ``method_name``, and every arity that exists for it."""
    meta = obj.metaObject()  # type: ignore[attr-defined]
    constructor = _MethodType.Constructor
    signal = _MethodType.Signal
    found: list[_Candidate] = []
    arities: list[int] = []
    for index in range(meta.methodCount()):
        method = meta.method(index)
        if bytes(method.name()).decode() != method_name or method.methodType() == constructor:
            continue
        arities.append(int(method.parameterCount()))
        found.append(
            {
                "method": method,
                "types": [bytes(t).decode() for t in method.parameterTypes()],
                "return_type": str(method.typeName()) or "void",
                "is_signal": method.methodType() == signal,
            }
        )
    return found, arities


def invoke(obj: QObject, method_name: str, args: list[JsonValue] | None = None) -> InvokeResult:
    """Call ``method_name`` on ``obj`` with ``args`` converted to the declared types.

    Raises ``ValueError`` when no such meta-method exists, no overload takes this many
    arguments, or the arguments do not convert (the message lists what each overload wanted).
    """
    require_object_thread(obj, f"invoke {method_name!r}")
    arguments: list[JsonValue] = list(args or [])
    candidates, arities = _candidates(obj, method_name)
    if not candidates:
        raise ValueError(f"{type(obj).__name__} has no slot, signal or invokable {method_name!r}")
    matching = [c for c in candidates if len(c["types"]) == len(arguments)]
    if not matching:
        raise ValueError(
            f"{type(obj).__name__}.{method_name} takes {sorted(set(arities))} argument(s), "
            f"not {len(arguments)}"
        )

    failures: list[str] = []
    for candidate in matching:
        try:
            converted = [
                coerce_arg(value, type_name)
                for value, type_name in zip(arguments, candidate["types"], strict=True)
            ]
        except ArgumentError as exc:
            failures.append(f"{method_name}({', '.join(candidate['types'])}): {exc}")
            continue
        return _call(obj, method_name, converted, candidate)
    raise ValueError("arguments do not match any overload: " + "; ".join(failures))


def _call(
    obj: QObject, method_name: str, converted: list[object], candidate: _Candidate
) -> InvokeResult:
    # A dynamic QML method can shadow a Python member inherited from QQuickItem (for example
    # ``scale``). That member is unrelated to the overload selected from the meta-object.
    meta_dispatch = _shadows_python_member(obj, method_name, candidate)
    attribute = (
        getattr(obj, method_name) if hasattr(obj, method_name) and not meta_dispatch else None
    )
    value: object = None
    if candidate["is_signal"]:
        if attribute is None or not hasattr(attribute, "emit"):
            raise ValueError(f"{method_name!r} is a signal this binding cannot emit from Python")
        attribute.emit(*converted)
    elif meta_dispatch:
        value = _call_meta_method(obj, converted, candidate)
    elif callable(attribute):
        value = attribute(*converted)
    elif Q_ARG is not None:
        # Not reachable from Python (a pure Q_INVOKABLE): go through the meta-object. This
        # path cannot return a value.
        direct = scoped(QtCore.Qt).ConnectionType.DirectConnection
        qt_args = [Q_ARG(type(v), v) for v in converted]
        # The stubs only declare fixed-arity overloads; Q_ARG pairs are forwarded variadically.
        invoked = _QMetaObject.invokeMethod(  # type: ignore[call-overload]
            obj, method_name, direct, *qt_args
        )
        if invoked is False:
            raise ValueError(f"Qt could not invoke {method_name!r}")
    else:
        raise ValueError(f"{method_name!r} is not callable from Python in this binding")
    result, exact = to_json(value)
    return {
        "ok": True,
        "result": result,
        "result_type": candidate["return_type"],
        "lossy": not exact,
    }


def _static_method_count(obj: QObject) -> int:
    """Method count of the first compiled class above an object's dynamic (QML) meta-objects.

    Walks the live meta-object chain; ``type(obj).staticMetaObject`` can be a deleted wrapper.
    """
    meta = obj.metaObject()
    while "_QML" in meta.className():
        meta = meta.superClass()
    return int(meta.methodCount())


def _shadows_python_member(obj: QObject, method_name: str, candidate: _Candidate) -> bool:
    """True for a PySide6 dynamic (QML) method named like a callable Python class member."""
    if Q_ARG is None or candidate["is_signal"]:
        return False
    static_count = _static_method_count(obj)
    if candidate["method"].methodIndex() < static_count:
        return False
    return callable(getattr(type(obj), method_name, None))


def _call_meta_method(obj: QObject, converted: list[object], candidate: _Candidate) -> object:
    """Dispatch a dynamic PySide6 method with its declared Qt argument and return types."""
    method = candidate["method"]
    name = bytes(method.name()).decode()
    signature = bytes(method.methodSignature()).decode()
    # PySide6's value-returning holder overloads accept at most three arguments (PyQt takes
    # ten). Refuse longer collisions rather than calling the unrelated inherited member.
    if QT_BINDING == "PySide6" and len(converted) > 3:
        raise ValueError(
            f"PySide6 meta-object value dispatch supports at most 3 arguments: {signature}"
        )
    core = native("QtCore")
    direct = scoped(QtCore.Qt).ConnectionType.DirectConnection
    # Declared type names (not Python value types) keep QVariant versus QString, and double.
    qt_args = [
        core.Q_ARG(type_name, value)
        for type_name, value in zip(candidate["types"], converted, strict=True)
    ]
    if candidate["return_type"] == "void":
        invoked = core.QMetaObject.invokeMethod(obj, name, direct, *qt_args)
        if invoked is False:
            raise ValueError(f"Qt could not invoke {signature!r}")
        return None
    value = core.QMetaObject.invokeMethod(
        obj, name, direct, core.Q_RETURN_ARG(candidate["return_type"]), *qt_args
    )
    if candidate["return_type"] == "QVariant":
        qml = native("QtQml")
        if isinstance(value, qml.QJSValue):
            return value.toVariant()
    return value
