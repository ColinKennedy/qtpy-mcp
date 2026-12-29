"""``eval``: run Python inside the app, on the GUI thread. This is code execution.

Anything that can call this method can do whatever the application's user can do: read
files, start processes, open network connections. It is therefore off unless **both**

* the server exposes the ``eval`` capability group (``--capabilities +eval``), and
* the probe's own environment has ``QTPY_MCP_ALLOW_EVAL=1``.

The second switch lives in the app's process, so a changed MCP server configuration alone
cannot turn evaluation on. It is read on every call.

Limits: a timeout (the code is interrupted at the next Python bytecode; a blocking call
inside C or Qt code is only interrupted once it returns) and a cap on captured output and on
the size of the returned value.

QML: only ``QObject`` refs are handled here (``widget`` is the object). QML refs should
expose ``item`` and ``engine`` and route calls through ``qt_qml_property(action="call")``
once the QML branches land (parity plan, workstream 2).
"""

from __future__ import annotations

import contextlib
import ctypes
import io
import json
import logging
import os
import sys
import threading
import time
import traceback
from collections.abc import Iterator
from types import CodeType, TracebackType
from typing import TypedDict

from qtpy_mcp.probe._json import JsonValue, safe_repr, to_json
from qtpy_mcp.probe._qt import QT_MODULE as Qt
from qtpy_mcp.probe._qt import QtCore, QtGui, QtWidgets
from qtpy_mcp.probe.ref_registry import RefRegistry

_log = logging.getLogger(__name__)

_ENV_ALLOW_EVAL = "QTPY_MCP_ALLOW_EVAL"
_DEFAULT_TIMEOUT_MS = 10_000
_MAX_TIMEOUT_MS = 120_000
_DEFAULT_MAX_OUTPUT_CHARS = 20_000
_MAX_OUTPUT_CHARS = 200_000
_MAX_CODE_CHARS = 100_000
_FILENAME = "<qt_eval>"
_REFIRE_S = 0.005


#: Process-control exceptions the evaluated code can raise. They are not ``Exception``
#: subclasses, so without a catch they leave the RPC boundary and end the host application
#: (``raise SystemExit`` inside a Qt slot exits the process).
_CODE_EXITS = (SystemExit, KeyboardInterrupt, GeneratorExit)


class _EvalDisabledError(PermissionError):
    """Evaluation was requested but the probe has not been told to allow it."""


class _EvalTimeout(BaseException):
    """Raised inside the evaluated code when it runs past its time limit."""


class EvalResult(TypedDict):
    """The outcome of evaluating a snippet, as sent over the wire."""

    ok: bool
    #: The expression's value (or ``result`` of a snippet) as JSON; ``None`` on error.
    value: JsonValue
    #: ``repr`` of the value, cut to the output limit.
    value_repr: str
    #: Everything the code printed (stdout and stderr), cut to the output limit.
    output: str
    #: Traceback text when the code raised or timed out, else ``None``.
    error: str | None
    #: True when the value, output or traceback was cut to fit the limit.
    truncated: bool
    elapsed_ms: int


class _CappedBuffer(io.TextIOBase):
    """Collects text up to a limit; further writes are counted and dropped."""

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._parts: list[str] = []
        self._size = 0
        self.truncated = False

    def writable(self) -> bool:
        return True

    def write(self, s: str) -> int:
        room = self._limit - self._size

        if room > 0:
            self._parts.append(s[:room])
            self._size += min(len(s), room)

        if len(s) > room:
            self.truncated = True

        return len(s)

    def getvalue(self) -> str:
        return "".join(self._parts)


class _Deadline:
    """Interrupts the creating thread after ``timeout_s`` unless :meth:`finish` came first."""

    def __init__(self, timeout_s: float) -> None:
        self._thread_id = threading.get_ident()
        self._lock = threading.Lock()
        self._done = False
        self.fired = False
        self._timer = threading.Timer(timeout_s, self._fire)
        self._timer.daemon = True

    def start(self) -> None:
        self._timer.start()

    def _fire(self) -> None:
        with self._lock:
            if self._done:
                return

            self.fired = True
            _raise_in_thread(self._thread_id, _EvalTimeout)
            # The exception can land in a Python callback that Qt called from C++ (a timer slot
            # run by ``processEvents``). PySide prints and swallows it there, so the evaluated
            # code would run on past its limit. Inject again until the code has really stopped.
            self._timer = threading.Timer(_REFIRE_S, self._fire)
            self._timer.daemon = True
            self._timer.start()

    def finish(self) -> None:
        with self._lock:
            self._done = True
            self._timer.cancel()

            if self.fired:
                # The interrupt may still be pending if the code finished just in time.
                _raise_in_thread(self._thread_id, None)


class Evaluator:
    """Runs snippets with ``widget``, ``app`` and the Qt modules in scope."""

    def __init__(self, registry: RefRegistry) -> None:
        """Evaluate code with refs from the given registry."""
        self._registry = registry

    def run(
        self,
        code: str,
        ref: str | None = None,
        timeout_ms: int = _DEFAULT_TIMEOUT_MS,
        max_output_chars: int = _DEFAULT_MAX_OUTPUT_CHARS,
    ) -> EvalResult:
        """Evaluate ``code`` on the calling (GUI) thread.

        An expression returns its value. A snippet of statements returns whatever it
        assigned to the name ``result``. In scope: ``widget`` (the object ``ref`` names, or
        ``None``), ``app`` (the ``QApplication``), ``Qt`` (Qt.py), ``QtCore``, ``QtGui``,
        ``QtWidgets``. Raises :class:`EvalDisabledError` unless ``QTPY_MCP_ALLOW_EVAL=1``;
        errors in the code itself come back in ``error``, not as exceptions.
        """
        if not _eval_allowed():
            raise _EvalDisabledError(
                f"qt_eval is disabled in this application: start it with {_ENV_ALLOW_EVAL}=1 "
                "(and enable the 'eval' capability group on the server)"
            )

        if len(code) > _MAX_CODE_CHARS:
            raise ValueError(f"code is {len(code)} characters; the limit is {_MAX_CODE_CHARS}")

        timeout_ms = max(1, min(int(timeout_ms), _MAX_TIMEOUT_MS))
        limit = max(1, min(int(max_output_chars), _MAX_OUTPUT_CHARS))

        target = None

        # An empty string is a value of its own here, not the same as None.
        if ref is not None:  # colint: ignore[API-006]
            target = self._registry.resolve_or_raise(ref)

        namespace: dict[str, object] = {
            "__name__": "__qt_eval__",
            "widget": target,
            "app": QtWidgets.QApplication.instance(),
            "Qt": Qt,
            "QtCore": QtCore,
            "QtGui": QtGui,
            "QtWidgets": QtWidgets,
        }
        _log.warning("qt_eval running %d characters of code (ref='%s')", len(code), ref)

        output = _CappedBuffer(limit)
        error: str | None = None
        value: object = None
        is_expression = False
        started = time.monotonic()
        deadline = _Deadline(timeout_ms / 1000.0)
        deadline.start()

        try:
            try:
                compiled, is_expression = _compile(code)

                with (
                    contextlib.redirect_stdout(output),
                    contextlib.redirect_stderr(output),
                    _ignore_timeout_in_slots(),
                ):
                    # eval() accepts a statement code object too and then returns None.
                    outcome = eval(compiled, namespace)

                value = outcome if is_expression else namespace.get("result")
            except _EvalTimeout:
                deadline.finish()
                error = f"TimeoutError: code did not finish within {timeout_ms} ms"
                _log.warning("qt_eval timed out after %d ms", timeout_ms)
            except (Exception, *_CODE_EXITS):
                # Deliberate boundary: any failure of the evaluated code is the answer,
                # including SystemExit and KeyboardInterrupt, which must not end the host.
                deadline.finish()  # a deadline firing while the traceback is built would escape
                error = traceback.format_exc()
                _log.warning("qt_eval code raised", exc_info=True)
        finally:
            deadline.finish()

        QtWidgets.QApplication.processEvents()

        return self._package(value, output, error, limit, started)

    @staticmethod
    def _package(
        value: object,
        output: _CappedBuffer,
        error: str | None,
        limit: int,
        started: float,
    ) -> EvalResult:
        truncated = output.truncated
        value_repr, cut = _cut(safe_repr(value), limit)
        truncated = truncated or cut
        json_value, _exact = to_json(value)

        if len(json.dumps(json_value)) > limit:
            json_value = None
            truncated = True

        # An empty string is a value of its own here, not the same as None.
        if error is not None:  # colint: ignore[API-006]
            error, cut = _cut(error, limit)
            truncated = truncated or cut

        return {
            "ok": error is None,
            "value": None if error is not None else json_value,
            "value_repr": "" if error is not None else value_repr,
            "output": output.getvalue(),
            "error": error,
            "truncated": truncated,
            "elapsed_ms": int((time.monotonic() - started) * 1000),
        }


def _eval_allowed() -> bool:
    return os.environ.get(_ENV_ALLOW_EVAL, "").strip() == "1"


def _cut(text: str, limit: int) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False

    return text[:limit] + f"\n... ({len(text) - limit} more characters)", True


def _raise_in_thread(thread_id: int, exc_type: type[BaseException] | None) -> None:
    """Schedule ``exc_type`` in another thread (``None`` cancels a pending one)."""
    payload = ctypes.py_object(exc_type) if exc_type is not None else None
    ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(thread_id), payload)


@contextlib.contextmanager
def _ignore_timeout_in_slots() -> Iterator[None]:
    """Keep a timeout that lands inside a Qt-called slot from aborting the host.

    PyQt5 and PyQt6 call ``qFatal`` when a slot raises and ``sys.excepthook`` is the default,
    so the deadline's interrupt would kill the process. Route just that exception to the log
    and leave every other one to the previous hook. The deadline keeps re-sending the interrupt
    until it lands in the evaluated code itself.
    """
    previous = sys.excepthook

    def hook(
        exc_type: type[BaseException],
        exc: BaseException,
        tb: TracebackType | None,
    ) -> None:
        if issubclass(exc_type, _EvalTimeout):
            _log.debug("qt_eval timeout interrupted a Qt-called slot")

            return

        previous(exc_type, exc, tb)

    sys.excepthook = hook

    try:
        yield
    finally:
        sys.excepthook = previous


def _compile(code: str) -> tuple[CodeType, bool]:
    """``(code_object, is_expression)``: an expression if the text is one, else statements."""
    try:
        return compile(code, _FILENAME, "eval"), True
    except SyntaxError:
        _log.debug("qt_eval: not an expression, compiling as statements")

    return compile(code, _FILENAME, "exec"), False
