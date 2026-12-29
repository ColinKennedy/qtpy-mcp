"""Clicking a temporary control indicator must preserve the scene's wrappers."""

import gc
import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._qt import QtCore, QtWidgets, native
from qtpy_mcp.probe._quick_protocols import QuickWindowLike
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.widget_actions import WidgetActions
from tests.qml_core_support import has_quick, pump

os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")
pytestmark = [pytest.mark.qt, pytest.mark.skipif(not has_quick(), reason="Qt Quick unavailable")]


@pytest.fixture
def control_window(qapp: QtWidgets.QApplication) -> Iterator[QuickWindowLike]:
    """A window showing the control indicator fixture."""
    engine = native("QtQml").QQmlApplicationEngine()
    path = Path(__file__).parent / "fixtures" / "qml" / "control_indicator_lifetime.qml"
    engine.load(QtCore.QUrl.fromLocalFile(str(path.resolve())))
    roots = engine.rootObjects()
    assert 1 == len(roots)
    window = roots[0]
    assert _quick.is_quick_window(window)
    pump(100)

    yield window
    engine.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    qapp.processEvents()


def test_spinbox_indicator_does_not_invalidate_the_window(control_window: QuickWindowLike) -> None:
    """Spinbox indicator does not invalidate the window."""
    spin = _quick.as_qobject(control_window).findChild(QtCore.QObject, "lifetimeSpin")
    assert spin is not None
    registry = RefRegistry()
    actions = WidgetActions(registry)
    ref = registry.register(spin)

    for goal in (5, 4, 7, 2):
        result = actions.set_value(ref, goal)
        assert result["ok"]
        gc.collect()
        assert _quick.is_alive(control_window), "set_value invalidated the window wrapper"
        assert spin.property("value") == goal
        field = _quick.as_qobject(control_window).findChild(QtCore.QObject, "survivingField")
        assert field is not None
        assert "still alive" == field.property("text")
