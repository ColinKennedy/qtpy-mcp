"""QQuickWidgets under a window that C++ created must stay usable after the search returns.

Maya's Home screen is a ``QWebEngineView`` whose ``QQuickWidget`` child (and the Variant Editor's)
is created in C++. PySide ties the wrapper that ``findChildren`` returns to the wrapper of the
window it was called on. Nobody in Python holds a C++-created window, so that wrapper was freed
when the search loop moved on and every widget found under it turned into "Internal C++ object
(QQuickWidget) already deleted": ``qt_find_widget`` with ``visible_only=true`` then failed for
every query in Maya.

A combo box's popup is a window C++ creates, so it stands in for the host window here and
``QAbstractItemView`` for the Quick widget class.
"""

from __future__ import annotations

import gc
from types import SimpleNamespace

import pytest

from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._qt import QtWidgets

pytestmark = pytest.mark.qt


def test_widgets_under_a_window_created_by_cpp_stay_valid(
    qapp: QtWidgets.QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Widgets under a window created by cpp stay valid."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    combo = QtWidgets.QComboBox()
    combo.addItems(["a", "b"])
    combo.show()
    # Qt 5 creates the popup window lazily: open it so a window C++ made exists on every binding.
    combo.showPopup()
    combo.hidePopup()
    qapp.processEvents()
    real_top_level_widgets = QtWidgets.QApplication.topLevelWidgets

    def only_the_popup() -> list[QtWidgets.QWidget]:
        # Like Maya's Home window: a window C++ made, with no Python object holding it.
        """List the top-level widgets without the combo box."""
        return [top for top in real_top_level_widgets() if top is not combo]

    monkeypatch.setattr(QtWidgets.QApplication, "topLevelWidgets", only_the_popup)
    monkeypatch.setattr(
        _quick, "_quickwidgets_module", lambda: SimpleNamespace(QQuickWidget=QtWidgets.QScrollBar)
    )
    gc.collect()

    found = _quick.quick_widgets()
    gc.collect()

    try:
        assert found, "the combo box popup has scroll bars"
        assert all(_quick.is_alive(widget) for widget in found)
    finally:
        monkeypatch.undo()
        combo.close()
        combo.deleteLater()
        qapp.processEvents()
        _quick.quick_widgets()  # drops what the search kept for the popup
