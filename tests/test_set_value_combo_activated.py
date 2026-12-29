"""``qt_set_value`` on a combo box must look like a user's pick to the app.

Maya's ``cmds.optionMenu(changeCommand=...)`` and much app code listen to ``activated`` (emitted
only for user picks), not ``currentIndexChanged``; setting the index alone left them blind.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from qtpy_mcp.probe._qt import QtWidgets
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.widget_actions import WidgetActions


@pytest.fixture
def combo(qapp: QtWidgets.QApplication) -> Iterator[QtWidgets.QComboBox]:
    """A shown combo box with three items."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    box = QtWidgets.QComboBox()
    box.addItems(["alpha", "beta", "gamma"])
    box.show()
    qapp.processEvents()

    yield box
    box.close()
    qapp.processEvents()


def test_set_value_emits_activated_like_a_user_pick(
    registry: RefRegistry, combo: QtWidgets.QComboBox
) -> None:
    """Set value emits activated like a user pick."""
    picked: list[tuple[int, str]] = []
    combo.activated.connect(lambda index: picked.append((index, combo.itemText(index))))
    texts: list[str] = []
    combo.textActivated.connect(texts.append)
    ref = str(registry.register(combo))

    WidgetActions(registry).set_value(ref, "gamma")
    WidgetActions(registry).set_value(ref, 1)

    assert [(2, "gamma"), (1, "beta")] == picked
    assert ["gamma", "beta"] == texts


def test_set_value_to_the_current_item_emits_nothing(
    registry: RefRegistry, combo: QtWidgets.QComboBox
) -> None:
    """Set value to the current item emits nothing."""
    picked: list[int] = []
    combo.activated.connect(picked.append)
    ref = str(registry.register(combo))

    WidgetActions(registry).set_value(ref, "alpha")

    assert [] == picked
