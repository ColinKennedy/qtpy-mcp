"""A host's own ``QMainWindow`` subclass whose PySide wrapper is a plain ``QWidget``.

Maya's main window is a C++ ``TmainWindow`` that PySide has no type for, so shiboken returns a
``QWidget`` wrapper: ``isinstance(w, QMainWindow)`` is false although Qt knows the class chain.
``FakeHostMainWindow`` reproduces that exactly: a ``QWidget`` that answers ``inherits`` like a
main window and owns a menu bar and a status bar as direct children.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from qtpy_mcp.probe._qt import QtWidgets
from qtpy_mcp.probe.layout_inspector import LayoutInspector
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.screenshotter import Screenshotter
from qtpy_mcp.probe.widget_actions import WidgetActions
from qtpy_mcp.probe.window_control import WindowControl


class FakeHostMainWindow(QtWidgets.QWidget):
    """A plain widget that claims to be a ``QMainWindow``."""

    def inherits(self, classname: str) -> bool:
        """Also claim to be a ``QMainWindow``."""
        return classname == "QMainWindow" or super().inherits(classname)


@pytest.fixture
def host_window(qapp: QtWidgets.QApplication) -> Iterator[FakeHostMainWindow]:
    """A wrapperless host main window."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    window = FakeHostMainWindow()
    window.setObjectName("HostWindow")
    bar = QtWidgets.QMenuBar(window)
    create = QtWidgets.QMenu("Create", window)  # parented, so C++ owns it on every binding
    bar.addMenu(create)
    create.addAction("Cube").setObjectName("cube")
    QtWidgets.QStatusBar(window).showMessage("Ready")
    window.resize(300, 200)
    window.show()
    qapp.processEvents()
    assert not isinstance(window, QtWidgets.QMainWindow)

    yield window
    window.close()


def test_menu_path_default_root_finds_the_host_menu_bar(
    registry: RefRegistry, host_window: FakeHostMainWindow
) -> None:
    """Menu path default root finds the host menu bar."""
    listing = WidgetActions(registry).menu_path("Create", action="list")

    assert ["Cube"] == [item["text"] for item in listing["items"]]


def test_menu_path_triggers_through_the_host_window_ref(
    registry: RefRegistry, host_window: FakeHostMainWindow
) -> None:
    """Menu path triggers through the host window ref."""
    triggered: list[bool] = []
    host_window.findChild(QtWidgets.QMenuBar).actions()[0].menu().actions()[0].triggered.connect(
        lambda: triggered.append(True)
    )

    reply = WidgetActions(registry).menu_path("Create > Cube", ref=registry.register(host_window))

    assert "Cube" == reply["text"]
    assert [True] == triggered


def test_status_reads_the_host_status_bar(
    registry: RefRegistry, host_window: FakeHostMainWindow
) -> None:
    """Status reads the host status bar."""
    assert "Ready" == WidgetActions(registry).read_hint("status")["text"]


def test_dock_refuses_the_host_window_clearly(
    registry: RefRegistry, host_window: FakeHostMainWindow
) -> None:
    """Dock refuses the host window clearly."""
    control = WindowControl(registry, LayoutInspector(registry), Screenshotter(registry))

    with pytest.raises(ValueError, match="Python wrapper is a plain QWidget"):
        control.dock("list", registry.register(host_window))
