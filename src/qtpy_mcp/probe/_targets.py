"""Shared helpers for the input tools: turn "this widget, that row/tab/point" into a pixel."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass

from qtpy_mcp.json_types import JsonObject, json_int, opt_int, opt_int_list, opt_str, opt_tab
from qtpy_mcp.probe._qt import QtCore, QtWidgets, scoped
from qtpy_mcp.probe.redaction import redact_text
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.reply_types import (
    TargetInfo,
)

_Qt = scoped(QtCore.Qt)
_QApplication = QtWidgets.QApplication
_QAbstractButton = QtWidgets.QAbstractButton
_QAbstractItemView = QtWidgets.QAbstractItemView
_QTabBar = QtWidgets.QTabBar
_QTabWidget = QtWidgets.QTabWidget
_QWidget = QtWidgets.QWidget
_QPoint = QtCore.QPoint
_QTimer = QtCore.QTimer

_INPUT_MODES = ("qt", "os")


@dataclass
class Target:
    """The widget that receives the event and the point inside it."""

    widget: QtWidgets.QWidget
    point: QtCore.QPoint  # in widget coordinates
    rect: QtCore.QRect | None = None  # the item/tab under the point, when known

    @property
    def global_point(self) -> QtCore.QPoint:
        return self.widget.mapToGlobal(self.point)


@dataclass
class _StepState:
    """Progress of ``run_steps``: the next step to start, how many finished, the first failure."""

    next: int = 0
    done: int = 0
    error: Exception | None = None


def check_mode(input_mode: str) -> None:
    if input_mode not in _INPUT_MODES:
        raise ValueError(f"input_mode must be one of {_INPUT_MODES}, got {input_mode!r}")


def as_spec(value: object) -> JsonObject:
    """A bare ref string means ``{"ref": value}``."""
    if isinstance(value, str):
        return {"ref": value}

    if isinstance(value, dict):
        return dict(value)

    raise ValueError(f"Expected a ref string or an object, got {type(value).__name__}")


def _require_ref(ref: str, registry: RefRegistry) -> object:
    """Resolve a ref, rejecting an unknown one."""
    obj = registry.resolve(ref)

    if obj is None:
        raise ValueError(f"Widget ref not found: {ref}")

    return obj


def resolve_widget(registry: RefRegistry, ref: str) -> QtWidgets.QWidget:
    obj = _require_ref(ref, registry)

    if not isinstance(obj, _QWidget):
        raise ValueError(f"Ref {ref} ({type(obj).__name__}) is not a QWidget")

    return obj


def view_of(widget: QtWidgets.QWidget) -> QtWidgets.QAbstractItemView | None:
    """The item view for ``widget`` (the view itself, or the view owning this viewport)."""
    if isinstance(widget, _QAbstractItemView):
        return widget

    parent = widget.parentWidget()

    if isinstance(parent, _QAbstractItemView) and parent.viewport() is widget:
        return parent

    return widget.findChild(_QAbstractItemView)


def _require_index(column: int, model: QtCore.QAbstractItemModel, row: int) -> QtCore.QModelIndex:
    """Return the model index of a row, rejecting one out of range."""
    index = model.index(int(row), column)

    if not index.isValid():
        raise ValueError(f"Row {row} out of range (model has {model.rowCount()} rows)")

    return index


# Looking the value up is part of this helper's job.
def find_index(  # colint: ignore[API-002]
    view: QtWidgets.QAbstractItemView, row: int | None, text: str | None, column: int = 0
) -> QtCore.QModelIndex:
    """Model index of a row number (top level) or the first item whose text matches."""
    model = view.model()

    if model is None:
        raise ValueError("The view has no model")

    # Zero is a valid value here, not the same as None.
    if row is not None:  # colint: ignore[API-006]
        return _require_index(column, model, row)

    start = model.index(0, column)
    flags = _Qt.MatchFlag

    for match in (flags.MatchExactly, flags.MatchContains):
        hits = model.match(
            start, _Qt.ItemDataRole.DisplayRole, text, 1, match | flags.MatchRecursive
        )

        if hits:
            return hits[0]

    raise ValueError(f"No item with text {text!r}")


def _tab_bar(widget: QtWidgets.QWidget) -> QtWidgets.QTabBar:
    if isinstance(widget, _QTabBar):
        return widget

    if isinstance(widget, _QTabWidget):
        return widget.tabBar()

    bar = widget.findChild(_QTabBar)

    if bar is None:
        raise ValueError(f"{type(widget).__name__} has no tab bar")

    return bar


def default_point(widget: QtWidgets.QWidget) -> QtCore.QPoint:
    """Where a click on ``widget`` should land when the caller gave no position.

    The center, except for buttons whose clickable area is smaller than the widget: a
    check box or radio button stretched across a layout only reacts on its indicator and
    label (``hitButton``), so the center of a wide one is a click that does nothing.
    """
    center = widget.rect().center()

    if not isinstance(widget, _QAbstractButton) or widget.hitButton(center):
        return center

    middle = center.y()
    hits = [x for x in range(widget.width()) if widget.hitButton(_QPoint(x, middle))]

    if not hits:
        return center

    return _QPoint(hits[len(hits) // 2], middle)


def _matching_tab_indexes(bar: QtWidgets.QTabBar, tab: str) -> list[int]:
    """Return the indexes of matching tabs, rejecting no match."""
    matches = [i for i in range(bar.count()) if tab.lower() in bar.tabText(i).lower()]

    if not matches:
        raise ValueError(f"No tab with text {tab!r}")

    return matches


def _tab_target(tab: int | str, widget: QtWidgets.QWidget) -> Target:
    """Resolve a tab given by index or label to a click target."""
    bar = _tab_bar(widget)

    if isinstance(tab, str):
        matches = _matching_tab_indexes(bar, tab)

        tab = matches[0]

    if not 0 <= int(tab) < bar.count():
        raise ValueError(f"Tab {tab} out of range (0..{bar.count() - 1})")

    rect = bar.tabRect(int(tab))

    return Target(bar, rect.center(), rect)


def _require_view(widget: QtWidgets.QWidget) -> QtWidgets.QAbstractItemView:
    """Return the item view behind a widget."""
    view = view_of(widget)

    if view is None:
        raise ValueError(f"{type(widget).__name__} is not an item view; row/text unsupported")

    return view


def resolve_target(
    widget: QtWidgets.QWidget,
    position: list[int] | None = None,
    row: int | None = None,
    text: str | None = None,
    tab: int | str | None = None,
    column: int = 0,
    edge: str = "on",
) -> Target:
    """Pick the event receiver and local point.

    Order: ``tab`` (tab bar), ``row``/``text`` (item view), ``position`` ([x, y] inside the
    widget), otherwise the widget center. The deepest child under the point receives events,
    like a real mouse. ``edge`` ("before", "after", "on") nudges item targets to the top or
    bottom edge, which is where a drop must land to insert between rows.
    """
    # An empty string is a value of its own here, not the same as None.
    if tab is not None:  # colint: ignore[API-006]
        return _tab_target(tab, widget)

    # Zero, False and empty values differ from None here.
    if row is not None or text is not None:  # colint: ignore[API-006]
        view = _require_view(widget)

        index = find_index(view, row, text, column)
        view.scrollTo(index)
        _QApplication.processEvents()
        rect = view.visualRect(index)
        point = rect.center()

        if edge == "before":
            point = _QPoint(rect.center().x(), rect.top() + 1)
        elif edge == "after":
            point = _QPoint(rect.center().x(), rect.bottom() - 1)

        return Target(view.viewport(), point, rect)

    point = _QPoint(int(position[0]), int(position[1])) if position else default_point(widget)
    child = widget.childAt(point)

    if child is not None:
        return Target(child, child.mapFrom(widget, point))

    return Target(widget, point)


def resolve_spec(registry: RefRegistry, spec: JsonObject, edge: str = "on") -> Target:
    return resolve_target(
        resolve_widget(registry, str(spec["ref"])),
        position=opt_int_list(spec, "position"),
        row=opt_int(spec, "row"),
        text=opt_str(spec, "text"),
        tab=opt_tab(spec, "tab"),
        column=json_int(spec.get("column", 0)),
        edge=edge,
    )


# Looking the value up is part of this helper's job.
def describe(  # colint: ignore[API-002]
    registry: RefRegistry, widget: QtCore.QObject
) -> TargetInfo:
    """Small JSON description of a widget (also registers a ref for it)."""
    info: TargetInfo = {
        "ref": registry.register(widget),
        "class": type(widget).__name__,
        "object_name": widget.objectName(),
    }

    for getter in ("text", "windowTitle"):
        if hasattr(widget, getter):
            fn = getattr(widget, getter)
        else:
            continue

        if callable(fn):
            try:
                value = fn()
            except (TypeError, RuntimeError):
                continue

            if isinstance(value, str) and value:
                info["text"] = redact_text(widget, value)[:80]

                break

    return info


def pump(ms: float) -> None:
    """Run the Qt event loop for ``ms`` milliseconds."""
    end = time.monotonic() + ms / 1000.0

    while True:
        _QApplication.processEvents()

        if time.monotonic() >= end:
            return

        QtCore.QThread.msleep(1)


def run_steps(
    steps: list[Callable[[], None]], interval_ms: float = 5, timeout_ms: float = 20000
) -> None:
    """Run ``steps`` one per timer tick while keeping the event loop alive.

    Driving the gesture from timers (instead of a plain loop) lets a step that opens a nested
    loop (``QDrag.exec``, ``QMenu.exec``) be finished by the steps that follow it.
    """
    state = _StepState()
    total = len(steps)

    def tick() -> None:
        # Callback run by Qt, which cannot check first.
        if state.error is not None or state.next >= total:  # colint: ignore[API-001]
            return

        step = steps[state.next]
        state.next += 1

        if state.next < total:
            _QTimer.singleShot(int(interval_ms), tick)

        try:
            step()
        except Exception as exc:
            state.error = exc

        state.done += 1

    tick()
    deadline = time.monotonic() + timeout_ms / 1000.0

    while state.done < total and state.error is None:
        if time.monotonic() > deadline:
            raise TimeoutError(f"Input gesture did not finish within {int(timeout_ms)}ms")

        _QApplication.processEvents()
        QtCore.QThread.msleep(1)

    if state.error is not None:
        raise state.error
