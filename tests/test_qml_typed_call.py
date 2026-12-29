"""``qt_qml_property(action="call")`` on QML functions with declared (typed) signatures."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from qtpy_mcp.probe._qt import QtWidgets
from qtpy_mcp.probe.graphics_qml import GraphicsQmlActions
from qtpy_mcp.probe.ref_registry import RefRegistry
from tests.qml_core_support import has_quick, load_view, pump

pytestmark = [
    pytest.mark.qt,
    pytest.mark.skipif(not has_quick(), reason="binding has no QtQuick/QtQml/QtQuickWidgets"),
]


@pytest.fixture
def target(qapp: QtWidgets.QApplication) -> Iterator[tuple[GraphicsQmlActions, str]]:
    """QML actions and the ref of the scene's root."""
    view = load_view("typed_call.qml")
    registry = RefRegistry()
    ref = registry.register(view.rootObject(), "q")

    yield GraphicsQmlActions(registry), ref
    view.close()
    view.deleteLater()
    pump(20)


def _call(target: tuple[GraphicsQmlActions, str], name: str, args: list[Any]) -> object:
    actions, ref = target

    return actions.qml_property(ref, "call", name, args=args)["result"]


def test_typed_string_argument_and_return(target: tuple[GraphicsQmlActions, str]) -> None:
    """Typed string argument and return."""
    assert _call(target, "echo", ["mcp typed"]) == "mcp typed"


def test_untyped_function_still_works(target: tuple[GraphicsQmlActions, str]) -> None:
    """Untyped function still works."""
    assert _call(target, "looseEcho", ["mcp untyped"]) == "mcp untyped"


def test_typed_return_without_arguments(target: tuple[GraphicsQmlActions, str]) -> None:
    """Typed return without arguments."""
    assert _call(target, "noArg", []) == "typed result"


def test_typed_scalars(target: tuple[GraphicsQmlActions, str]) -> None:
    """Typed scalars."""
    assert _call(target, "add", [1, 2]) == 3
    assert _call(target, "ratio", [1, 4]) == 0.25
    assert _call(target, "flip", [True]) is False


def test_wrong_type_and_count_are_clear_errors(target: tuple[GraphicsQmlActions, str]) -> None:
    """Wrong type and count are clear errors."""
    with pytest.raises(ValueError, match="expected int"):
        _call(target, "add", ["1", 2])

    with pytest.raises(ValueError, match="takes"):
        _call(target, "add", [1])
