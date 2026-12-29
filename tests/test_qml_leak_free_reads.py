"""Reading list and enum properties must not go through ``QQmlExpression.evaluate``.

Every ``evaluate()`` leaks about 1.5 KB inside Qt, so ``qt_widget_details`` and every snapshot
of a ``TextInput`` grew the host's memory without bound. The reads use a ``QJSValue`` wrapper.
"""

import pytest

from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._qt import QT_BINDING, QtCore, QtWidgets
from qtpy_mcp.probe.redaction import is_secret
from tests.qml_core_support import has_quick, load_view

pytestmark = [
    pytest.mark.qt,
    pytest.mark.skipif(not has_quick() or QT_BINDING == "PySide2", reason="requires Qt Quick"),
]


def _forbid_expressions(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(scope: object, expression: str) -> object:
        """Fail if the expensive or leaking call is made."""
        raise AssertionError(f"qml_eval({expression!r}) leaks; use qml_int_property")

    monkeypatch.setattr(_quick, "qml_eval", refuse)


def test_list_property_count_avoids_qml_expressions(
    qapp: QtWidgets.QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """List property count avoids QML expressions."""
    view = load_view("leak_free_reads.qml")
    root = view.rootObject()
    holder = root.findChild(QtCore.QObject, "parent")
    assert holder is not None
    _forbid_expressions(monkeypatch)
    assert _quick.read_value(holder, "children") == "<list property: 3 items>"


def test_echo_mode_avoids_qml_expressions(
    qapp: QtWidgets.QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Echo mode avoids QML expressions."""
    view = load_view("leak_free_reads.qml")
    root = view.rootObject()
    password = root.findChild(QtCore.QObject, "password")
    plain = root.findChild(QtCore.QObject, "plain")
    assert password is not None
    assert plain is not None
    _forbid_expressions(monkeypatch)
    assert is_secret(password)
    assert not is_secret(plain)


def test_parentless_item_falls_back_to_an_expression(qapp: QtWidgets.QApplication) -> None:
    """Parentless item falls back to an expression."""
    view = load_view("leak_free_reads.qml")
    root = view.rootObject()
    password = root.findChild(QtCore.QObject, "password")
    assert password is not None
    # A parentless wrapper could hand ownership to the JS engine, so it is refused.
    password.setParent(None)

    with pytest.raises(ValueError, match="no parent"):
        _quick.qml_int_property(password, "echoMode")

    assert is_secret(password)
