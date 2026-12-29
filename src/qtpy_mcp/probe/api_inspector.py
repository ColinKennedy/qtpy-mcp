"""Signal connection auditor — enumerates signals and their connection state."""

from __future__ import annotations

import logging

from qtpy_mcp.probe._qt import QtCore
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.reply_types import SignalInfo, SignalsReply

_QObject = QtCore.QObject
_QMetaMethod = QtCore.QMetaMethod

logger = logging.getLogger(__name__)


def _is_connected(obj: QtCore.QObject, method: QtCore.QMetaMethod) -> bool | None:
    """Whether a signal has receivers, or None when the binding refuses to say.

    PyQt blocks the protected ``isSignalConnected`` for objects it did not create from Python
    (every Qt Quick item, for example).
    """
    try:
        return bool(obj.isSignalConnected(method))
    except RuntimeError:
        logger.debug("isSignalConnected is not accessible on %s", type(obj).__name__)

        return None


def _receiver_count_or_none(obj: QtCore.QObject, name: str, signature: str) -> int | None:
    """`_receiver_count`, or None when the binding blocks the protected ``receivers`` call."""
    try:
        return _receiver_count(obj, name, signature)
    except RuntimeError:
        logger.debug("receivers is not accessible on %s", type(obj).__name__)

        return None


def _receiver_count(obj: QtCore.QObject, name: str, signature: str) -> int:
    """Number of receivers of a signal. PySide takes the SIGNAL() string, PyQt a bound signal."""
    try:
        return int(obj.receivers(f"2{signature}"))  # SIGNAL() macro prefix
    except TypeError:
        if not hasattr(obj, name):
            return 0

        try:
            return int(obj.receivers(getattr(obj, name)))
        except TypeError:
            return 0


class ApiInspector:
    """Inspects signal connections on live QObjects."""

    def __init__(self, registry: RefRegistry) -> None:
        """Resolve refs through the given registry."""
        self._registry = registry

    def signals(self, ref: str) -> SignalsReply:
        """Enumerate all signals on a QObject and report connection state."""
        obj = self._registry.resolve_or_raise(ref)

        if not isinstance(obj, _QObject):
            raise ValueError(f"Ref {ref} ({type(obj).__name__}) is not a QObject")

        meta = obj.metaObject()
        result_signals: list[SignalInfo] = []

        for i in range(meta.methodCount()):
            method = meta.method(i)

            if method.methodType() != _QMetaMethod.MethodType.Signal:
                continue

            signature = bytes(method.methodSignature().data()).decode()
            name = bytes(method.name().data()).decode()

            connected = _is_connected(obj, method)
            receiver_count = _receiver_count_or_none(obj, name, signature)

            result_signals.append(
                {
                    "name": name,
                    "signature": signature,
                    "connected": connected,
                    "receiver_count": receiver_count,
                }
            )

        return {
            "class": type(obj).__name__,
            "object_name": obj.objectName(),
            "signals": result_signals,
        }
