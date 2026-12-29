"""Drag gestures: drag and drop, reorder, rubber-band select, splitter and dock handles.

One ``drag`` method covers them all; they are the same press, move..., release gesture:

* ``kind="drag"``: widget/row/tab/point to widget/row/tab/point. The gesture is real mouse
  events with intermediate moves, so a widget that starts a ``QDrag`` does so. When the
  platform cannot run a drag from synthesized events (the offscreen platform, or Windows OLE
  without a physically pressed button), the drop is delivered as real ``QDragEnter/Move/Drop``
  events carrying the source's MIME data, so item-view reordering and drops still work.
* ``kind="rubber_band"``: the same gesture on a view; never falls back to a drop.
* ``kind="splitter"``: drags a ``QSplitter`` handle by ``delta`` pixels.
* Dock separators and any other handle: use ``kind="drag"`` with a ``source`` point and ``delta``.

``input_mode="os"`` runs the gesture with the real cursor, where native ``QDrag`` works.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, TypeVar

from qtpy_mcp.json_types import JsonObject, opt_float_list, opt_int, opt_str
from qtpy_mcp.probe import _quick, os_input
from qtpy_mcp.probe._limits import check_steps
from qtpy_mcp.probe._qt import QtCore, QtGui, QtWidgets, optional, running_app, scoped
from qtpy_mcp.probe._quick_input import QuickInput
from qtpy_mcp.probe._quick_protocols import QtObjectLike
from qtpy_mcp.probe._targets import (
    Target,
    as_spec,
    check_mode,
    describe,
    find_index,
    pump,
    resolve_spec,
    resolve_target,
    resolve_widget,
    run_steps,
    view_of,
)
from qtpy_mcp.probe.interactor import BUTTON_MAP
from qtpy_mcp.probe.mouse import OsPointer, make_pointer, modifier_names
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.reply_types import (
    DropOutcome,
    InputReply,
    TargetInfo,
)
from qtpy_mcp.untyped import Factory

if TYPE_CHECKING:
    from qtpy_mcp.probe._quick_protocols import (
        QuickItemLike,
        QuickWidgetLike,
        QuickWindowLike,
        WindowLike,
    )

_DropEventT = TypeVar("_DropEventT", bound=QtGui.QDropEvent)

_QEvent = scoped(QtCore.QEvent)
_Qt = scoped(QtCore.Qt)
_QApplication = QtWidgets.QApplication

_log = logging.getLogger(__name__)
_QAbstractItemView = QtWidgets.QAbstractItemView
_QSplitter = QtWidgets.QSplitter
_QPoint = QtCore.QPoint
_QPointF = QtCore.QPointF
_QMimeData = QtCore.QMimeData

_DROP_ACTIONS = ("copy", "move", "link")
_DRAG_KINDS = ("drag", "rubber_band", "splitter")
_DRAG_MODES = ("auto", "mouse", "mime")
_MAX_LISTED_ITEMS = 50


_NATIVE_DRAG_WATCHDOG_MS = 3000


__all__ = ["DragDrop", "os_input", "resolve_target"]


class _DragWatch(QtCore.QObject):
    """Event filter: did the source start a QDrag, and was a drop delivered?

    It is installed on the source and destination widgets only (see :func:`_watch_targets`).
    An application-wide filter makes PySide wrap every object of every event, and that
    crashed inside shiboken (a segfault in the Linux CI) when the object was half-built.

    Qt creates ``QDrag(source)`` when a drag starts, which reaches the source as a
    ``ChildAdded`` event. The new object's class is not known yet at that point, so any
    child added to the source widget (or its view) counts; item views are only believed
    when their ``dragEnabled`` is on, which keeps rubber-band children from counting.
    """

    def __init__(self, sources: list[QtCore.QObject]) -> None:
        super().__init__()
        self.started = False
        self.dropped = False
        self._sources = sources

    def _is_source(self, obj: QtCore.QObject) -> bool:
        return any(obj is s for s in self._sources)

    def eventFilter(self, obj: QtCore.QObject, event: QtCore.QEvent) -> bool:
        kind = event.type()

        if kind == _QEvent.Type.ChildAdded and self._is_source(obj):
            view = view_of(obj) if isinstance(obj, QtWidgets.QWidget) else None

            if view is None or view.dragEnabled():
                self.started = True
        elif kind == _QEvent.Type.Drop:
            self.dropped = True

        return False


class DragDrop:
    """``drag`` RPC method."""

    def __init__(self, registry: RefRegistry) -> None:
        """Resolve refs through the given registry."""
        self._registry = registry
        self._quick = QuickInput(registry)

    def drag(
        self,
        source: object,
        target: object = None,
        delta: list[int] | None = None,
        kind: str = "drag",
        handle: int | None = None,
        button: str = "left",
        modifiers: list[str] | None = None,
        steps: int = 10,
        mode: str = "auto",
        mime: dict[str, str] | None = None,
        drop_position: str = "on",
        input_mode: str = "qt",
        step_delay_ms: float | None = None,
        hold_ms: int = 0,
        force: bool = False,
    ) -> InputReply:
        """Press at ``source``, move in ``steps`` and release at ``target`` (or ``delta``).

        A ``source`` that is a QQuickItem is dragged with real pointer events delivered to its
        QQuickWindow (Flickable flicks, Slider handles, MouseArea/DragHandler drags, ``Drag``
        attached properties); ``kind``/``mode`` are ignored there and ``force`` skips the
        actionability check.
        """
        check_mode(input_mode)
        check_steps(steps)

        _check_drag_options(drop_position, kind, mode)

        if button not in BUTTON_MAP:
            raise ValueError(f"button must be one of {sorted(BUTTON_MAP)}")

        mods = modifier_names(modifiers)

        spec = as_spec(source)

        if self._quick.wants(str(spec.get("ref"))):
            if input_mode != "qt":
                raise ValueError("input_mode='os' drag is not supported for QML targets yet")

            return self._quick.drag(
                spec, as_spec(target) if target is not None else None, delta, button,
                modifiers, steps, hold_ms, force,
            )  # fmt: skip

        src, splitter = self._source(spec, kind, handle)
        start = src.global_point
        dst = self._destination(target, delta, start, drop_position, src.widget)
        end = self._end_point(dst, delta, start)

        if mode == "mime" and input_mode == "os":
            raise ValueError(
                "mode='mime' synthesizes events; it cannot be used with input_mode='os'"
            )

        drag_distance = _QApplication.startDragDistance()
        points = _path(start, end, steps, drag_distance + 2)
        source_view = view_of(src.widget)
        source_index: QtCore.QModelIndex | None = None

        if source_view is not None and (
            spec.get("row") is not None or spec.get("text") is not None
        ):
            source_index = find_index(
                source_view,
                opt_int(spec, "row"),
                opt_str(spec, "text"),
                opt_int(spec, "column") or 0,
            )

        result: InputReply = {
            "ok": True,
            "kind": kind,
            "input_mode": input_mode,
            "source": describe(self._registry, src.widget),
            "from": [start.x(), start.y()],
            "to": [end.x(), end.y()],
        }

        if dst is not None:
            result["target"] = describe(self._registry, dst.widget)

        sources: list[QtCore.QObject] = [w for w in (src.widget, source_view) if w is not None]
        watch = _DragWatch(sources)
        # kind="drag" with the default mode="auto" and input_mode="qt" never runs the real
        # press/move/release gesture: on a real (non-offscreen) display, a widget's own
        # mouseMoveEvent handling can call QDrag.exec() synchronously from inside that gesture,
        # and a *synthetic* mouse release does not satisfy the OS-native drag loop it enters
        # (e.g. Windows OLE DoDragDrop) — it then blocks forever waiting for a real mouse-up
        # that never comes, wedging the whole probe process for the rest of the session. A
        # QTimer-based watchdog sending a real OS Escape key was tried and did not reliably
        # unblock it, so the safe fix is to not take the risk: go straight to the synthetic
        # MIME drop below, which never enters that loop. Real mouse only runs when the caller
        # explicitly opts into the risk with mode="mouse", or with input_mode="os" (which is
        # real input by design). Found and confirmed via real on-screen verification, both
        # standalone and inside Blender.
        skip_gesture = kind == "drag" and mode == "auto" and input_mode == "qt"

        if mode != "mime" and not skip_gesture:
            delay = (
                step_delay_ms if step_delay_ms is not None else (15 if input_mode == "os" else 5)
            )
            watched = _watch_targets(sources, dst.widget if dst is not None else None)

            for watched_obj in watched:
                watched_obj.installEventFilter(watch)

            watchdog = _arm_native_drag_watchdog() if kind == "drag" else None

            try:
                self._gesture(
                    src, start, points, button, modifiers, mods, input_mode, delay, hold_ms
                )
            finally:
                for watched_obj in watched:
                    _remove_watch(watched_obj, watch)

                if watchdog is not None:
                    watchdog.stop()

            result["method"] = "os" if input_mode == "os" else "mouse"
            result["drag_started"] = watch.started
            result["dropped"] = watch.dropped
        elif skip_gesture:
            result["drag_started"] = None
            result["dropped"] = False

        wants_drop = kind == "drag" and mode != "mouse" and input_mode == "qt"

        if wants_drop and (mode == "mime" or skip_gesture or not watch.dropped):
            result["method"] = "synthetic-drop"
            outcome = self._synthetic_drop(
                src, source_view, source_index, dst, points, end, mime, button, modifiers
            )

            if "accepted" in outcome:
                result["accepted"] = outcome["accepted"]

            if "dropped" in outcome:
                result["dropped"] = outcome["dropped"]

            if "removed_source_rows" in outcome:
                result["removed_source_rows"] = outcome["removed_source_rows"]

            if "mime_formats" in outcome:
                result["mime_formats"] = outcome["mime_formats"]
        elif mode == "mime":
            raise ValueError("mode='mime' only applies to kind='drag'")

        if splitter is not None:
            result["sizes"] = [*splitter.sizes()]

        items = _texts_by_view(dst, source_view)

        if items:
            result["items"] = items

        pump(0)

        return result

    # ------------------------------------------------------- drops from outside the app
    def drop(
        self,
        target: object,
        files: list[str] | None = None,
        text: str | None = None,
        html: str | None = None,
        mime: dict[str, str] | None = None,
        action: str = "copy",
        drop_position: str = "on",
        modifiers: list[str] | None = None,
    ) -> InputReply:
        """Drop external data (files, text, HTML, raw MIME) onto a widget or Qt Quick item.

        Like dragging a file from the desktop into the app: delivers real drag-enter, drag-move
        and drop events carrying the payload, with no source widget in the app. The widget
        under the point, or the nearest ancestor that accepts drops, receives them; a Qt Quick
        window delivers them to its ``DropArea`` items.
        """
        if action not in _DROP_ACTIONS:
            raise ValueError(f"action must be one of {_DROP_ACTIONS}, got {action!r}")

        if drop_position not in ("on", "before", "after"):
            raise ValueError("drop_position must be on, before or after")

        payload = _external_mime(files, text, html, mime)
        # NOTE: a module-level import would be circular.
        from qtpy_mcp.probe.interactor import parse_modifiers

        qmods = parse_modifiers(modifiers)
        wanted = {
            "copy": _Qt.DropAction.CopyAction,
            "move": _Qt.DropAction.MoveAction,
            "link": _Qt.DropAction.LinkAction,
        }[action]
        spec = as_spec(target)

        if self._quick.wants(str(spec.get("ref"))):
            return self._drop_on_item(spec, payload, wanted, qmods)

        dst = resolve_spec(self._registry, spec, edge=drop_position)
        dest: QtWidgets.QWidget | None = dst.widget

        while dest is not None and not dest.acceptDrops():
            dest = dest.parentWidget()

        result: InputReply = {
            "ok": True,
            "target": describe(self._registry, dst.widget),
            "mime_formats": [*payload.formats()],
        }

        if not dest:
            result["accepted"] = False
            result["dropped"] = False
            result["note"] = "no widget here accepts drops"

            return result

        local = dest.mapFromGlobal(dst.global_point)
        accepted, got = _deliver_drop(dest, local, payload, wanted, qmods)
        pump(0)
        result["accepted"] = accepted
        result["dropped"] = accepted
        result["action"] = got

        if dest is not dst.widget:
            result["received_by"] = describe(self._registry, dest)

        return result

    def _drop_on_item(
        self,
        spec: JsonObject,
        payload: QtCore.QMimeData,
        wanted: QtCore.Qt.DropAction,
        qmods: QtCore.Qt.KeyboardModifier,
    ) -> InputReply:
        item = self._quick.resolve(str(spec["ref"]))
        position = opt_float_list(spec, "position")

        local, receiver = _drop_receiver(item, position)
        accepted, got = _deliver_drop(_quick.as_qobject(receiver), local, payload, wanted, qmods)
        pump(30)

        return {
            "ok": True,
            "target": _describe_item(self._registry, item),
            "mime_formats": [*payload.formats()],
            "accepted": accepted,
            "dropped": accepted,
            "action": got,
            "at": [local.x(), local.y()],
        }

    # ----------------------------------------------------------------- pieces
    def _source(
        self, spec: JsonObject, kind: str, handle: int | None
    ) -> tuple[Target, QtWidgets.QSplitter | None]:
        if kind != "splitter":
            return resolve_spec(self._registry, spec), None

        widget = resolve_widget(self._registry, str(spec["ref"]))
        splitter = _require_splitter(widget)

        index = 1 if handle is None else int(handle)

        if not 1 <= index < splitter.count():
            raise ValueError(f"handle must be 1..{splitter.count() - 1} for this splitter")

        grip = splitter.handle(index)

        return Target(grip, grip.rect().center()), splitter

    @staticmethod
    def _end_point(
        dst: Target | None, delta: list[int] | None, start: QtCore.QPoint
    ) -> QtCore.QPoint:
        if dst:
            return dst.global_point

        # An empty container is a value of its own here, not the same as None.
        if delta is None:  # colint: ignore[API-006]
            raise ValueError("Give a target (ref/row/tab/position) or delta=[dx, dy]")

        return start + _QPoint(int(delta[0]), int(delta[1]))

    def _destination(
        self,
        target: object,
        delta: list[int] | None,
        start: QtCore.QPoint,
        drop_position: str,
        source: QtWidgets.QWidget,
    ) -> Target | None:
        if target is not None:
            return resolve_spec(self._registry, as_spec(target), edge=drop_position)

        # An empty container is a value of its own here, not the same as None.
        if delta is None:  # colint: ignore[API-006]
            raise ValueError("Give a target (ref/row/tab/position) or delta=[dx, dy]")

        end = start + _QPoint(int(delta[0]), int(delta[1]))

        if not isinstance(running_app(), _QApplication):
            raise ValueError("delta drag needs a QApplication; pass a target in a Qt Quick host")

        widget = _QApplication.widgetAt(end)

        if widget is not None and (
            widget.window() is source.window() or widget.windowType() == _Qt.WindowType.Popup
        ):
            return Target(widget, widget.mapFromGlobal(end))

        # Screen hit-testing names whatever is on top of the point: another window covering the
        # source, or nothing at all when the source is minimized. Resolve inside the source's
        # own window instead, so the drop lands on the widget the caller means.
        window = source.window()
        local = window.mapFromGlobal(end)

        if not window.rect().contains(local):
            return None if widget is None else Target(widget, widget.mapFromGlobal(end))

        inner = window.childAt(local) or window

        return Target(inner, inner.mapFromGlobal(end))

    def _gesture(
        self,
        src: Target,
        start: QtCore.QPoint,
        points: list[QtCore.QPoint],
        button: str,
        modifiers: list[str] | None,
        mods: list[str],
        input_mode: str,
        delay: float,
        hold_ms: int,
    ) -> None:
        pointer = make_pointer(input_mode, src.widget, modifiers)
        steps: list[Callable[[], None]] = []

        if isinstance(pointer, OsPointer):
            steps.append(lambda: pointer.modifiers_down(mods))
            steps.append(lambda: pointer.move(start))

        steps.append(lambda: pointer.press(start, button))

        for point in points[:-1]:
            steps.append(partial(pointer.move, point))

        # The last move, the optional hold (drop-target highlight) and the release.
        steps.append(lambda: pointer.move(points[-1]))

        if hold_ms:
            steps.append(lambda: pump(hold_ms))

        steps.append(lambda: pointer.release(points[-1], button))

        if isinstance(pointer, OsPointer):
            steps.append(lambda: pointer.modifiers_up(mods))

        run_steps(steps, interval_ms=delay)

    def _synthetic_drop(
        self,
        src: Target,
        source_view: QtWidgets.QAbstractItemView | None,
        source_index: QtCore.QModelIndex | None,
        dst: Target | None,
        points: list[QtCore.QPoint],
        end: QtCore.QPoint,
        mime_spec: dict[str, str] | None,
        button: str,
        modifiers: list[str] | None,
    ) -> DropOutcome:
        if not dst:
            raise ValueError("No widget under the drop point")

        mime, persistent = self._build_mime(src, source_view, source_index, mime_spec)
        move, copy = _Qt.DropAction.MoveAction, _Qt.DropAction.CopyAction
        actions = move | copy
        intended = self._intended_action(source_view)
        buttons = BUTTON_MAP[button]
        # NOTE: a module-level import would be circular.
        from qtpy_mcp.probe.interactor import parse_modifiers

        qmods = parse_modifiers(modifiers)
        dest = dst.widget
        dest_view = view_of(dest)

        restore_mode: QtWidgets.QAbstractItemView.DragDropMode | None = None

        if (
            dest_view is not None
            and dest_view.dragDropMode() == _QAbstractItemView.DragDropMode.InternalMove
        ):
            # InternalMove only accepts drops whose source() is the view; synthesized
            # events have none, so accept them as a normal move and remove the source below.
            restore_mode = dest_view.dragDropMode()
            dest_view.setDragDropMode(_QAbstractItemView.DragDropMode.DragDrop)

        try:
            local = [dest.mapFromGlobal(p) for p in points]
            enter = _drop_event(QtGui.QDragEnterEvent, local[0], actions, mime, buttons, qmods)
            _QApplication.sendEvent(dest, enter)
            enter.setDropAction(intended)

            for pos in local:
                move_event = _drop_event(QtGui.QDragMoveEvent, pos, actions, mime, buttons, qmods)
                move_event.setDropAction(intended)
                _QApplication.sendEvent(dest, move_event)

            drop = _drop_event(
                QtGui.QDropEvent, dest.mapFromGlobal(end), actions, mime, buttons, qmods
            )
            drop.setDropAction(intended)
            _QApplication.sendEvent(dest, drop)
            accepted = bool(drop.isAccepted())
            action = drop.dropAction()

            if intended != move and action == move:
                intended = move

            if not accepted:
                _QApplication.sendEvent(dest, QtGui.QDragLeaveEvent())
        finally:
            # The zero enum member is a valid mode, not the same as None.
            if restore_mode is not None and dest_view is not None:  # colint: ignore[API-006]
                dest_view.setDragDropMode(restore_mode)

        removed = 0

        if accepted and move in (action, intended) and source_view:
            removed = self._remove_sources(source_view, persistent)

        pump(0)

        return {"accepted": accepted, "dropped": accepted, "removed_source_rows": removed,
                "mime_formats": [*mime.formats()]}  # fmt: skip

    @staticmethod
    def _intended_action(
        source_view: QtWidgets.QAbstractItemView | None,
    ) -> QtCore.Qt.DropAction:
        """The action a real drag from this view would use (see QAbstractItemView::startDrag)."""
        move, copy = _Qt.DropAction.MoveAction, _Qt.DropAction.CopyAction

        if not source_view:
            return copy

        if source_view.dragDropMode() == _QAbstractItemView.DragDropMode.InternalMove:
            return move

        default = source_view.defaultDropAction()

        return copy if default == _Qt.DropAction.IgnoreAction else default

    def _build_mime(
        self,
        src: Target,
        source_view: QtWidgets.QAbstractItemView | None,
        source_index: QtCore.QModelIndex | None,
        mime_spec: dict[str, str] | None,
    ) -> tuple[QtCore.QMimeData, list[QtCore.QPersistentModelIndex]]:
        persistent: list[QtCore.QPersistentModelIndex] = []
        mime = _QMimeData()

        if mime_spec:
            for fmt, value in mime_spec.items():
                if fmt == "text/plain":
                    mime.setText(str(value))
                else:
                    mime.setData(fmt, QtCore.QByteArray(str(value).encode("utf-8")))

            return mime, persistent

        if source_view:
            selection = source_view.selectionModel()

            # Only None means missing; this type's truthiness is not guaranteed.
            if source_index is not None and selection is not None:  # colint: ignore[API-006]
                source_view.setCurrentIndex(source_index)
                selection.select(
                    source_index, scoped(QtCore.QItemSelectionModel).SelectionFlag.ClearAndSelect
                )

            indexes = list(source_view.selectedIndexes())

            if indexes:
                persistent = [QtCore.QPersistentModelIndex(i) for i in indexes]
                model = optional(source_view.model())
                built = model.mimeData(indexes) if model is not None else None

                if built is not None:
                    return built, persistent

        text_of = src.widget.text if hasattr(src.widget, "text") else None
        mime.setText(str(text_of()) if callable(text_of) else "")

        return mime, persistent

    @staticmethod
    def _remove_sources(
        view: QtWidgets.QAbstractItemView, persistent: list[QtCore.QPersistentModelIndex]
    ) -> int:
        model = optional(view.model())

        if model is None:
            return 0

        removed = 0
        rows = [p for p in persistent if p.isValid() and p.column() == 0]

        for index in sorted(rows, key=lambda p: (p.parent().row(), p.row()), reverse=True):
            if index.isValid() and model.removeRow(index.row(), index.parent()):
                removed += 1

        return removed


def _watch_targets(
    sources: list[QtCore.QObject], destination: QtWidgets.QWidget | None
) -> list[QtCore.QObject]:
    """Objects that see a gesture's ``ChildAdded`` (sources) and ``Drop`` (destination) events.

    The drop is delivered to the widget under the cursor, which may be a child of the
    destination (an item view's viewport), so the destination's whole widget subtree is watched.
    """
    targets: list[QtCore.QObject] = []
    seen: set[int] = set()

    def add(obj: object) -> None:
        # Callback run by Qt, which cannot check first.
        if isinstance(obj, QtCore.QObject) and id(obj) not in seen:  # colint: ignore[API-001]
            seen.add(id(obj))
            targets.append(obj)

    for source in sources:
        add(source)

    if isinstance(destination, QtWidgets.QWidget):
        add(destination)
        view = view_of(destination)

        if view is not None:
            add(view)
            add(view.viewport())

        for child in destination.findChildren(QtWidgets.QWidget):
            add(child)

    return targets


def _remove_watch(target: QtCore.QObject, watch: _DragWatch) -> None:
    try:
        target.removeEventFilter(watch)
    except RuntimeError as exc:  # the widget was deleted during the gesture
        _log.debug("could not remove the drag watch from a '%s': '%s'", type(target).__name__, exc)


def _arm_native_drag_watchdog() -> QtCore.QTimer:
    """Guard against a real on-screen QDrag.exec() that never returns.

    A synthetic mouse release does not satisfy a native OS drag-and-drop loop (e.g. Windows
    OLE DoDragDrop): on seeing it, the view's own mousePressEvent/mouseMoveEvent handling can
    call QDrag.exec() synchronously, which then blocks the whole probe process forever waiting
    for a real mouse-up that will never come — wedging the probe for the rest of the session,
    found via real on-screen verification. A bounded QTimer sends one real OS-level Escape
    key press, which native drag loops treat as "cancel", breaking the deadlock. Silently does
    nothing where OS input is unavailable (e.g. the offscreen test platform, where a native
    drag loop never actually starts).
    """
    timer = QtCore.QTimer()
    timer.setSingleShot(True)

    def _cancel() -> None:
        try:
            backend = os_input.get_backend()
            backend.key("escape", True)
            backend.key("escape", False)
        except (OSError, RuntimeError, ValueError) as exc:
            _log.debug("native drag watchdog could not send Escape: '%s'", exc)

    timer.timeout.connect(_cancel)
    timer.start(_NATIVE_DRAG_WATCHDOG_MS)

    return timer


def _item_texts(view: QtWidgets.QAbstractItemView) -> list[str]:
    model = optional(view.model())

    if model is None:
        return []

    role = _Qt.ItemDataRole.DisplayRole
    count = min(model.rowCount(), _MAX_LISTED_ITEMS)

    return [str(model.index(r, 0).data(role)) for r in range(count)]


def _path(start: QtCore.QPoint, end: QtCore.QPoint, steps: int, nudge: int) -> list[QtCore.QPoint]:
    """Global points from start to end; the first is past the drag-start distance."""
    dx, dy = end.x() - start.x(), end.y() - start.y()
    length = (dx * dx + dy * dy) ** 0.5
    points: list[QtCore.QPoint] = []

    if length > nudge + 1:
        points.append(
            _QPoint(round(start.x() + dx / length * nudge), round(start.y() + dy / length * nudge))
        )

    n = max(1, int(steps))
    points.extend(
        _QPoint(round(start.x() + dx * i / n), round(start.y() + dy * i / n))
        for i in range(1, n + 1)
    )

    return points


def _drop_event(
    cls: Factory[_DropEventT],
    pos: QtCore.QPoint,
    actions: QtCore.Qt.DropAction,
    mime: QtCore.QMimeData,
    buttons: QtCore.Qt.MouseButton,
    mods: QtCore.Qt.KeyboardModifier,
) -> _DropEventT:
    try:
        return cls(_QPointF(pos), actions, mime, buttons, mods)
    except TypeError:
        return cls(pos, actions, mime, buttons, mods)


def _build_mime(files: list[str] | None, text: str | None) -> QtCore.QMimeData:
    """Build the mime data for dropped files or text."""
    payload = _QMimeData()

    if files:
        missing = [f for f in files if not Path(f).exists()]

        if missing:
            raise ValueError(f"File not found: {missing[0]}")

        payload.setUrls([QtCore.QUrl.fromLocalFile(str(Path(f).resolve())) for f in files])

    # An empty string is a value of its own here, not the same as None.
    if text is not None:  # colint: ignore[API-006]
        payload.setText(text)

    return payload


def _external_mime(
    files: list[str] | None, text: str | None, html: str | None, mime: dict[str, str] | None
) -> QtCore.QMimeData:
    """A ``QMimeData`` for data that comes from outside the app."""
    # An empty string is a value of its own here, not the same as None.
    if not (files or text is not None or html is not None or mime):  # colint: ignore[API-006]
        raise ValueError("Give files, text, html or mime to drop")

    payload = _build_mime(files, text)

    # An empty string is a value of its own here, not the same as None.
    if html is not None:  # colint: ignore[API-006]
        payload.setHtml(html)

    for fmt, value in (mime or {}).items():
        payload.setData(fmt, QtCore.QByteArray(str(value).encode("utf-8")))

    return payload


def _deliver_drop(
    receiver: QtCore.QObject,
    local: QtCore.QPoint,
    payload: QtCore.QMimeData,
    wanted: QtCore.Qt.DropAction,
    qmods: QtCore.Qt.KeyboardModifier,
) -> tuple[bool, str]:
    """Send drag-enter, drag-move and drop events to ``receiver``; (accepted, final action)."""
    actions = _Qt.DropAction.CopyAction | _Qt.DropAction.MoveAction | _Qt.DropAction.LinkAction
    buttons = _Qt.MouseButton.LeftButton
    enter = _drop_event(QtGui.QDragEnterEvent, local, actions, payload, buttons, qmods)
    enter.setDropAction(wanted)
    _QApplication.sendEvent(receiver, enter)
    move = _drop_event(QtGui.QDragMoveEvent, local, actions, payload, buttons, qmods)
    move.setDropAction(wanted)
    _QApplication.sendEvent(receiver, move)
    drop = _drop_event(QtGui.QDropEvent, local, actions, payload, buttons, qmods)
    drop.setDropAction(wanted)
    _QApplication.sendEvent(receiver, drop)
    accepted = bool(drop.isAccepted())
    final = drop.dropAction()

    if not accepted:
        _QApplication.sendEvent(receiver, QtGui.QDragLeaveEvent())

    names = {
        _Qt.DropAction.CopyAction: "copy",
        _Qt.DropAction.MoveAction: "move",
        _Qt.DropAction.LinkAction: "link",
    }

    return accepted, names.get(final, "ignore")


def _describe_item(registry: RefRegistry, item: QtObjectLike) -> TargetInfo:
    """Small description of a Qt Quick item or window (also registers a ref)."""
    return {
        "ref": registry.register(item),
        "class": _quick.qml_type(item),
        "object_name": item.objectName(),
    }


def _check_drag_options(drop_position: str, kind: str, mode: str) -> None:
    """Reject unknown drag kinds, modes and drop positions."""
    if kind not in _DRAG_KINDS:
        raise ValueError(f"kind must be one of {_DRAG_KINDS}, got {kind!r}")

    if mode not in _DRAG_MODES:
        raise ValueError(f"mode must be one of {_DRAG_MODES}, got {mode!r}")

    if drop_position not in ("on", "before", "after"):
        raise ValueError("drop_position must be on, before or after")


def _texts_by_view(
    dst: Target | None, source_view: QtWidgets.QAbstractItemView | None
) -> JsonObject:
    """List the items of the source and destination views."""
    dest_view = view_of(dst.widget) if dst is not None else None
    items: JsonObject = {}

    for view in {id(v): v for v in (source_view, dest_view) if v is not None}.values():
        items[view.objectName() or type(view).__name__] = [*_item_texts(view)]

    return items


def _drop_receiver(
    item: QuickItemLike | QuickWindowLike, position: list[float] | None
) -> tuple[QtCore.QPoint, QuickWidgetLike | WindowLike | None]:
    """Return the object that receives a drop and the point in its coordinates."""
    if _quick.is_item(item):
        # An empty container is a value of its own here, not the same as None.
        if position is None:  # colint: ignore[API-006]
            scene = _quick.item_center_in_window(item)
        else:
            scene = item.mapToScene(_QPointF(position[0], position[1]))

        window = _quick.owning_window(item)
    else:
        scene = _QPointF(position[0], position[1]) if position else _QPointF(0, 0)
        window = item

    host = _quick.quick_widget_for(item) if _quick.is_item(item) else None
    receiver = host if host is not None else window
    local = _QPoint(round(scene.x()), round(scene.y()))

    return local, receiver


def _require_splitter(widget: QtWidgets.QWidget) -> QtWidgets.QSplitter:
    """Return the splitter at or under the widget."""
    splitter = widget if isinstance(widget, _QSplitter) else widget.findChild(_QSplitter)

    if splitter is None:
        raise ValueError("kind='splitter' needs a QSplitter ref")

    return splitter
