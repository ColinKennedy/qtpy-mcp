"""Standalone stress: probe wait/poll loops whose target is destroyed mid-wait.

Run ``python wait_stress.py <scenario>`` with faulthandler on. A timer destroys the target
(a widget, a QObject, or a Qt Quick item whose Loader/Repeater goes away) while a probe wait
loop is polling it through ``processEvents``. A native crash exits non-zero; otherwise one JSON
line ``{"scenario": ..., "outcome": ...}`` is printed. Not collected by pytest.
"""

from __future__ import annotations

import faulthandler
import importlib
import json
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from qtpy_mcp.probe._qt import QtCore, QtWidgets, native
from qtpy_mcp.probe.expectations import AutoWaiter, Expectations, Waiter
from qtpy_mcp.probe.interactor import Interactor
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.screenshotter import Screenshotter

QML = Path(__file__).resolve().parent / "qml" / "wait_destroy.qml"
DESTROY_MS = 100
TIMEOUT_MS = 700
EXPECTED_FAILURES = (ValueError, RuntimeError, TimeoutError, AssertionError, TypeError)


class QuickViewLike(Protocol):
    def rootObject(self) -> QtCore.QObject: ...


SCENARIOS: dict[str, Callable[[RefRegistry], str]] = {}


def _scenario(fn: Callable[[RefRegistry], str]) -> Callable[[RefRegistry], str]:
    SCENARIOS[fn.__name__] = fn
    return fn


def _delete(obj: QtCore.QObject) -> None:
    """Delete the C++ object now, the way ``delete`` in C++ would."""
    for name in ("shiboken6", "shiboken2"):
        try:
            module = importlib.import_module(name)
        except ImportError:
            continue
        module.delete(obj)
        return
    raise RuntimeError("no shiboken module to delete the object with")


def _doom(obj: QtCore.QObject) -> None:
    QtCore.QTimer.singleShot(DESTROY_MS, lambda: _delete(obj))


def _outcome(call: Callable[[], object]) -> str:
    try:
        call()
    except EXPECTED_FAILURES as exc:
        return type(exc).__name__
    return "ok"


# --------------------------------------------------------------------------- widgets
def _widget(registry: RefRegistry) -> tuple[QtWidgets.QPushButton, str]:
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
    button, ref = _widget(registry)
    button.setEnabled(False)  # never true, so the wait polls until the widget is deleted
    return _outcome(
        lambda: Interactor(registry).wait_for("enabled", ref=ref, timeout_ms=TIMEOUT_MS)
    )


@_scenario
def widget_wait_for_property(registry: RefRegistry) -> str:
    _button, ref = _widget(registry)
    return _outcome(
        lambda: Interactor(registry).wait_for(
            "property_equals", ref=ref, property_name="text", value="never", timeout_ms=TIMEOUT_MS
        )
    )


@_scenario
def widget_expect_text(registry: RefRegistry) -> str:
    _button, ref = _widget(registry)
    return _outcome(
        lambda: Expectations(registry).expect(ref, "text", "never", timeout_ms=TIMEOUT_MS)
    )


@_scenario
def widget_expect_property(registry: RefRegistry) -> str:
    _button, ref = _widget(registry)
    return _outcome(
        lambda: Expectations(registry).expect(
            ref, "property", "never", property_name="text", timeout_ms=TIMEOUT_MS
        )
    )


@_scenario
def widget_wait_until_signal(registry: RefRegistry) -> str:
    _button, ref = _widget(registry)
    return _outcome(
        lambda: Waiter(registry).wait_until(
            "signal_emitted", ref=ref, signal_name="clicked", timeout_ms=TIMEOUT_MS
        )
    )


@_scenario
def widget_wait_until_animation(registry: RefRegistry) -> str:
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
    ref, _item = _qml_item(registry, "doomed")
    return _outcome(
        lambda: Interactor(registry).wait_for("visible", ref=ref, timeout_ms=TIMEOUT_MS)
    )


@_scenario
def qml_wait_for_property(registry: RefRegistry) -> str:
    ref, _item = _qml_item(registry, "doomed")
    return _outcome(
        lambda: Interactor(registry).wait_for(
            "property_equals", ref=ref, property_name="value", value=-1, timeout_ms=TIMEOUT_MS
        )
    )


@_scenario
def qml_expect_property(registry: RefRegistry) -> str:
    ref, _item = _qml_item(registry, "doomed")
    return _outcome(
        lambda: Expectations(registry).expect(
            ref, "property", -1, property_name="value", timeout_ms=TIMEOUT_MS
        )
    )


@_scenario
def qml_expect_text(registry: RefRegistry) -> str:
    ref, _item = _qml_item(registry, "doomed_text")
    return _outcome(
        lambda: Expectations(registry).expect(ref, "text", "never", timeout_ms=TIMEOUT_MS)
    )


@_scenario
def qml_expect_visible(registry: RefRegistry) -> str:
    ref, _item = _qml_item(registry, "doomed")
    return _outcome(
        lambda: Expectations(registry).expect(
            ref, "visible", True, negate=True, timeout_ms=TIMEOUT_MS
        )
    )


@_scenario
def qml_wait_until_animation(registry: RefRegistry) -> str:
    ref, _item = _qml_item(registry, "doomed_anim")
    return _outcome(
        lambda: Waiter(registry).wait_until("animation_finished", ref=ref, timeout_ms=TIMEOUT_MS)
    )


@_scenario
def qml_wait_until_signal(registry: RefRegistry) -> str:
    ref, _item = _qml_item(registry, "doomed")
    return _outcome(
        lambda: Waiter(registry).wait_until(
            "signal_emitted", ref=ref, signal_name="colorChanged", timeout_ms=TIMEOUT_MS
        )
    )


@_scenario
def qml_auto_wait(registry: RefRegistry) -> str:
    ref, item = _qml_item(registry, "doomed")
    item.setProperty("opacity", 0.0)  # never ready: polls until QML destroys the item
    return _outcome(
        lambda: AutoWaiter(registry, Screenshotter(registry)).ensure_ready(
            "click", {"ref": ref, "wait_timeout_ms": TIMEOUT_MS}
        )
    )


_VIEW: list[QuickViewLike] = []


def main(scenario: str) -> None:
    faulthandler.enable()
    app = QtWidgets.QApplication(sys.argv)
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
    if is_qml:
        # Interpreter teardown with live QML wrappers is a separate, known shutdown fault; the
        # wait result is already printed.
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(0)


if __name__ == "__main__":
    main(sys.argv[1])
