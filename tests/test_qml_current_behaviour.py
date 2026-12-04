"""What the existing tools do today on a real Quick window (QML fixture, offscreen).

Two kinds of test live here:

* plain tests pin what already works on ``main`` (they back the ``HANDLES`` rows in
  ``tests/test_qml_coverage.py``);
* ``xfail(strict=True)`` tests state the behaviour QML-first-class tools should have and
  fail today. When a QML branch lands the behaviour, the strict xfail turns into an
  unexpected pass and the failing run tells you to delete the marker and flip the audit row.

The window is a ``QQuickView`` loading ``tests/fixtures/qml/basic.qml``. Skipped when the
active Qt binding has no QtQuick.
"""

from __future__ import annotations

import importlib
from collections.abc import Iterator
from pathlib import Path

import pytest

from qtpy_mcp.probe._qt import QT_BINDING
from qtpy_mcp.probe.evidence import VisualRegression
from qtpy_mcp.probe.graphics_qml import GraphicsQmlActions
from qtpy_mcp.probe.interactor import Interactor
from qtpy_mcp.probe.introspector import Introspector
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.screenshotter import Screenshotter

QML_FIXTURE = Path(__file__).parent / "fixtures" / "qml" / "basic.qml"


def _quick_module() -> object | None:
    try:
        return importlib.import_module(f"{QT_BINDING}.QtQuick")
    except ImportError:
        return None


QT5_BINDINGS = ("PySide2", "PyQt5")

pytestmark = [
    pytest.mark.skipif(_quick_module() is None, reason=f"{QT_BINDING}.QtQuick is not installed"),
    # CI (PySide2 and PyQt5, offscreen, no OpenGL) aborts the whole process when a QQuickView is
    # shown. A crash cannot be an xfail, so Qt 5 is skipped until a software backend is verified.
    pytest.mark.skipif(
        QT_BINDING in QT5_BINDINGS,
        reason=f"{QT_BINDING}: showing a QQuickView aborts offscreen in CI (Qt 5, no OpenGL)",
    ),
]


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


def _root_ref(registry: RefRegistry) -> str:
    """Register the QML tree and return the root item's ref (call right before use:
    ``qt_snapshot`` and friends start a new ref generation)."""
    roots = GraphicsQmlActions(registry).qml_items()["roots"]
    return str(roots[0]["ref"])


# ------------------------------------------------------------- works on main today


def test_qt_qml_lists_the_item_tree(registry: RefRegistry, quick_view: object) -> None:
    roots = GraphicsQmlActions(registry).qml_items()["roots"]
    assert roots[0]["objectName"] == "root"
    assert [c["objectName"] for c in roots[0]["children"]] == ["box", "label"]


@pytest.mark.skipif(
    QT_BINDING != "PySide6",
    reason=f"{QT_BINDING}: qt_widget_details on a Quick item corrupts the heap and kills the "
    "process (seen on PyQt6, Linux and Windows); only PySide6 is verified",
)
def test_widget_details_reads_a_quick_item(
    registry: RefRegistry, introspector: Introspector, quick_view: object
) -> None:
    details = introspector.widget_details(_root_ref(registry))
    assert details["objectName"] == "root"


def test_set_property_writes_a_quick_item_property(
    registry: RefRegistry, interactor: Interactor, quick_view: object
) -> None:
    result = interactor.set_property(_root_ref(registry), "opacity", 0.5)
    assert result["ok"] is True


def test_object_tree_walks_from_a_quick_item(
    registry: RefRegistry, introspector: Introspector, quick_view: object
) -> None:
    tree = introspector.object_tree(root_ref=_root_ref(registry))["tree"]
    assert '"box"' in tree
    assert '"label"' in tree


# ------------------------------------------------- documented gaps on main (xfail)


@pytest.mark.xfail(strict=True, reason="qt_snapshot only walks QWidgets: a Quick window is empty")
def test_snapshot_lists_the_quick_window(introspector: Introspector, quick_view: object) -> None:
    assert introspector.snapshot()["widget_count"] > 0


@pytest.mark.xfail(strict=True, reason="qt_find_widget only searches QWidgets, not Quick items")
def test_find_widget_finds_a_quick_item_by_object_name(
    introspector: Introspector, quick_view: object
) -> None:
    assert introspector.find_widget(object_name="box")["count"] == 1


@pytest.mark.xfail(strict=True, reason="qt_list_windows lists top-level widgets only")
def test_list_windows_includes_the_quick_window(
    introspector: Introspector, quick_view: object
) -> None:
    assert introspector.list_windows()["windows"]


@pytest.mark.xfail(
    strict=True, raises=ValueError, reason="qt_screenshot grabs QWidgets only (QWidget.grab)"
)
def test_screenshot_captures_a_quick_item(
    registry: RefRegistry, screenshotter: Screenshotter, quick_view: object
) -> None:
    assert screenshotter.screenshot(ref=_root_ref(registry))["width"] > 0


@pytest.mark.xfail(
    strict=True, raises=ValueError, reason="no-ref screenshot looks for visible top-level widgets"
)
def test_screenshot_of_the_default_window_finds_the_quick_window(
    screenshotter: Screenshotter, quick_view: object
) -> None:
    assert screenshotter.screenshot()["width"] > 0


@pytest.mark.xfail(
    strict=True, raises=ValueError, reason="qt_visual_diff reuses the QWidget-only screenshotter"
)
def test_visual_diff_baselines_a_quick_item(
    registry: RefRegistry,
    visual_regression: VisualRegression,
    evidence_dir: Path,
    quick_view: object,
) -> None:
    assert visual_regression.visual_diff("quick", ref=_root_ref(registry))["match"] is True


@pytest.mark.xfail(
    strict=True, raises=ValueError, reason="qt_click resolves QWidgets only (not a QWidget)"
)
def test_click_reaches_a_quick_item(
    registry: RefRegistry, interactor: Interactor, quick_view: object
) -> None:
    interactor.click(_root_ref(registry))


@pytest.mark.xfail(
    strict=True, raises=ValueError, reason="qt_get_text only reads QWidget text, not Text items"
)
def test_get_text_reads_a_quick_text_item(
    registry: RefRegistry, interactor: Interactor, quick_view: object
) -> None:
    roots = GraphicsQmlActions(registry).qml_items()["roots"]
    label = next(c for c in roots[0]["children"] if c["objectName"] == "label")
    assert interactor.get_text(str(label["ref"]))["text"] == "Hello QML"
