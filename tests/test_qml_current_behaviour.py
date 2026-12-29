"""What the existing tools do today on a real Quick window (QML fixture, offscreen).

These tests pin the behaviour of the original tools on a Quick window; they back the
``HANDLES`` rows in ``tests/test_qml_coverage.py``. The former strict xfails were removed
when the QML support landed (#33).

The window is a ``QQuickView`` loading ``tests/fixtures/qml/basic.qml``. Skipped when the
active Qt binding has no QtQuick.
"""

from __future__ import annotations

import importlib
from collections.abc import Iterator
from pathlib import Path

import pytest

from qtpy_mcp.probe._qt import QT_BINDING, QtWidgets
from qtpy_mcp.probe.evidence import VisualRegression
from qtpy_mcp.probe.graphics_qml import GraphicsQmlActions
from qtpy_mcp.probe.interactor import Interactor
from qtpy_mcp.probe.introspector import Introspector
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.screenshotter import Screenshotter
from tests.test_qml_input import Scene, _destroy

QML_FIXTURE = Path(__file__).parent / "fixtures" / "qml" / "basic.qml"


def _quick_module() -> object | None:
    try:
        return importlib.import_module(f"{QT_BINDING}.QtQuick")
    except ImportError:
        return None


# Uses, or must run after, a definition above it, so it cannot move up.
pytestmark = pytest.mark.skipif(  # colint: ignore[STY-004]
    _quick_module() is None, reason=f"{QT_BINDING}.QtQuick is not installed"
)


@pytest.fixture
def quick_view(qapp: object) -> Iterator[object]:
    """A shown ``QQuickView`` with ``basic.qml`` (root Rectangle, child box and label)."""
    quick = importlib.import_module(f"{QT_BINDING}.QtQuick")
    core = importlib.import_module(f"{QT_BINDING}.QtCore")
    view = quick.QQuickView()
    view.setSource(core.QUrl.fromLocalFile(str(QML_FIXTURE)))
    # Qt 6 bindings scope the enum (QQuickView.Status.Ready); Qt 5 bindings do not.
    status = getattr(quick.QQuickView, "Status", quick.QQuickView)
    assert view.status() == status.Ready, view.errors()
    view.show()
    app = core.QCoreApplication.instance()
    assert app is not None
    app.processEvents()

    yield view
    # xfail tracebacks keep this frame alive, so delete the window explicitly: other tests
    # assume no Quick window is left open.
    view.close()
    view.deleteLater()
    app.sendPostedEvents(None, int(core.QEvent.Type.DeferredDelete))
    app.processEvents()


def _find_node(registry: RefRegistry, name: str) -> dict[str, object]:
    """The ``qt_qml`` node called ``name`` (the tree starts at the window's content item)."""
    stack = list(GraphicsQmlActions(registry).qml_items()["roots"])

    while stack:
        node = stack.pop()

        if node["objectName"] == name:
            return dict(node)

        stack.extend(node["children"])

    raise AssertionError(f"no QML item named {name!r}")


def _root_ref(registry: RefRegistry) -> str:
    """Register the QML tree and return the root item's ref.

    Call it right before use: ``qt_snapshot`` and friends start a new ref generation).
    """
    return str(_find_node(registry, "root")["ref"])


# ------------------------------------------------------------- works on main today


def test_qt_qml_lists_the_item_tree(registry: RefRegistry, quick_view: object) -> None:
    # The tree starts at the window's content item (so popups are included); the fixture's
    # own root Rectangle is its first child.
    """Qt QML lists the item tree."""
    roots = GraphicsQmlActions(registry).qml_items()["roots"]
    root = next(c for c in [roots[0], *roots[0]["children"]] if c["objectName"] == "root")
    assert ["box", "label"] == [c["objectName"] for c in root["children"]]


def test_widget_details_reads_a_quick_item(
    registry: RefRegistry, introspector: Introspector, quick_view: object
) -> None:
    """Widget details reads a quick item."""
    details = introspector.widget_details(_root_ref(registry))
    assert "root" == details["objectName"]


def test_set_property_writes_a_quick_item_property(
    registry: RefRegistry, interactor: Interactor, quick_view: object
) -> None:
    """Set property writes a quick item property."""
    result = interactor.set_property(_root_ref(registry), "opacity", 0.5)
    assert result["ok"] is True


def test_object_tree_walks_from_a_quick_item(
    registry: RefRegistry, introspector: Introspector, quick_view: object
) -> None:
    """Object tree walks from a quick item."""
    tree = introspector.object_tree(root_ref=_root_ref(registry))["tree"]
    assert '"box"' in tree
    assert '"label"' in tree


# ------------------------------------------------- documented gaps on main (xfail)


def test_snapshot_lists_the_quick_window(introspector: Introspector, quick_view: object) -> None:
    """Snapshot lists the quick window."""
    assert introspector.snapshot()["widget_count"] > 0


def test_find_widget_finds_a_quick_item_by_object_name(
    introspector: Introspector, quick_view: object
) -> None:
    """Find widget finds a quick item by object name."""
    assert 1 == introspector.find_widget(object_name="box")["count"]


def test_list_windows_includes_the_quick_window(
    introspector: Introspector, quick_view: object
) -> None:
    """List windows includes the quick window."""
    assert introspector.list_windows()["windows"]


def test_screenshot_captures_a_quick_item(
    registry: RefRegistry, screenshotter: Screenshotter, quick_view: object
) -> None:
    """Screenshot captures a quick item."""
    assert screenshotter.screenshot(ref=_root_ref(registry))["width"] > 0


def test_screenshot_of_the_default_window_finds_the_quick_window(
    screenshotter: Screenshotter, quick_view: object
) -> None:
    """Screenshot of the default window finds the quick window."""
    assert screenshotter.screenshot()["width"] > 0


def test_visual_diff_baselines_a_quick_item(
    registry: RefRegistry,
    visual_regression: VisualRegression,
    evidence_dir: Path,
    quick_view: object,
) -> None:
    """Visual diff baselines a quick item."""
    assert visual_regression.visual_diff("quick", ref=_root_ref(registry))["match"] is True


def test_click_reaches_a_quick_item(
    registry: RefRegistry, interactor: Interactor, quick_view: object
) -> None:
    """Click reaches a quick item."""
    interactor.click(_root_ref(registry))


def test_get_text_reads_a_quick_text_item(
    registry: RefRegistry, interactor: Interactor, quick_view: object
) -> None:
    """Get text reads a quick text item."""
    label = _find_node(registry, "label")
    assert "Hello QML" == interactor.get_text(str(label["ref"]))["text"]


def test_drop_reaches_a_quick_drop_area(qapp: QtWidgets.QApplication) -> None:
    """Drop reaches a quick drop area."""
    scene = Scene(qapp, "drop.qml")

    try:
        assert scene.drag.drop(scene.ref("zone"), text="from outside")["accepted"]
        assert "from outside" == scene.prop("dropped")
    finally:
        _destroy(qapp, scene.window, scene.engine)
