"""Regression: a default click on a stretched check box must land where Qt reacts to it.

Found by the real-app suite: ``QCheckBox`` only reacts on its indicator and label, so the
widget center of one stretched across a grid cell is a click that does nothing.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from qtpy_mcp.probe._qt import QtWidgets
from qtpy_mcp.probe._targets import default_point
from qtpy_mcp.probe.interactor import Interactor
from qtpy_mcp.probe.ref_registry import RefRegistry

pytestmark = pytest.mark.qt


@pytest.fixture
def wide_checkbox(qapp: QtWidgets.QApplication) -> Iterator[QtWidgets.QCheckBox]:
    """Show a checkbox much wider than its clickable area."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    host = QtWidgets.QWidget()
    layout = QtWidgets.QVBoxLayout(host)
    box = QtWidgets.QCheckBox("I agree")
    layout.addWidget(box)
    layout.addStretch()
    host.resize(600, 200)
    host.show()
    qapp.processEvents()

    yield box
    host.close()
    qapp.processEvents()


def test_default_point_is_inside_the_clickable_area(wide_checkbox: QtWidgets.QCheckBox) -> None:
    """Default point is inside the clickable area."""
    assert not wide_checkbox.hitButton(wide_checkbox.rect().center()), "fixture is not wide"
    assert wide_checkbox.hitButton(default_point(wide_checkbox))


def test_click_without_position_toggles_a_wide_checkbox(wide_checkbox: QtWidgets.QCheckBox) -> None:
    """Click without position toggles a wide checkbox."""
    registry = RefRegistry()
    ref = registry.register(wide_checkbox)
    Interactor(registry).click(ref)
    assert wide_checkbox.isChecked()


def test_push_button_still_clicks_at_its_center(qapp: QtWidgets.QApplication) -> None:
    """Push button still clicks at its center."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    button = QtWidgets.QPushButton("Go")
    button.resize(100, 30)
    assert default_point(button) == button.rect().center()
