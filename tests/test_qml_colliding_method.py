"""QML functions named like an inherited ``QQuickItem`` Python accessor (QTMCP-009).

``function scale(...)`` on an ``Item`` must run the QML function, not ``QQuickItem.scale()``.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest

from qtpy_mcp.probe._qt import Q_ARG, QtWidgets
from qtpy_mcp.probe._quick_protocols import QuickItemLike
from qtpy_mcp.probe.interactor import Interactor
from qtpy_mcp.probe.ref_registry import RefRegistry
from tests.qml_core_support import LoadedView, has_quick, load_view, pump

pytestmark = [
    pytest.mark.qt,
    pytest.mark.skipif(
        Q_ARG is None,
        reason="PySide2 has no Q_ARG/Q_RETURN_ARG, so a typed meta-object call is impossible "
        "(QTMCP-009 stays unfixed there; the inherited accessor is called)",
    ),
    pytest.mark.skipif(not has_quick(), reason="binding has no QtQuick/QtQml/QtQuickWidgets"),
]


_Call = Callable[[str, list[object]], tuple[object, QuickItemLike]]


@pytest.fixture
def call(qapp: QtWidgets.QApplication) -> Iterator[_Call]:
    """Record the call and return a canned reply."""
    views: list[LoadedView] = []

    def _call(fixture: str, args: list[object]) -> tuple[object, QuickItemLike]:
        view = load_view(fixture, show=False)
        views.append(view)
        root = view.rootObject()
        assert root is not None
        registry = RefRegistry()
        reply = Interactor(registry).invoke_slot(registry.register(root, "q"), "scale", args)

        return reply["result"], root

    yield _call

    for view in views:
        view.close()
        view.deleteLater()

    pump(20)


def test_typed_real_argument_and_return(call: _Call) -> None:
    """Typed real argument and return."""
    result, _ = call("scale_typed_double.qml", [2.5])
    assert 3.75 == result
    assert isinstance(result, float)


def test_untyped_argument_and_return(call: _Call) -> None:
    """Untyped argument and return."""
    result, _ = call("scale_untyped.qml", ["untyped collision"])
    assert "untyped collision" == result


def test_no_arguments_typed_string_return(call: _Call) -> None:
    """No arguments typed string return."""
    result, _ = call("scale_no_args.qml", [])
    assert "colliding return" == result


def test_typed_argument_without_return_has_side_effect(call: _Call) -> None:
    """Typed argument without return has side effect."""
    result, root = call("scale_no_return.qml", ["side effect"])
    assert result is None
    assert "side effect" == root.property("lastCall")


def test_false_return_is_kept(call: _Call) -> None:
    """False return is kept."""
    result, _ = call("scale_bool.qml", [True])
    assert result is False
