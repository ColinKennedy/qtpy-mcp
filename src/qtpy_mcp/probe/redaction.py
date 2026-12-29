"""Hide the contents of secret fields (password echo mode) from probe responses.

A widget counts as secret when it is a line edit whose echo mode is not ``Normal``
(``Password``, ``PasswordEchoOnEdit`` or ``NoEcho``), or when it carries a truthy dynamic
property named ``qtpy_mcp_secret``. Text read back from such a widget is replaced by
:data:`REDACTED` in responses, widget trees, trace folders and ``qt_expect`` diffs, so a
typed password never reaches the model or an on-disk trace.
"""

from __future__ import annotations

from qtpy_mcp.json_types import to_int
from qtpy_mcp.probe._qt import QtCore, QtWidgets, scoped

__all__ = ["REDACTED", "SECRET_PROPERTY", "TEXT_PROPS", "is_secret", "redact_text"]

REDACTED = "[REDACTED]"
# Properties that echo the contents of a text field; hidden for secret widgets.
TEXT_PROPS = frozenset({"text", "displayText", "selectedText", "plainText", "html"})
SECRET_PROPERTY = "qtpy_mcp_secret"


def _echo_mode_is_hidden(widget: object) -> bool:
    if not isinstance(widget, QtWidgets.QLineEdit):
        return False

    return bool(widget.echoMode() != scoped(QtWidgets.QLineEdit).EchoMode.Normal)


def _quick_echo_is_hidden(item: object) -> bool:
    """QML ``TextInput`` / ``TextField`` with ``echoMode`` other than ``TextInput.Normal`` (0)."""
    if isinstance(item, QtWidgets.QWidget):
        return False  # widgets are handled by the QLineEdit check

    if not isinstance(item, QtCore.QObject):
        return False

    try:
        if item.metaObject().indexOfProperty("echoMode") < 0:
            return False
    except RuntimeError:  # underlying C++ object already deleted
        return False

    try:
        # Read through the QML engine: PySide6 cannot convert the EchoMode enum directly.
        return _quick_echo_mode(item) != 0
    except (RuntimeError, TypeError, ValueError):
        return True  # cannot tell: hide the text rather than risk leaking it


def _quick_echo_mode(item: QtCore.QObject) -> int:
    # NOTE: a module-level import would be circular.
    from qtpy_mcp.probe import _quick  # local import: _quick itself uses this module

    try:
        return _quick.qml_int_property(item, "echoMode")
    except ValueError:  # an item without a parent: read it through an expression instead
        mode = _quick.qml_eval(item, "echoMode")

        return to_int(mode.value if hasattr(mode, "value") else mode)


def is_secret(widget: object) -> bool:
    """Whether ``widget`` hides what is typed into it."""
    if _echo_mode_is_hidden(widget) or _quick_echo_is_hidden(widget):
        return True

    if isinstance(widget, QtCore.QObject):
        try:
            return bool(widget.property(SECRET_PROPERTY))
        except RuntimeError:  # underlying C++ object already deleted
            return False

    return False


def redact_text(widget: object, text: str) -> str:
    """``text`` unchanged, or :data:`REDACTED` when ``widget`` is secret and ``text`` is set."""
    if text and is_secret(widget):
        return REDACTED

    return text
