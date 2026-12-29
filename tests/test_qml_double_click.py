"""``double_click`` / ``triple_click`` on a Qt Quick Button and MouseArea in every kind of host.

(``tests/fixtures/qml/double_click.qml``, Basic style): a ``QQuickWidget`` (also minimized) and a
``QQuickView``. The ``QQuickWidget`` once got only the double-click event, so the Button stayed
pressed and its ``clicked`` never fired.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from dataclasses import dataclass

import pytest

os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

from qtpy_mcp.probe._qt import QtCore, QtGui, QtWidgets, native
from qtpy_mcp.probe.mouse import MouseInput
from qtpy_mcp.probe.ref_registry import RefRegistry
from tests.test_qml_input import FIXTURES, QtQuick, _destroy


@dataclass
class Host:
    """A double-click scene in one kind of host."""

    root: QtCore.QObject
    reg: RefRegistry
    mouse: MouseInput

    def ref(self, name: str) -> str:
        """Register the named object and return its ref."""
        item = self.root.findChild(QtCore.QObject, name)
        assert item is not None, name

        return self.reg.register(item)

    def counts(self) -> dict[str, int]:
        """The click counters of the scene."""
        names = ("clicks", "doubleClicks", "areaClicks", "areaDoubleClicks", "presses", "releases")

        return {name: int(self.root.property(name)) for name in names}


def _show(widget: QtWidgets.QWidget | QtGui.QWindow, qapp: QtWidgets.QApplication) -> None:
    widget.resize(320, 300)
    widget.show()
    native("QtTest").QTest.qWaitForWindowExposed(widget)
    qapp.processEvents()


@pytest.fixture(params=["quickwidget", "quickwidget-minimized", "quickview"])
def host(request: pytest.FixtureRequest, qapp: QtWidgets.QApplication) -> Iterator[Host]:
    """The window hosting the QML scene under test."""
    url = QtCore.QUrl.fromLocalFile(str(FIXTURES / "double_click.qml"))

    if request.param == "quickview":
        window = QtQuick.QQuickView()
        window.setSource(url)
        _show(window, qapp)
    else:
        # NOTE: test fixture widget; a tooltip would change what the tools under test see.
        window = native("QtQuickWidgets").QQuickWidget()
        window.setSource(url)
        _show(window, qapp)

        if request.param == "quickwidget-minimized":
            window.showMinimized()
            qapp.processEvents()

    root = window.rootObject()
    reg = RefRegistry()

    yield Host(root, reg, MouseInput(reg))
    _destroy(qapp, window)


def _pressed(host: Host, name: str) -> bool:
    item = host.root.findChild(QtCore.QObject, name)
    assert item is not None

    return bool(item.property("down"))


def _expect_completed_double_click(counts: dict[str, int], host: Host) -> None:
    """Expect completed double click."""
    assert 1 == counts["doubleClicks"]
    assert counts["clicks"] >= 1, "the first press and release of the double click is a click"
    assert not _pressed(host, "dblButton"), "the button is left pressed"


def test_double_click_a_button_clicks_then_double_clicks_and_releases(host: Host) -> None:
    """Double click a button clicks then double clicks and releases."""
    host.mouse.mouse(host.ref("dblButton"), action="double_click", force=True)
    counts = host.counts()
    _expect_completed_double_click(counts, host)


def _expect_balanced_area_clicks(counts: dict[str, int]) -> None:
    """Expect balanced area clicks."""
    assert 1 == counts["areaDoubleClicks"]
    assert counts["areaClicks"] >= 1
    assert counts["presses"] == counts["releases"]


def test_double_click_a_mouse_area_balances_presses_and_releases(host: Host) -> None:
    """Double click a mouse area balances presses and releases."""
    host.mouse.mouse(host.ref("dblArea"), action="double_click", force=True)
    counts = host.counts()
    _expect_balanced_area_clicks(counts)


def test_a_click_after_a_double_click_is_a_normal_click(host: Host) -> None:
    """A click after a double click is a normal click."""
    host.mouse.mouse(host.ref("dblButton"), action="double_click", force=True)
    before = host.counts()["clicks"]
    host.mouse.mouse(host.ref("dblButton"), action="click", force=True)
    assert host.counts()["clicks"] == before + 1
    assert not _pressed(host, "dblButton")


def test_triple_click_leaves_nothing_pressed(host: Host) -> None:
    """Triple click leaves nothing pressed."""
    host.mouse.mouse(host.ref("dblArea"), action="triple_click", force=True)
    counts = host.counts()
    assert counts["presses"] == counts["releases"]
    assert counts["areaClicks"] >= 2
