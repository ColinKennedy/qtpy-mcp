"""Hostile QML found by stress-testing inside Nuke.

Very deep trees, items with no visible area and refs to items QML has since destroyed. Each must
give a result or a clear error, never a
RecursionError, a wrong picture or a raw "C++ object already deleted".
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._qt import QtCore, QtWidgets
from qtpy_mcp.probe._quick_protocols import _QuickViewLike
from qtpy_mcp.probe.introspector import _MAX_WALK_DEPTH, Introspector
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.screenshotter import Screenshotter
from tests.qml_core_support import has_quick, load_view, pump

pytestmark = [
    pytest.mark.qt,
    pytest.mark.skipif(not has_quick(), reason="binding has no QtQuick/QtQml/QtQuickWidgets"),
]

# Deeper than Python's default recursion limit (1000): a recursive tree walk cannot cope.
LEVELS = 1200


@pytest.fixture
def view(qapp: QtWidgets.QApplication) -> Iterator[_QuickViewLike]:
    """A shown ``QQuickView``, closed after the test."""
    v: _QuickViewLike = load_view("deep_tree.qml")

    yield v
    v.close()
    v.deleteLater()
    pump(20)


def _build_deep(view: _QuickViewLike) -> None:
    """Grow the scene to ``LEVELS`` nested items."""
    root = view.rootObject()
    assert root is not None
    root.setProperty("deepLevels", LEVELS)
    pump(50)


def test_find_reaches_the_bottom_of_a_very_deep_tree(view: _QuickViewLike) -> None:
    """Find reaches the bottom of a very deep tree."""
    _build_deep(view)

    found = Introspector(RefRegistry()).find_widget(
        object_name=f"deep{LEVELS - 1}", visible_only=False
    )

    assert 1 == found["count"]
    assert f"deep{LEVELS - 1}" == found["widgets"][0]["objectName"]


def _expect_depth_limit_note(text: str) -> None:
    """Expect depth limit note."""
    assert f"tree depth limited to {_MAX_WALK_DEPTH}" in text
    assert "deep10 " in text or '"deep10"' in text
    assert f'"deep{LEVELS - 1}"' not in text


def _introspector_of_deep(view: _QuickViewLike) -> Introspector:
    """Build the very deep tree in ``view`` and return a fresh introspector."""
    _build_deep(view)

    return Introspector(RefRegistry())


def _deep_tree_texts(introspector: Introspector) -> tuple[str, str]:
    """The text of the snapshot and of the object tree, asked for far deeper than allowed."""
    snapshot = introspector.snapshot(max_depth=5000)
    tree = introspector.object_tree(max_depth=5000)

    return snapshot["tree"], tree["tree"]


def test_snapshot_and_object_tree_cut_a_very_deep_tree_with_a_note(
    view: _QuickViewLike,
) -> None:
    """Snapshot and object tree cut a very deep tree with a note."""
    for text in _deep_tree_texts(_introspector_of_deep(view)):
        _expect_depth_limit_note(text)


def test_screenshot_of_an_item_outside_the_window_is_refused(view: _QuickViewLike) -> None:
    """Screenshot of an item outside the window is refused."""
    registry = RefRegistry()
    off = next(
        i for i in _quick.iter_items(_quick.content_item(view)) if i.objectName() == "offWindow"
    )

    with pytest.raises(ValueError, match="no visible area"):
        Screenshotter(registry).screenshot(ref=registry.register(off, prefix="q"))


def test_screenshot_of_a_zero_size_item_is_refused(view: _QuickViewLike) -> None:
    """Screenshot of a zero size item is refused."""
    registry = RefRegistry()
    zero = next(
        i for i in _quick.iter_items(_quick.content_item(view)) if i.objectName() == "zeroSize"
    )

    with pytest.raises(ValueError, match="no visible area"):
        Screenshotter(registry).screenshot(ref=registry.register(zero, prefix="q"))


def test_screenshot_of_a_visible_item_is_its_size(view: _QuickViewLike) -> None:
    """Screenshot of a visible item is its size."""
    registry = RefRegistry()
    box = next(
        i for i in _quick.iter_items(_quick.content_item(view)) if i.objectName() == "visibleBox"
    )

    shot = Screenshotter(registry).screenshot(ref=registry.register(box, prefix="q"))

    assert (shot["width"], shot["height"]) == (60, 40)


def test_a_ref_to_a_destroyed_item_says_it_was_destroyed(view: _QuickViewLike) -> None:
    """A ref to a destroyed item says it was destroyed."""
    registry = RefRegistry()
    loaded = next(
        i for i in _quick.iter_items(_quick.content_item(view)) if i.objectName() == "loaded"
    )
    ref = registry.register(loaded, prefix="q")
    QtCore.QMetaObject.invokeMethod(
        view.rootObject(), "dropLoaded", QtCore.Qt.ConnectionType.DirectConnection
    )
    pump(100)  # the Loader deletes the item later, from the event loop

    with pytest.raises(ValueError, match="no longer exists"):
        registry.resolve_or_raise(ref)
