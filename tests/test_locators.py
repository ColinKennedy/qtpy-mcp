"""Locators: strategy ranking, uniqueness, and survival of a UI change that moves widgets."""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING

import pytest

from qtpy_mcp.locator_types import Locator
from qtpy_mcp.probe._qt import QtCore, QtWidgets
from qtpy_mcp.probe.locators import LocatorService
from qtpy_mcp.probe.ref_registry import RefRegistry
from tests.fixtures.sample_app import build_sample_app

if TYPE_CHECKING:
    from qtpy_mcp.json_types import JsonObject


pytestmark = pytest.mark.qt

DEFERRED_DELETE = 52  # QEvent.DeferredDelete, as an int so it works on every binding


@pytest.fixture(autouse=True)
def _no_leftover_windows(qapp: QtWidgets.QApplication) -> None:
    """Other test modules leave windows behind; they would add duplicate objectNames."""
    for widget in qapp.topLevelWidgets():
        widget.close()
        widget.deleteLater()

    qapp.processEvents()
    QtCore.QCoreApplication.sendPostedEvents(None, DEFERRED_DELETE)


@pytest.fixture
def service() -> LocatorService:
    """Provide a locator service with a fresh registry."""
    return LocatorService(RefRegistry())


@pytest.fixture
def small_ui(
    qapp: QtWidgets.QApplication,
) -> Iterator[dict[str, QtWidgets.QWidget | QtWidgets.QLabel]]:
    """Show a small window with named widgets for locating."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    win = QtWidgets.QWidget()
    win.setObjectName("Win")
    layout = QtWidgets.QVBoxLayout(win)
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    named = QtWidgets.QPushButton("Save")
    named.setObjectName("SaveButton")
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    texted = QtWidgets.QPushButton("Cancel")
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    accessible = QtWidgets.QPushButton("x")
    accessible.setAccessibleName("Close dialog")
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    counter = QtWidgets.QLabel("Count: 3")
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    twin_a = QtWidgets.QPushButton("OK")
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    twin_b = QtWidgets.QPushButton("OK")

    for w in (named, texted, accessible, counter, twin_a, twin_b):
        layout.addWidget(w)

    win.show()
    qapp.processEvents()
    widgets: dict[str, QtWidgets.QWidget | QtWidgets.QLabel] = {
        "win": win,
        "named": named,
        "texted": texted,
        "accessible": accessible,
        "counter": counter,
        "twin_a": twin_a,
        "twin_b": twin_b,
    }

    yield widgets
    win.close()
    qapp.processEvents()


def _generate(
    service: LocatorService, widget: QtWidgets.QWidget | QtWidgets.QLabel
) -> dict[str, object]:
    ref = service._registry.register(widget)

    return dict(service.generate_locator(ref))


def _assert_object_name_strategy(result: JsonObject) -> None:
    """Assert a unique, stable object-name locator."""
    assert "object_name" == result["strategy"]
    assert "high" == result["stability"]
    assert result["unique"] is True


def test_object_name_is_preferred(
    service: LocatorService, small_ui: dict[str, QtWidgets.QWidget | QtWidgets.QLabel]
) -> None:
    """A widget with an object name is located by it."""
    result = _generate(service, small_ui["named"])
    _assert_object_name_strategy(result)
    assert "objectName" in str(result["explanation"])


def test_accessible_name_comes_before_text(
    service: LocatorService, small_ui: dict[str, QtWidgets.QWidget | QtWidgets.QLabel]
) -> None:
    """Without an object name, the accessible name is preferred over text."""
    assert "accessible" == _generate(service, small_ui["accessible"])["strategy"]


def test_unique_text_is_used_when_there_is_no_name(
    service: LocatorService, small_ui: dict[str, QtWidgets.QWidget | QtWidgets.QLabel]
) -> None:
    """Unique visible text is used with medium stability."""
    result = _generate(service, small_ui["texted"])
    assert "text" == result["strategy"]
    assert "medium" == result["stability"]


def test_text_with_digits_is_not_trusted(
    service: LocatorService, small_ui: dict[str, QtWidgets.QWidget | QtWidgets.QLabel]
) -> None:
    """Text containing digits is rejected as likely to change."""
    result = _generate(service, small_ui["counter"])
    assert result["strategy"] != "text"
    tried = {
        a["strategy"]: a
        for a in service.generate_locator(service._registry.register(small_ui["counter"]))["tried"]
    }
    assert "digits" in tried["text"]["note"]


def test_duplicate_text_falls_back_to_a_neighbour_and_still_resolves_uniquely(
    service: LocatorService, small_ui: dict[str, QtWidgets.QWidget | QtWidgets.QLabel]
) -> None:
    """Twins are told apart by a neighbouring widget."""
    for key in ("twin_a", "twin_b"):
        result = _generate(service, small_ui[key])
        assert "neighbour" == result["strategy"]
        locator: Locator = result["locator"]  # type: ignore[assignment]
        resolved = service.resolve_locator(locator)
        assert 1 == resolved["count"]
        assert service._registry.resolve(resolved["refs"][0]) is small_ui[key]


def test_tree_path_is_the_last_resort(qapp: QtWidgets.QApplication) -> None:
    """Unnamed identical widgets fall back to a low-stability tree path."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    win = QtWidgets.QWidget()
    layout = QtWidgets.QVBoxLayout(win)
    boxes = [QtWidgets.QCheckBox() for _ in range(2)]

    for box in boxes:
        layout.addWidget(box)

    win.show()
    qapp.processEvents()
    service = LocatorService(RefRegistry())
    result = _generate(service, boxes[1])
    assert "tree_path" == result["strategy"]
    assert "low" == result["stability"]
    locator: Locator = result["locator"]  # type: ignore[assignment]
    resolved = service.resolve_locator(locator)
    assert 1 == resolved["count"]
    assert service._registry.resolve(resolved["refs"][0]) is boxes[1]
    win.close()


def test_unknown_kind_and_strategy_are_rejected(service: LocatorService) -> None:
    """Resolving refuses an unknown kind or strategy."""
    with pytest.raises(ValueError, match="kind"):
        service.resolve_locator({"kind": "nope", "strategy": "object_name"})

    with pytest.raises(ValueError, match="strategy"):
        service.resolve_locator({"kind": "quick", "strategy": "nope"})

    with pytest.raises(ValueError, match="strategy"):
        service.resolve_locator({"strategy": "nope"})


def test_locators_survive_moved_widgets_with_the_same_object_names(
    qapp: QtWidgets.QApplication,
) -> None:
    """Object-name locators still resolve after the widgets are rearranged."""
    original: QtWidgets.QWidget = build_sample_app(qapp)
    original.show()
    qapp.processEvents()
    service = LocatorService(RefRegistry())
    names = ["IncrementButton", "SearchField", "CounterLabel", "ProjectExplorer"]
    locators: dict[str, Locator] = {}

    for name in names:
        widget = original.findChild(QtWidgets.QWidget, name)
        assert widget is not None
        locators[name] = service.generate_locator(service._registry.register(widget))["locator"]
        assert "object_name" == locators[name]["strategy"]

    inspector = QtWidgets.QLabel
    label = next(w for w in original.findChildren(inspector) if w.text() == "Property Inspector")
    text_locator = service.generate_locator(service._registry.register(label))["locator"]
    path_locator = service.generate_locator(
        service._registry.register(original.findChild(QtWidgets.QWidget, "TestTabWidget"))
    )["locator"]
    original.close()
    qapp.processEvents()
    original.deleteLater()
    qapp.processEvents()

    moved: QtWidgets.QWidget = build_sample_app(qapp, rearranged=True)
    moved.show()
    qapp.processEvents()
    fresh = LocatorService(RefRegistry())

    for name, locator in locators.items():
        found = fresh.resolve_locator(locator)
        assert 1 == found["count"], name
        resolved = fresh._registry.resolve(found["refs"][0])
        assert isinstance(resolved, QtWidgets.QWidget)
        assert resolved.objectName() == name

    assert 1 == fresh.resolve_locator(text_locator)["count"]
    # The tab widget has an objectName, so it is a name locator and survives too.
    assert "object_name" == path_locator["strategy"]
    assert 1 == fresh.resolve_locator(path_locator)["count"]
    moved.close()
    qapp.processEvents()
