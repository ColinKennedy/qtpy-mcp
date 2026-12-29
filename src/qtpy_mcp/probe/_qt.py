"""Qt access for the probe, via Qt.py.

Qt.py resolves the binding (PySide2, PySide6, PyQt5, PyQt6) and smooths over most
module-level differences (``Signal``/``Slot``, ``QAction`` living in ``QtWidgets``,
...). It does *not* normalise Qt6's scoped enums, so :func:`scoped` provides
``Qt.MouseButton.LeftButton`` style access that also works on Qt5 bindings.

Choose a binding with ``QT_PREFERRED_BINDING`` (Qt.py's own variable) before the first
import. Inside a DCC the host's binding is
used automatically.

Usage::

    from qtpy_mcp.probe._qt import QtCore, QtWidgets, QtGui, scoped
"""

from __future__ import annotations

import functools
import importlib
import logging
import os
import sys
from types import ModuleType
from typing import TYPE_CHECKING, TypeVar

from qtpy_mcp.untyped import AnyCallable

if TYPE_CHECKING:
    import Qt

    # Explicit re-exports: the runtime bindings are made below, outside the type-checking branch.
    from Qt import QtCore as QtCore
    from Qt import QtGui as QtGui
    from Qt import QtNetwork as QtNetwork
    from Qt import QtWidgets as QtWidgets

logger = logging.getLogger(__name__)

# Where a real Qt.py may live. A host may shadow the top-level name: in an untouched Houdini
# ``import Qt`` finds Houdini's ``qt`` folder as an empty namespace package (no ``QtCore``),
# while Houdini ships a real Qt.py as ``hutil.Qt``. The first candidate that is a real Qt.py wins.
_QT_PY_CANDIDATES = ("Qt", "hutil.Qt")


_BINDINGS = ("PySide2", "PySide6", "PyQt5", "PyQt6")


_MIN_QT_PY = (2, 0, 3)


_T = TypeVar("_T")

__all__ = [
    "QT_BINDING",
    "QT_MODULE",
    "Q_ARG",
    "active_modal_widget",
    "active_popup_widget",
    "active_window",
    "all_widgets",
    "focus_chain",
    "focus_widget",
    "invalidate_wrapper",
    "is_valid_wrapper",
    "key_target_widget",
    "native",
    "optional",
    "owned_by_python",
    "release_wrapper_parent",
    "require_object_thread",
    "resolve_qt_py",
    "running_app",
    "scoped",
    "top_level_widgets",
]


_SHIBOKEN_FOR = {"PySide2": "shiboken2", "PySide6": "shiboken6"}


class _WithNativeFallback:
    """A Qt.py sub-module that falls back to the binding's own module for missing names.

    Qt.py exposes only a whitelist of names. Hosts may ship an old Qt.py (Houdini 20.5 ships
    1.2.3, which has no ``QtGui.QWindow``), so a name it lacks is looked up on the real binding
    (``PySide2.QtGui``) instead.
    """

    def __init__(self, primary: ModuleType, binding: str, name: str) -> None:
        self._primary = primary
        self._native_path = f"{binding}.{name}"

    def __getattr__(self, attribute: str) -> object:
        if hasattr(self._primary, attribute):
            return getattr(self._primary, attribute)

        logger.debug(
            "Qt.py lacks '%s'.'%s'; using the binding's own", self._primary.__name__, attribute
        )
        native = importlib.import_module(self._native_path)

        if not hasattr(native, attribute):
            raise AttributeError(f"{self._native_path} has no attribute {attribute!r}")

        return getattr(native, attribute)


class _Scope:
    """``owner.<scope>.<name>`` with a fallback to the Qt5 flat ``owner.<name>``."""

    def __init__(self, owner: object, scope: str) -> None:
        self._owner = owner
        self._scope = scope

    def __getattr__(self, name: str) -> object:
        if hasattr(self._owner, self._scope):
            scope = getattr(self._owner, self._scope)

            if scope is not None and hasattr(scope, name):
                return getattr(scope, name)

        if not hasattr(self._owner, name):
            raise AttributeError(f"{type(self._owner).__name__} has no attribute {name!r}")

        return getattr(self._owner, name)


class _Scoped:
    def __init__(self, owner: object) -> None:
        self._owner = owner

    def __getattr__(self, scope: str) -> _Scope:
        return _Scope(self._owner, scope)


def _import_candidate(name: str) -> ModuleType | None:
    try:
        return importlib.import_module(name)
    except ImportError as exc:
        logger.debug("Qt.py candidate %r is not importable: '%s'", name, exc)

        return None


def _is_qt_py(module: ModuleType) -> bool:
    """A real Qt.py has a binding name and has loaded its ``QtCore``."""
    return hasattr(module, "__binding__") and hasattr(module, "QtCore")


def _prefer_host_binding() -> None:
    """Point Qt.py at the binding the host already loaded.

    Loading a second Qt major version into a running host aborts the process (a Houdini
    20.5 session crashed in ``Qt6Core.dll`` when a user-site PySide6 was picked over the
    host's PySide2). An explicit ``QT_PREFERRED_BINDING`` is left alone.
    """
    if "QT_PREFERRED_BINDING" in os.environ:
        return

    for binding in _BINDINGS:
        if f"{binding}.QtCore" in sys.modules:
            logger.debug("Host already loaded '%s'; asking Qt.py to use it", binding)
            os.environ["QT_PREFERRED_BINDING"] = binding

            return


def resolve_qt_py() -> ModuleType:
    """The Qt.py module to use, wherever the host keeps it.

    Raises:
        ImportError: No usable Qt.py exists; the message names the fix.
    """
    _prefer_host_binding()

    for name in _QT_PY_CANDIDATES:
        module = _import_candidate(name)

        if module is None:
            continue

        if _is_qt_py(module):
            logger.debug(
                "Using Qt.py from %r ('%s')",
                name,
                module.__file__ if hasattr(module, "__file__") else None,
            )

            return module

        logger.debug("Candidate %r is not Qt.py (no __binding__/QtCore); skipping", name)

    raise ImportError(
        "qtpy-mcp needs Qt.py, and none was found (tried: "
        + ", ".join(_QT_PY_CANDIDATES)
        + "). Make Qt.py importable in the target app, or install 'qtpy-mcp[qt]'."
    )


def _version_tuple(text: str) -> tuple[int, ...]:
    parts: list[int] = []

    for piece in text.split(".")[:3]:
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits) if digits else 0)

    return tuple(parts)


def _qt_submodule(qt_py: ModuleType, name: str) -> ModuleType | _WithNativeFallback:
    if not hasattr(qt_py, name):
        raise AttributeError(f"Qt.py has no submodule {name!r}")

    module: ModuleType = getattr(qt_py, name)
    version = _version_tuple(str(qt_py.__version__) if hasattr(qt_py, "__version__") else "0")

    if version >= _MIN_QT_PY:
        return module

    return _WithNativeFallback(module, str(qt_py.__binding__), name)


# Uses, or must run after, a definition above it, so it cannot move up.
if not TYPE_CHECKING:  # colint: ignore[STY-004]
    Qt = resolve_qt_py()
    QtCore = _qt_submodule(Qt, "QtCore")
    QtGui = _qt_submodule(Qt, "QtGui")
    QtNetwork = _qt_submodule(Qt, "QtNetwork")
    QtWidgets = _qt_submodule(Qt, "QtWidgets")

# Uses, or must run after, a definition above it, so it cannot move up.
QT_MODULE: ModuleType = Qt  # colint: ignore[STY-004]

# Uses, or must run after, a definition above it, so it cannot move up.
QT_BINDING: str = str(Qt.__binding__)  # colint: ignore[STY-004]


def native(module: str) -> ModuleType:
    """The selected binding's own module (``native("QtCore")``).

    Qt.py does not re-export everything (``Q_ARG`` is one example); this reaches past it.
    """
    return importlib.import_module(f"{QT_BINDING}.{module}")


# PySide2 does not provide Q_ARG; callers fall back to calling the method directly.
# Uses, or must run after, a definition above it, so it cannot move up.
Q_ARG: AnyCallable | None = (  # colint: ignore[STY-004]
    native("QtCore").Q_ARG if hasattr(native("QtCore"), "Q_ARG") else None
)


def optional(value: _T) -> _T | None:
    """``value`` typed as possibly ``None``.

    Some Qt stubs declare a result non-optional (``findChild``, ``scene()``, ``thread()``) that
    is ``None`` at runtime; passing it through here lets the type checker see that.
    """
    return value


def require_object_thread(obj: QtCore.QObject, operation: str) -> None:
    """Refuse synchronous access from outside a QObject's owning thread."""
    if obj.thread() != QtCore.QThread.currentThread():
        raise ValueError(
            f"Cannot {operation} on {type(obj).__name__} from another thread. "
            "Run this operation in the object's owning Qt thread."
        )


def running_app() -> QtWidgets.QApplication | None:
    """The live ``QApplication``, or ``None`` when no application exists yet.

    The PySide6 stubs declare ``QApplication.instance()`` as never ``None``, but at runtime
    it returns ``None`` before the application is created (and after it is destroyed).
    """
    app = QtWidgets.QApplication.instance()

    if app is None:
        return None  # type: ignore[unreachable]

    return app


def top_level_widgets(app: QtCore.QCoreApplication | None) -> list[QtWidgets.QWidget]:
    """Top-level widgets, or ``[]`` when ``app`` is a ``QGuiApplication`` (pure Qt Quick host)."""
    if isinstance(app, QtWidgets.QApplication):
        return list(app.topLevelWidgets())

    return []


def all_widgets(app: QtCore.QCoreApplication | None) -> list[QtWidgets.QWidget]:
    """Every widget, or ``[]`` when ``app`` is a ``QGuiApplication`` (pure Qt Quick host)."""
    if isinstance(app, QtWidgets.QApplication):
        return list(app.allWidgets())

    return []


def active_window(app: QtCore.QCoreApplication | None) -> QtWidgets.QWidget | None:
    """The active widget window, or ``None`` when ``app`` is a ``QGuiApplication``."""
    if isinstance(app, QtWidgets.QApplication):
        return app.activeWindow()

    return None


def active_popup_widget(app: QtCore.QCoreApplication | None) -> QtWidgets.QWidget | None:
    """The active popup widget, or ``None`` when ``app`` is a ``QGuiApplication``."""
    if isinstance(app, QtWidgets.QApplication):
        return app.activePopupWidget()

    return None


def active_modal_widget(app: QtCore.QCoreApplication | None) -> QtWidgets.QWidget | None:
    """The active modal widget, or ``None`` when ``app`` is a ``QGuiApplication``."""
    if isinstance(app, QtWidgets.QApplication):
        return app.activeModalWidget()

    return None


def focus_widget(app: QtCore.QCoreApplication | None) -> QtWidgets.QWidget | None:
    """The focused widget, or ``None`` when ``app`` is a ``QGuiApplication``."""
    if isinstance(app, QtWidgets.QApplication):
        return app.focusWidget()

    return None


def key_target_widget(app: QtCore.QCoreApplication | None) -> QtWidgets.QWidget | None:
    """Return the widget Qt delivers a key press to.

    That is the active popup (a menu, a combo list) if one is open, otherwise the focused widget. A
    popup grabs the keyboard, so the focus widget behind it does not get the key.
    """
    popup = active_popup_widget(app)

    if popup is not None:
        return popup

    return focus_widget(app)


def _focus_domain_size(window: QtWidgets.QWidget) -> int:
    """Widgets in ``window``'s focus chain: itself plus descendants, minus nested windows."""
    count = 0
    pending = [window]

    while pending:
        widget = pending.pop()
        count += 1

        for child in widget.children():
            if isinstance(child, QtWidgets.QWidget) and not child.isWindow():
                pending.append(child)

    return count


def _next_in_focus_chain(widget: QtWidgets.QWidget) -> QtWidgets.QWidget | None:
    try:
        return optional(widget.nextInFocusChain())
    except RuntimeError:
        logger.debug("nextInFocusChain failed for %r", widget, exc_info=True)

        return None


def focus_chain(window: QtWidgets.QWidget, limit: int = 5000) -> list[QtWidgets.QWidget]:
    """``window`` and the widgets after it in its Tab focus chain, in chain order.

    The chain is circular and its last link is ``window`` itself. PySide2 5.15 has a bug: when
    ``nextInFocusChain()`` returns a Python-owned top-level widget it hands that widget to C++
    and leaks a reference, and the interpreter then crashes in garbage collection at exit. So
    the walk makes exactly as many calls as there are other widgets in the window's focus
    domain and never asks for the link that closes the circle.
    """
    chain = [window]
    seen = {id(window)}
    current = window

    for _ in range(min(_focus_domain_size(window), limit) - 1):
        nxt = _next_in_focus_chain(current)

        if nxt is None or id(nxt) in seen:
            break

        chain.append(nxt)
        seen.add(id(nxt))
        current = nxt

    return chain


def scoped(owner: _T) -> _T:
    """Wrap a Qt class/module so ``scoped(Qt).MouseButton.LeftButton`` works everywhere.

    Qt6 bindings expose enums as ``Qt.MouseButton.LeftButton``; Qt5 bindings expose
    ``Qt.LeftButton``. The wrapper tries the scoped form and falls back to the flat one.
    """
    # The proxy answers every attribute the owner has, so to callers it *is* the owner.
    return _Scoped(owner)  # type: ignore[return-value]


@functools.cache
def _optional_module(name: str) -> ModuleType | None:
    """``name`` imported, or ``None``; the answer is cached.

    A failed import is not cached by Python: it re-scans every ``sys.path`` entry each time,
    which costs ~10 ms in a DCC with a long path. The wrapper checks below run once per Qt
    object while walking a scene, so an uncached miss turned one ``qt_find_widget`` over a
    1000-item QML scene into a 30 s GUI-thread stall in Houdini.
    """
    try:
        return importlib.import_module(name)
    except ImportError:
        logger.debug("optional module %r is not installed", name)

        return None


def _shiboken() -> ModuleType | None:
    """The shiboken module of the *selected* binding, or ``None`` for a sip-based binding.

    Never pick by "whichever imports": a Maya (PySide2) whose Python can also see a pip-installed
    PySide6 would get ``shiboken6``, which calls every PySide2 wrapper valid (so deleted objects
    pass the check) and raises ``TypeError`` from ``ownedByPython``.
    """
    name = _SHIBOKEN_FOR.get(QT_BINDING)

    if name is None:
        return None

    return _optional_module(name)


def owned_by_python(obj: object) -> bool:
    """Whether the binding's wrapper owns ``obj``'s C++ object (dropping it deletes the object).

    ``False`` for objects created by C++ or QML. Unknown bindings count as Python-owned, so the
    caller never keeps an object alive that it did not need to.
    """
    shiboken = _shiboken()

    if shiboken is not None:
        return bool(shiboken.ownedByPython(obj))

    for name in ("PyQt6.sip", "PyQt5.sip", "sip"):
        module = _optional_module(name)

        if module is None:
            continue

        return bool(module.ispyowned(obj))

    return True


def invalidate_wrapper(obj: object) -> bool:
    """Drop a stale Python wrapper from PySide's address map (``False`` where unsupported).

    PySide keeps one wrapper per C++ address. When a C++ object dies and another is allocated
    at the same address, the old wrapper (for example a ``QMetaObject``) can be handed back for
    the new object. Invalidating it makes the next lookup build a correct one.
    """
    shiboken = _shiboken()

    if shiboken is None:
        return False

    shiboken.invalidate(obj)

    return True


def release_wrapper_parent(obj: object) -> None:
    """Undo the wrapper-level parent PySide gives a parentless ``obj`` returned by a getter.

    PySide ties some returned objects (``QQuickItem.window()``) to the wrapper they came from,
    and invalidates them when that wrapper is freed even though the C++ object lives on, so a
    ref to the window silently went stale. A QObject with no Qt parent has nothing to lose by
    ``setParent(None)``, which only clears that wrapper link. A no-op without shiboken, and for
    ``None`` or anything that is not a ``QObject``.
    """
    # Safe to call in any state is this function's contract.
    if _shiboken() is None or not isinstance(obj, QtCore.QObject):  # colint: ignore[API-001]
        return

    if QtCore.QObject.parent(obj) is None:
        QtCore.QObject.setParent(obj, None)


def is_valid_wrapper(obj: object) -> bool:
    """``False`` when PySide reports the C++ object behind ``obj`` as deleted.

    Bindings without such a check (PyQt raises ``RuntimeError`` on use) report ``True``.
    """
    shiboken = _shiboken()

    if shiboken is None:
        return True

    return bool(shiboken.isValid(obj))
