"""Looking up a popup must preserve the owner of its visual item's wrapper."""

import gc
from collections.abc import Iterator

import pytest

from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._qt import QtCore, QtWidgets
from qtpy_mcp.probe._quick_protocols import QuickWindowLike
from qtpy_mcp.probe.finder import SemanticFinder
from qtpy_mcp.probe.ref_registry import RefRegistry
from tests.qml_core_support import has_quick, load_view, pump

pytestmark = [pytest.mark.qt, pytest.mark.skipif(not has_quick(), reason="Qt Quick unavailable")]


@pytest.fixture
def popup_window(qapp: QtWidgets.QApplication) -> Iterator[QuickWindowLike]:
    """A window with an open popup."""
    view = load_view()
    assert _quick.is_quick_window(view)
    root = _quick.root_item(view)
    assert root is not None
    popup = _quick.as_qobject(root).findChild(QtCore.QObject, "confirmPopup")
    assert popup is not None
    # PyQt returns None from invokeMethod for void slots, so check the result instead.
    QtCore.QMetaObject.invokeMethod(popup, "open")
    pump(150)
    assert popup.property("opened") is True
    del popup

    yield view
    view.close()
    view.deleteLater()
    pump(20)


def _expect_popup_found_repeatedly(
    finder: SemanticFinder, popup_window: QuickWindowLike, registry: RefRegistry
) -> None:
    """Expect popup found repeatedly."""
    held_count = 0

    for iteration in range(20):
        result = finder.find(object_name="confirmPopup")
        assert 1 == result["count"]
        item = registry.resolve_or_raise(result["widgets"][0]["ref"])
        assert _quick.is_item(item)
        gc.collect()
        assert item.isVisible()
        assert item.window() is popup_window

        if iteration == 0:
            held_count = len(registry._held)
            assert held_count > 0

        assert len(registry._held) == held_count


@pytest.mark.slow
def test_popup_lookup_survives_owner_wrapper_collection(popup_window: QuickWindowLike) -> None:
    """Popup lookup survives owner wrapper collection."""
    registry = RefRegistry()
    finder = SemanticFinder(registry)

    for _generation in range(3):
        _expect_popup_found_repeatedly(finder, popup_window, registry)

        registry.clear()
        gc.collect()
