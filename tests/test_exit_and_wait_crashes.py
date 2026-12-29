"""Native-crash regressions, checked through the exit code of a fresh interpreter.

* ``describe_layout`` (and the accessibility tab-order check) once ended in an access violation
  at interpreter exit under PySide2 5.15: ``nextInFocusChain()`` returned the Python-owned
  window, which PySide2 hands to C++ while leaking a reference. ``focus_chain`` never asks for
  that link.
* ``diff_images`` built a ``QImage`` over a temporary buffer that was freed before the copy.
* A wait/poll loop must survive its target (widget, QObject or Qt Quick item) being destroyed
  from a timer while ``processEvents`` runs.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from qtpy_mcp.probe._qt import QtWidgets, focus_chain
from tests.native_crash_support import run_native_case
from tests.qml_core_support import has_quick

pytestmark = pytest.mark.qt

FIXTURES = Path(__file__).resolve().parent / "fixtures"


WIDGET_WAITS = [
    "widget_wait_for_enabled",
    "widget_wait_for_property",
    "widget_expect_text",
    "widget_expect_property",
    "widget_wait_until_signal",
    "widget_wait_until_animation",
    "widget_auto_wait",
]
QML_WAITS = [
    "qml_wait_for_exists",
    "qml_wait_for_property",
    "qml_expect_property",
    "qml_expect_text",
    "qml_expect_visible",
    "qml_wait_until_animation",
    "qml_wait_until_signal",
    "qml_auto_wait",
]


@pytest.mark.parametrize("scenario", ["describe_layout", "accessibility_audit", "diff_images"])
def test_interpreter_exits_cleanly_after_the_call(scenario: str) -> None:
    """Interpreter exits cleanly after the call."""
    proc = run_native_case(FIXTURES / "exit_clean.py", scenario, require_return=True)
    assert proc.stdout.strip().endswith("done")


def _assert_wait_survives(scenario: str, exit_mode: str = "immediate") -> None:
    proc = run_native_case(
        FIXTURES / "wait_stress.py", scenario, exit_mode, require_return=exit_mode == "normal"
    )
    reply = json.loads(proc.stdout.strip().splitlines()[-1])
    assert reply["scenario"] == scenario


@pytest.mark.parametrize("scenario", WIDGET_WAITS)
def test_widget_waits_survive_the_target_being_deleted(scenario: str) -> None:
    """Widget waits survive the target being deleted."""
    _assert_wait_survives(scenario)


@pytest.mark.skipif(not has_quick(), reason="binding has no QtQuick/QtQml/QtQuickWidgets")
@pytest.mark.parametrize("scenario", QML_WAITS)
@pytest.mark.parametrize("exit_mode", ["immediate", "normal"])
def test_qml_waits_survive_the_item_being_destroyed(scenario: str, exit_mode: str) -> None:
    """QML waits survive the item being destroyed."""
    _assert_wait_survives(scenario, exit_mode)


# wanna-split: ignore[WS204]
def test_focus_chain_lists_the_window_then_every_widget_once(
    qapp: QtWidgets.QApplication,
) -> None:
    """Focus chain lists the window then every widget once."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    window = QtWidgets.QWidget()
    layout = QtWidgets.QVBoxLayout(window)
    kids = [QtWidgets.QPushButton(str(i)) for i in range(4)]

    for kid in kids:
        layout.addWidget(kid)

    window.show()
    qapp.processEvents()

    chain = focus_chain(window)

    assert chain[0] is window
    assert len(chain) == len({id(w) for w in chain}) == 1 + len(kids)
    assert {id(w) for w in chain[1:]} == {id(k) for k in kids}
    window.close()


def test_focus_chain_skips_nested_windows(qapp: QtWidgets.QApplication) -> None:
    """Focus chain skips nested windows."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    window = QtWidgets.QWidget()
    QtWidgets.QVBoxLayout(window).addWidget(QtWidgets.QPushButton("in main"))
    dialog = QtWidgets.QDialog(window)
    QtWidgets.QVBoxLayout(dialog).addWidget(QtWidgets.QPushButton("in dialog"))
    window.show()
    dialog.show()
    qapp.processEvents()

    chain = focus_chain(window)

    assert dialog not in chain
    assert 2 == len(chain)
    dialog.close()
    window.close()
