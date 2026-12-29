"""Standalone stress: probe wait/poll loops whose target is destroyed mid-wait.

Run ``python wait_stress.py <scenario>`` with faulthandler on. A timer destroys the target
(a widget, a QObject, or a Qt Quick item whose Loader/Repeater goes away) while a probe wait
loop is polling it through ``processEvents``. A native crash exits non-zero; otherwise one JSON
line ``{"scenario": ..., "outcome": ...}`` is printed. Not collected by pytest.
"""

from __future__ import annotations

import faulthandler
import gc
import importlib
import json
import logging
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from qtpy_mcp.probe._qt import QT_BINDING, QtCore, QtWidgets, native
from qtpy_mcp.probe.expectations import AutoWaiter, Expectations, Waiter
from qtpy_mcp.probe.interactor import Interactor
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.screenshotter import Screenshotter

QML = Path(__file__).resolve().parent / "qml" / "wait_destroy.qml"
DESTROY_MS = 100
TIMEOUT_MS = 700
EXPECTED_FAILURES = (ValueError, RuntimeError, TimeoutError, AssertionError)
logger = logging.getLogger(__name__)


SCENARIOS: dict[str, Callable[[RefRegistry], str]] = {}


_DELETERS = {
    "PySide2": "shiboken2",
    "PySide6": "shiboken6",
    "PyQt5": "PyQt5.sip",
    "PyQt6": "PyQt6.sip",
}


_VIEW: list[QuickViewLike] = []


class QuickViewLike(Protocol):
    """The parts of a Qt Quick view that the scenarios use."""

    def rootObject(self) -> QtCore.QObject:
        """Return the root item of the scene."""
        ...

    def close(self) -> bool:
        """Close the view."""
        ...

    def deleteLater(self) -> None:
        """Schedule the view for deletion."""
        ...


def _scenario(fn: Callable[[RefRegistry], str]) -> Callable[[RefRegistry], str]:
    SCENARIOS[fn.__name__] = fn

    return fn


def _delete(obj: QtCore.QObject) -> None:
    """Delete the C++ object now, the way ``delete`` in C++ would."""
    module = importlib.import_module(_DELETERS[QT_BINDING])
    module.delete(obj)


def _doom(obj: QtCore.QObject) -> None:
    QtCore.QTimer.singleShot(DESTROY_MS, lambda: _delete(obj))


def _outcome(call: Callable[[], object]) -> str:
    try:
        call()
    except EXPECTED_FAILURES as exc:
        logger.debug("Wait operation %r ended after target destruction: '%s'", call, exc)

        return type(exc).__name__

    return "ok"


# --------------------------------------------------------------------------- widgets
def _widget(registry: RefRegistry) -> tuple[QtWidgets.QPushButton, str]:
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    button = QtWidgets.QPushButton("doomed")
    button.setObjectName("doomed")
    button.show()
    QtWidgets.QApplication.processEvents()
    ref = registry.register(button)
    registry.hold(button)
    _doom(button)

    return button, ref


@_scenario
def widget_wait_for_enabled(registry: RefRegistry) -> str:
    """Delete a widget while waiting for it to be enabled."""
    button, ref = _widget(registry)
    button.setEnabled(False)  # never true, so the wait polls until the widget is deleted

    return _outcome(
        lambda: Interactor(registry).wait_for("enabled", ref=ref, timeout_ms=TIMEOUT_MS)
    )


@_scenario
def widget_wait_for_property(registry: RefRegistry) -> str:
    """Delete a widget while waiting for a property value."""
    _button, ref = _widget(registry)

    return _outcome(
        lambda: Interactor(registry).wait_for(
            "property_equals", ref=ref, property_name="text", value="never", timeout_ms=TIMEOUT_MS
        )
    )


@_scenario
def widget_expect_text(registry: RefRegistry) -> str:
    """Delete a widget while expecting its text."""
    _button, ref = _widget(registry)

    return _outcome(
        lambda: Expectations(registry).expect(ref, "text", "never", timeout_ms=TIMEOUT_MS)
    )


@_scenario
def widget_expect_property(registry: RefRegistry) -> str:
    """Delete a widget while expecting a property value."""
    _button, ref = _widget(registry)

    return _outcome(
        lambda: Expectations(registry).expect(
            ref, "property", "never", property_name="text", timeout_ms=TIMEOUT_MS
        )
    )


@_scenario
def widget_wait_until_signal(registry: RefRegistry) -> str:
    """Delete a widget while waiting for its signal."""
    _button, ref = _widget(registry)

    return _outcome(
        lambda: Waiter(registry).wait_until(
            "signal_emitted", ref=ref, signal_name="clicked", timeout_ms=TIMEOUT_MS
        )
    )


@_scenario
def widget_wait_until_animation(registry: RefRegistry) -> str:
    """Delete a widget while waiting for its animation."""
    button, _ref = _widget(registry)
    animation = QtCore.QPropertyAnimation(button, b"pos")
    animation.setDuration(5000)
    animation.setEndValue(QtCore.QPoint(50, 50))
    animation.start()
    registry.hold(animation)
    ref = registry.register(animation)

    # The animation dies with its target when the button is deleted.
    return _outcome(
        lambda: Waiter(registry).wait_until("animation_finished", ref=ref, timeout_ms=TIMEOUT_MS)
    )


@_scenario
def widget_auto_wait(registry: RefRegistry) -> str:
    """Delete a widget while auto-waiting for it to be actionable."""
    button, ref = _widget(registry)
    button.setEnabled(False)  # never ready, so the auto-wait polls until the widget is gone

    return _outcome(
        lambda: AutoWaiter(registry, Screenshotter(registry)).ensure_ready(
            "click", {"ref": ref, "wait_timeout_ms": TIMEOUT_MS}
        )
    )


# ------------------------------------------------------------------------------- QML
def _qml_item(registry: RefRegistry, name: str) -> tuple[str, QtCore.QObject]:
    item = _VIEW[0].rootObject().findChild(QtCore.QObject, name)
    assert item is not None, f"{name} not found in {QML.name}"
    registry.hold(item)

    return registry.register(item, prefix="i"), item


@_scenario
def qml_wait_for_exists(registry: RefRegistry) -> str:
    """Destroy a QML item while waiting for it to be visible."""
    ref, _item = _qml_item(registry, "doomed")

    return _outcome(
        lambda: Interactor(registry).wait_for("visible", ref=ref, timeout_ms=TIMEOUT_MS)
    )


@_scenario
def qml_wait_for_property(registry: RefRegistry) -> str:
    """Destroy a QML item while waiting for a property value."""
    ref, _item = _qml_item(registry, "doomed")

    return _outcome(
        lambda: Interactor(registry).wait_for(
            "property_equals", ref=ref, property_name="value", value=-1, timeout_ms=TIMEOUT_MS
        )
    )


@_scenario
def qml_expect_property(registry: RefRegistry) -> str:
    """Destroy a QML item while expecting a property value."""
    ref, _item = _qml_item(registry, "doomed")

    return _outcome(
        lambda: Expectations(registry).expect(
            ref, "property", -1, property_name="value", timeout_ms=TIMEOUT_MS
        )
    )


@_scenario
def qml_expect_text(registry: RefRegistry) -> str:
    """Destroy a QML item while expecting its text."""
    ref, _item = _qml_item(registry, "doomed_text")

    return _outcome(
        lambda: Expectations(registry).expect(ref, "text", "never", timeout_ms=TIMEOUT_MS)
    )


@_scenario
def qml_expect_visible(registry: RefRegistry) -> str:
    """Destroy a QML item while expecting it to stop being visible."""
    ref, _item = _qml_item(registry, "doomed")

    return _outcome(
        lambda: Expectations(registry).expect(
            ref, "visible", True, negate=True, timeout_ms=TIMEOUT_MS
        )
    )


@_scenario
def qml_wait_until_animation(registry: RefRegistry) -> str:
    """Destroy a QML item while waiting for its animation."""
    ref, _item = _qml_item(registry, "doomed_anim")

    return _outcome(
        lambda: Waiter(registry).wait_until("animation_finished", ref=ref, timeout_ms=TIMEOUT_MS)
    )


@_scenario
def qml_wait_until_signal(registry: RefRegistry) -> str:
    """Destroy a QML item while waiting for its signal."""
    ref, _item = _qml_item(registry, "doomed")

    return _outcome(
        lambda: Waiter(registry).wait_until(
            "signal_emitted", ref=ref, signal_name="colorChanged", timeout_ms=TIMEOUT_MS
        )
    )


@_scenario
def qml_auto_wait(registry: RefRegistry) -> str:
    """Destroy a QML item while auto-waiting for it to be actionable."""
    ref, item = _qml_item(registry, "doomed")
    item.setProperty("opacity", 0.0)  # never ready: polls until QML destroys the item

    return _outcome(
        lambda: AutoWaiter(registry, Screenshotter(registry)).ensure_ready(
            "click", {"ref": ref, "wait_timeout_ms": TIMEOUT_MS}
        )
    )


def _run_scenario(app: QtWidgets.QApplication, scenario: str) -> RefRegistry:
    """Run the scenario and print its outcome; QML runs exit here unless ``normal``."""
    is_qml = scenario.startswith("qml_")

    if is_qml:
        view = native("QtQuick").QQuickView()
        view.setSource(QtCore.QUrl.fromLocalFile(str(QML)))
        view.show()
        _VIEW.append(view)
        QtWidgets.QApplication.processEvents()

    registry = RefRegistry()
    outcome = SCENARIOS[scenario](registry)
    print(json.dumps({"scenario": scenario, "outcome": outcome}), flush=True)
    app.processEvents()

    if is_qml and "normal" not in sys.argv[2:]:
        # Interpreter teardown with live QML wrappers is a separate, known shutdown fault; the
        # wait result is already printed.
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(0)

    return registry


def main(scenario: str) -> None:
    """Run one wait scenario and print its outcome."""
    faulthandler.enable()

    if stack_after := os.environ.get("QTPY_MCP_TEST_STACK_AFTER"):
        faulthandler.dump_traceback_later(float(stack_after))

    app = QtWidgets.QApplication(sys.argv)
    registry = _run_scenario(app, scenario)

    _tear_down_view(registry)


def _tear_down_view(registry: RefRegistry) -> None:
    """Release refs and the Quick view while the application is alive, as an app does on quit.

    Left to interpreter teardown, PySide2 5.15 collects the item wrappers after Qt has gone and
    crashes; the probe's own refs must not be what keeps them alive that late.
    """
    registry.clear()

    while _VIEW:
        view = _VIEW.pop()
        view.close()
        view.deleteLater()
        del view

    gc.collect()
    QtWidgets.QApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    QtWidgets.QApplication.processEvents()


if __name__ == "__main__":
    main(sys.argv[1])
