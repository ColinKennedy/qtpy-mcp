"""Auto-wait, qt_expect and qt_wait_until against real widgets (needs Qt; offscreen)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import TypedDict
from unittest.mock import patch

import pytest

from qtpy_mcp.probe._qt import QtCore, QtGui, QtWidgets
from qtpy_mcp.probe.expectations import (
    AutoWaiter,
    Expectations,
    Waiter,
    _AutoWaitTimeout,
    _ExpectationError,
    _WaitTimeout,
)
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.screenshotter import Screenshotter

pytestmark = pytest.mark.qt


class _Ui(TypedDict):
    """The window under test and its widgets."""

    win: QtWidgets.QWidget
    button: QtWidgets.QPushButton
    check: QtWidgets.QCheckBox
    line: QtWidgets.QLineEdit
    combo: QtWidgets.QComboBox


@pytest.fixture
def ui(qapp: QtWidgets.QApplication) -> Iterator[_Ui]:
    """Show a window with widgets to assert on."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    win = QtWidgets.QWidget()
    win.setWindowTitle("Expect Test")
    layout = QtWidgets.QVBoxLayout(win)
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    button = QtWidgets.QPushButton("Click me")
    button.setObjectName("theButton")
    check = QtWidgets.QCheckBox("Check me")
    check.setObjectName("theCheck")
    line = QtWidgets.QLineEdit("hello")
    line.setObjectName("theLine")
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    combo = QtWidgets.QComboBox()
    combo.addItems(["a", "b", "c"])
    combo.setObjectName("theCombo")
    layout.addWidget(button)
    layout.addWidget(check)
    layout.addWidget(line)
    layout.addWidget(combo)
    win.resize(220, 180)
    win.show()
    qapp.processEvents()

    yield {"win": win, "button": button, "check": check, "line": line, "combo": combo}
    win.close()
    qapp.processEvents()


# --------------------------------------------------------------------- AutoWaiter


def test_auto_wait_ignores_non_action_methods(
    registry: RefRegistry, screenshotter: Screenshotter
) -> None:
    """Auto wait ignores non action methods."""
    waiter = AutoWaiter(registry, screenshotter)
    # set_property deliberately bypasses the UI: no auto-wait, even with a bogus ref.
    waiter.ensure_ready("set_property", {"ref": "does-not-exist"})


def test_auto_wait_ignores_unresolvable_ref(
    registry: RefRegistry, screenshotter: Screenshotter
) -> None:
    """Auto wait ignores unresolvable ref."""
    waiter = AutoWaiter(registry, screenshotter)
    # Not a registered ref: let the real action method report "not found".
    waiter.ensure_ready("click", {"ref": "w999"})


def test_auto_wait_passes_immediately_when_already_ready(
    qapp: QtWidgets.QApplication, ui: _Ui, registry: RefRegistry, screenshotter: Screenshotter
) -> None:
    """Auto wait passes immediately when already ready."""
    ref = registry.register(ui["button"])
    AutoWaiter(registry, screenshotter).ensure_ready("click", {"ref": ref})


# wanna-split: ignore[WS204]
def test_auto_wait_times_out_with_screenshot_attached(
    qapp: QtWidgets.QApplication, ui: _Ui, registry: RefRegistry, screenshotter: Screenshotter
) -> None:
    """Auto wait times out with screenshot attached."""
    ui["button"].hide()
    qapp.processEvents()
    ref = registry.register(ui["button"])
    waiter = AutoWaiter(registry, screenshotter)

    with pytest.raises(_AutoWaitTimeout) as exc_info:
        waiter.ensure_ready("click", {"ref": ref, "wait_timeout_ms": 150})

    message = str(exc_info.value)
    assert "not visible" in message
    assert ref in message
    assert "data:image/jpeg;base64," in message


def test_auto_wait_succeeds_once_widget_becomes_visible(
    qapp: QtWidgets.QApplication, ui: _Ui, registry: RefRegistry, screenshotter: Screenshotter
) -> None:
    """Auto wait succeeds once widget becomes visible."""
    ui["button"].hide()
    qapp.processEvents()
    ref = registry.register(ui["button"])
    QtCore.QTimer.singleShot(40, ui["button"].show)
    AutoWaiter(registry, screenshotter).ensure_ready("click", {"ref": ref, "wait_timeout_ms": 2000})
    assert ui["button"].isVisible()


def test_auto_wait_times_out_when_disabled(
    qapp: QtWidgets.QApplication, ui: _Ui, registry: RefRegistry, screenshotter: Screenshotter
) -> None:
    """Auto wait times out when disabled."""
    ui["button"].setEnabled(False)
    ref = registry.register(ui["button"])
    waiter = AutoWaiter(registry, screenshotter)

    with pytest.raises(_AutoWaitTimeout) as exc_info:
        waiter.ensure_ready("click", {"ref": ref, "wait_timeout_ms": 120})

    assert "disabled" in str(exc_info.value)


def test_auto_wait_checks_drag_source_dict(
    qapp: QtWidgets.QApplication, ui: _Ui, registry: RefRegistry, screenshotter: Screenshotter
) -> None:
    """Auto wait checks drag source dict."""
    ui["button"].hide()
    qapp.processEvents()
    ref = registry.register(ui["button"])
    waiter = AutoWaiter(registry, screenshotter)

    with pytest.raises(_AutoWaitTimeout):
        waiter.ensure_ready("drag", {"source": {"ref": ref}, "wait_timeout_ms": 80})


def test_auto_wait_zero_timeout_disables_wait(
    ui: _Ui, registry: RefRegistry, screenshotter: Screenshotter
) -> None:
    """Auto wait zero timeout disables wait."""
    ui["button"].hide()
    ref = registry.register(ui["button"])
    # wait_timeout_ms=0 means "don't auto-wait at all" — returns immediately, no exception.
    AutoWaiter(registry, screenshotter).ensure_ready("click", {"ref": ref, "wait_timeout_ms": 0})


# --------------------------------------------------------------------- Expectations


def test_expect_text_equals(ui: _Ui, registry: RefRegistry) -> None:
    """Expect text equals."""
    ref = registry.register(ui["line"])
    result = Expectations(registry).expect(ref, "text", expected="hello")
    assert {"ok": True, "ref": ref, "kind": "text", "actual": "hello"} == result


def test_expect_text_contains(ui: _Ui, registry: RefRegistry) -> None:
    """Expect text contains."""
    ref = registry.register(ui["line"])
    result = Expectations(registry).expect(ref, "text", expected="ell", mode="contains")
    assert result["ok"]


# wanna-split: ignore[WS204]
def test_expect_text_mismatch_has_readable_diff(ui: _Ui, registry: RefRegistry) -> None:
    """Expect text mismatch has readable diff."""
    ref = registry.register(ui["line"])

    with pytest.raises(_ExpectationError) as exc_info:
        Expectations(registry).expect(ref, "text", expected="goodbye")

    message = str(exc_info.value)
    assert "expected" in message
    assert "actual" in message
    assert "goodbye" in message
    assert "hello" in message


def test_expect_enabled_defaults_true(ui: _Ui, registry: RefRegistry) -> None:
    """Expect enabled defaults true."""
    ref = registry.register(ui["button"])
    assert Expectations(registry).expect(ref, "enabled")["ok"]


def test_expect_visible_negate(ui: _Ui, registry: RefRegistry) -> None:
    """Expect visible negate."""
    ui["button"].hide()
    ref = registry.register(ui["button"])
    assert Expectations(registry).expect(ref, "visible", negate=True)["ok"]


def test_expect_checked(ui: _Ui, registry: RefRegistry) -> None:
    """Expect checked."""
    ui["check"].setChecked(True)
    ref = registry.register(ui["check"])
    assert Expectations(registry).expect(ref, "checked")["ok"]


def test_expect_focused(qapp: QtWidgets.QApplication, ui: _Ui, registry: RefRegistry) -> None:
    """Expect focused."""
    ui["line"].setFocus()
    qapp.processEvents()
    ref = registry.register(ui["line"])
    assert Expectations(registry).expect(ref, "focused")["ok"]


def test_expect_count(ui: _Ui, registry: RefRegistry) -> None:
    """Expect count."""
    ref = registry.register(ui["combo"])
    assert Expectations(registry).expect(ref, "count", expected=3)["ok"]


def test_expect_geometry_within_tolerance(ui: _Ui, registry: RefRegistry) -> None:
    """Expect geometry within tolerance."""
    ref = registry.register(ui["button"])
    rect = ui["button"].geometry()
    result = Expectations(registry).expect(
        ref, "geometry", expected={"width": rect.width() + 1}, tolerance=2
    )
    assert result["ok"]


def test_expect_property(ui: _Ui, registry: RefRegistry) -> None:
    """Expect property."""
    ref = registry.register(ui["button"])
    result = Expectations(registry).expect(
        ref, "property", property_name="text", expected="Click me"
    )
    assert result["ok"]


def test_expect_model_data(ui: _Ui, registry: RefRegistry) -> None:
    """Expect model data."""
    ref = registry.register(ui["combo"])
    result = Expectations(registry).expect(ref, "model_data", row=1, expected="b")
    assert result["ok"]


def test_expect_retries_until_match_or_timeout(
    qapp: QtWidgets.QApplication, ui: _Ui, registry: RefRegistry
) -> None:
    """Expect retries until match or timeout."""
    ui["check"].setChecked(False)
    QtCore.QTimer.singleShot(40, lambda: ui["check"].setChecked(True))
    ref = registry.register(ui["check"])
    result = Expectations(registry).expect(ref, "checked", timeout_ms=1000)
    assert result["ok"]


def test_expect_unknown_kind_rejected(ui: _Ui, registry: RefRegistry) -> None:
    """Expect unknown kind rejected."""
    ref = registry.register(ui["line"])

    with pytest.raises(ValueError, match="kind must be one of"):
        Expectations(registry).expect(ref, "not-a-kind")


def test_expect_unresolvable_ref_fails(registry: RefRegistry) -> None:
    """Expect unresolvable ref fails."""
    with pytest.raises(_ExpectationError):
        Expectations(registry).expect("w999", "visible")


def test_expect_property_requires_property_name(ui: _Ui, registry: RefRegistry) -> None:
    """Expect property requires property name."""
    ref = registry.register(ui["button"])

    with pytest.raises(ValueError, match="property_name"):
        Expectations(registry).expect(ref, "property")


# wanna-split: ignore[WS201]
def test_expect_visible_wrong_object_type(registry: RefRegistry) -> None:
    """Expect visible wrong object type."""
    obj = QtCore.QObject()
    ref = registry.register(obj)

    with pytest.raises(ValueError, match="isVisible"):
        Expectations(registry).expect(ref, "visible")


# --------------------------------------------------------------------- Waiter


def test_wait_until_unknown_condition(registry: RefRegistry) -> None:
    """Wait until unknown condition."""
    with pytest.raises(ValueError, match="condition must be one of"):
        Waiter(registry).wait_until("not-a-condition")


def test_wait_until_no_qapplication_rejected() -> None:
    """Wait until no qapplication rejected."""
    # Fresh registry with no Qt call made; QApplication.instance() still exists in-process
    # during the suite, so cover the explicit guard directly instead.

    with (
        patch("qtpy_mcp.probe.expectations._QApplication.instance", return_value=None),
        pytest.raises(ValueError, match="No QApplication running"),
    ):
        Waiter(RefRegistry()).wait_until("event_loop_idle")


# wanna-split: ignore[WS201]
def test_wait_until_window_appears(qapp: QtWidgets.QApplication, registry: RefRegistry) -> None:
    """Wait until window appears."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    win = QtWidgets.QWidget()
    win.setWindowTitle("Appears Later")
    QtCore.QTimer.singleShot(40, win.show)

    try:
        result = Waiter(registry).wait_until(
            "window_appears", timeout_ms=2000, window_title="Appears Later"
        )
        assert result["ok"]
        assert "ref" in result
    finally:
        win.close()
        qapp.processEvents()


def test_wait_until_window_closes(qapp: QtWidgets.QApplication, registry: RefRegistry) -> None:
    """Wait until window closes."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    win = QtWidgets.QWidget()
    win.setWindowTitle("Closes Later")
    win.show()
    qapp.processEvents()
    QtCore.QTimer.singleShot(40, win.close)
    result = Waiter(registry).wait_until(
        "window_closes", timeout_ms=2000, window_title="Closes Later"
    )
    assert result["ok"]


def test_wait_until_dialog_appears_ignores_plain_windows(
    qapp: QtWidgets.QApplication, registry: RefRegistry
) -> None:
    """Wait until dialog appears ignores plain windows."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    win = QtWidgets.QWidget()
    win.setWindowTitle("Plain Window")
    win.show()
    qapp.processEvents()

    try:
        with pytest.raises(_WaitTimeout):
            Waiter(registry).wait_until(
                "dialog_appears", timeout_ms=150, window_title="Plain Window"
            )
    finally:
        win.close()
        qapp.processEvents()


# wanna-split: ignore[WS201]
def test_wait_until_busy_cursor_ends(qapp: QtWidgets.QApplication, registry: RefRegistry) -> None:
    """Wait until busy cursor ends."""
    QtWidgets.QApplication.setOverrideCursor(QtGui.QCursor())
    QtCore.QTimer.singleShot(40, QtWidgets.QApplication.restoreOverrideCursor)

    try:
        result = Waiter(registry).wait_until("busy_cursor_ends", timeout_ms=2000)
        assert result["ok"]
    finally:
        if QtWidgets.QApplication.overrideCursor() is not None:
            QtWidgets.QApplication.restoreOverrideCursor()


# wanna-split: ignore[WS201]
def test_wait_until_animation_finished(qapp: QtWidgets.QApplication, registry: RefRegistry) -> None:
    """Wait until animation finished."""
    anim = QtCore.QVariantAnimation()
    anim.setDuration(60)
    anim.setStartValue(0)
    anim.setEndValue(1)
    ref = registry.register(anim)
    anim.start()
    result = Waiter(registry).wait_until("animation_finished", ref=ref, timeout_ms=2000)
    assert result["ok"]


def test_wait_until_animation_finished_requires_ref(registry: RefRegistry) -> None:
    """Wait until animation finished requires ref."""
    with pytest.raises(ValueError, match="ref is required"):
        Waiter(registry).wait_until("animation_finished")


def test_wait_until_event_loop_idle(qapp: QtWidgets.QApplication, registry: RefRegistry) -> None:
    """Wait until event loop idle."""
    result = Waiter(registry).wait_until("event_loop_idle", timeout_ms=2000, idle_ms=30)
    assert result["ok"]


def test_wait_until_signal_emitted(
    qapp: QtWidgets.QApplication, ui: _Ui, registry: RefRegistry
) -> None:
    """Wait until signal emitted."""
    ref = registry.register(ui["button"])
    QtCore.QTimer.singleShot(40, ui["button"].click)
    result = Waiter(registry).wait_until(
        "signal_emitted", ref=ref, signal_name="clicked", timeout_ms=2000
    )
    assert result["ok"]


def test_wait_until_signal_emitted_requires_ref_and_signal_name(registry: RefRegistry) -> None:
    """Wait until signal emitted requires ref and signal name."""
    with pytest.raises(ValueError, match="ref and signal_name"):
        Waiter(registry).wait_until("signal_emitted")


def test_wait_until_signal_emitted_unknown_signal(ui: _Ui, registry: RefRegistry) -> None:
    """Wait until signal emitted unknown signal."""
    ref = registry.register(ui["button"])

    with pytest.raises(ValueError, match="has no signal"):
        Waiter(registry).wait_until(
            "signal_emitted", ref=ref, signal_name="notASignal", timeout_ms=100
        )


def test_wait_until_times_out(registry: RefRegistry) -> None:
    """Wait until times out."""
    with pytest.raises(_WaitTimeout):
        Waiter(registry).wait_until("window_appears", timeout_ms=100, window_title="nope-nope-nope")
