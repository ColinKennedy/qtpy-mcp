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

import functools
import logging
from collections.abc import Callable
from typing import Any

from qtpy_mcp.probe import os_input
from qtpy_mcp.probe._qt import QtCore, QtGui, QtWidgets, scoped
from qtpy_mcp.probe._quick_input import QuickInput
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
from qtpy_mcp.probe.interactor import _BUTTON_MAP
from qtpy_mcp.probe.mouse import OsPointer, make_pointer, modifier_names
from qtpy_mcp.probe.ref_registry import RefRegistry

QEvent = scoped(QtCore.QEvent)
Qt = scoped(QtCore.Qt)
QApplication = QtWidgets.QApplication

QAbstractItemView = QtWidgets.QAbstractItemView
QSplitter = QtWidgets.QSplitter
QPoint = QtCore.QPoint
QPointF = QtCore.QPointF
QMimeData = QtCore.QMimeData

DRAG_KINDS = ("drag", "rubber_band", "splitter")
DRAG_MODES = ("auto", "mouse", "mime")
MAX_LISTED_ITEMS = 50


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
        if kind == QEvent.Type.ChildAdded and self._is_source(obj):
            view = view_of(obj) if isinstance(obj, QtWidgets.QWidget) else None
            if view is None or view.dragEnabled():
                self.started = True
        elif kind == QEvent.Type.Drop:
            self.dropped = True
        return False


logger = logging.getLogger(__name__)


def _watch_targets(sources: list[object], destination: object) -> list[QtCore.QObject]:
    """Objects that see a gesture's ``ChildAdded`` (sources) and ``Drop`` (destination) events.

    The drop is delivered to the widget under the cursor, which may be a child of the
    destination (an item view's viewport), so the destination's whole widget subtree is watched.
    """
    targets: list[QtCore.QObject] = []
    seen: set[int] = set()

    def add(obj: object) -> None:
        if isinstance(obj, QtCore.QObject) and id(obj) not in seen:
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
        logger.debug("could not remove the drag watch from a %s: %s", type(target).__name__, exc)


NATIVE_DRAG_WATCHDOG_MS = 3000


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
        except Exception:
            # Best effort at a process-wide boundary: a failed cancel must not raise out of a timer.
            logger.debug("native drag watchdog could not send Escape", exc_info=True)

    timer.timeout.connect(_cancel)
    timer.start(NATIVE_DRAG_WATCHDOG_MS)
    return timer


def _item_texts(view: QtWidgets.QAbstractItemView) -> list[str]:
    model: QtCore.QAbstractItemModel | None = view.model()
    if model is None:
        return []
    role = Qt.ItemDataRole.DisplayRole
    count = min(model.rowCount(), MAX_LISTED_ITEMS)
    return [str(model.index(r, 0).data(role)) for r in range(count)]


def _path(start: QtCore.QPoint, end: QtCore.QPoint, steps: int, nudge: int) -> list[QtCore.QPoint]:
    """Global points from start to end; the first is past the drag-start distance."""
    dx, dy = end.x() - start.x(), end.y() - start.y()
    length = (dx * dx + dy * dy) ** 0.5
    points: list[QtCore.QPoint] = []
    if length > nudge + 1:
        points.append(
            QPoint(round(start.x() + dx / length * nudge), round(start.y() + dy / length * nudge))
        )
    n = max(1, int(steps))
    points.extend(
        QPoint(round(start.x() + dx * i / n), round(start.y() + dy * i / n))
        for i in range(1, n + 1)
    )
    return points


def _drop_event(
    cls: type[QtGui.QDropEvent],
    pos: QtCore.QPoint,
    actions: QtCore.Qt.DropAction,
    mime: QtCore.QMimeData,
    buttons: QtCore.Qt.MouseButton,
    mods: QtCore.Qt.KeyboardModifier,
) -> QtGui.QDropEvent:
    try:
        return cls(QPointF(pos), actions, mime, buttons, mods)
    except TypeError:
        return cls(pos, actions, mime, buttons, mods)


class DragDrop:
    """``drag`` RPC method."""

    def __init__(self, registry: RefRegistry) -> None:
        self._registry = registry
        self._quick = QuickInput(registry)

    def drag(
        self,
        source: Any,
        target: Any = None,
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
    ) -> dict[str, Any]:
        """Press at ``source``, move in ``steps`` and release at ``target`` (or ``delta``).

        A ``source`` that is a QQuickItem is dragged with real pointer events delivered to its
        QQuickWindow (Flickable flicks, Slider handles, MouseArea/DragHandler drags, ``Drag``
        attached properties); ``kind``/``mode`` are ignored there and ``force`` skips the
        actionability check.
        """
        check_mode(input_mode)
        if kind not in DRAG_KINDS:
            raise ValueError(f"kind must be one of {DRAG_KINDS}, got {kind!r}")
        if mode not in DRAG_MODES:
            raise ValueError(f"mode must be one of {DRAG_MODES}, got {mode!r}")
        if drop_position not in ("on", "before", "after"):
            raise ValueError("drop_position must be on, before or after")
        if button not in _BUTTON_MAP:
            raise ValueError(f"button must be one of {sorted(_BUTTON_MAP)}")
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
        dst = self._destination(target, delta, start, drop_position)
        end = dst.global_point if dst is not None else start + QPoint(int(delta[0]), int(delta[1]))  # type: ignore[index]
        if mode == "mime" and input_mode == "os":
            raise ValueError(
                "mode='mime' synthesizes events; it cannot be used with input_mode='os'"
            )

        drag_distance = QApplication.startDragDistance()
        points = _path(start, end, steps, drag_distance + 2)
        source_view = view_of(src.widget)
        source_index = None
        if source_view is not None and (
            spec.get("row") is not None or spec.get("text") is not None
        ):
            source_index = find_index(
                source_view, spec.get("row"), spec.get("text"), int(spec.get("column", 0))
            )

        result: dict[str, Any] = {
            "ok": True,
            "kind": kind,
            "input_mode": input_mode,
            "source": describe(self._registry, src.widget),
            "from": [start.x(), start.y()],
            "to": [end.x(), end.y()],
        }
        if dst is not None:
            result["target"] = describe(self._registry, dst.widget)

        watch = _DragWatch([w for w in (src.widget, source_view) if w is not None])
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
            watched = _watch_targets(
                [w for w in (src.widget, source_view) if w is not None],
                dst.widget if dst is not None else None,
            )
            for target in watched:
                target.installEventFilter(watch)
            watchdog = _arm_native_drag_watchdog() if kind == "drag" else None
            try:
                self._gesture(
                    src, start, points, button, modifiers, mods, input_mode, delay, hold_ms
                )
            finally:
                for target in watched:
                    _remove_watch(target, watch)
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
            result.update(
                self._synthetic_drop(
                    src, source_view, source_index, dst, points, end, mime, button, modifiers
                )
            )
        elif mode == "mime":
            raise ValueError("mode='mime' only applies to kind='drag'")

        if splitter is not None:
            result["sizes"] = list(splitter.sizes())
        dest_view = view_of(dst.widget) if dst is not None else None
        for view in {id(v): v for v in (source_view, dest_view) if v is not None}.values():
            result.setdefault("items", {})[view.objectName() or type(view).__name__] = _item_texts(
                view
            )
        pump(0)
        return result

    # ----------------------------------------------------------------- pieces
    def _source(
        self, spec: dict[str, Any], kind: str, handle: int | None
    ) -> tuple[Target, QtWidgets.QSplitter | None]:
        if kind != "splitter":
            return resolve_spec(self._registry, spec), None
        widget = resolve_widget(self._registry, str(spec["ref"]))
        splitter = widget if isinstance(widget, QSplitter) else widget.findChild(QSplitter)
        if splitter is None:
            raise ValueError("kind='splitter' needs a QSplitter ref")
        index = 1 if handle is None else int(handle)
        if not 1 <= index < splitter.count():
            raise ValueError(f"handle must be 1..{splitter.count() - 1} for this splitter")
        grip = splitter.handle(index)
        return Target(grip, grip.rect().center()), splitter

    def _destination(
        self, target: object, delta: list[int] | None, start: QtCore.QPoint, drop_position: str
    ) -> Target | None:
        if target is not None:
            return resolve_spec(self._registry, as_spec(target), edge=drop_position)
        if delta is None:
            raise ValueError("Give a target (ref/row/tab/position) or delta=[dx, dy]")
        end = start + QPoint(int(delta[0]), int(delta[1]))
        widget = QApplication.widgetAt(end)
        if widget is None:
            return None
        return Target(widget, widget.mapFromGlobal(end))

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
            steps.append(functools.partial(pointer.move, point))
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
    ) -> dict[str, Any]:
        if dst is None:
            raise ValueError("No widget under the drop point")
        mime, persistent = self._build_mime(src, source_view, source_index, mime_spec)
        move, copy = Qt.DropAction.MoveAction, Qt.DropAction.CopyAction
        actions = move | copy
        intended = self._intended_action(source_view)
        buttons = _BUTTON_MAP[button]
        from qtpy_mcp.probe.interactor import _parse_modifiers

        qmods = _parse_modifiers(modifiers)
        dest = dst.widget
        dest_view = view_of(dest)

        restore_mode = None
        if (
            dest_view is not None
            and dest_view.dragDropMode() == QAbstractItemView.DragDropMode.InternalMove
        ):
            # InternalMove only accepts drops whose source() is the view; synthesized
            # events have none, so accept them as a normal move and remove the source below.
            restore_mode = dest_view.dragDropMode()
            dest_view.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        try:
            local = [dest.mapFromGlobal(p) for p in points]
            enter = _drop_event(QtGui.QDragEnterEvent, local[0], actions, mime, buttons, qmods)
            QApplication.sendEvent(dest, enter)
            enter.setDropAction(intended)
            for pos in local:
                move_event = _drop_event(QtGui.QDragMoveEvent, pos, actions, mime, buttons, qmods)
                move_event.setDropAction(intended)
                QApplication.sendEvent(dest, move_event)
            drop = _drop_event(
                QtGui.QDropEvent, dest.mapFromGlobal(end), actions, mime, buttons, qmods
            )
            drop.setDropAction(intended)
            QApplication.sendEvent(dest, drop)
            accepted = bool(drop.isAccepted())
            action = drop.dropAction()
            if intended != move and action == move:
                intended = move
            if not accepted:
                QApplication.sendEvent(dest, QtGui.QDragLeaveEvent())
        finally:
            if restore_mode is not None and dest_view is not None:
                dest_view.setDragDropMode(restore_mode)
        removed = 0
        if accepted and move in (action, intended) and source_view is not None:
            removed = self._remove_sources(source_view, persistent)
        pump(0)
        return {"accepted": accepted, "dropped": accepted, "removed_source_rows": removed,
                "mime_formats": list(mime.formats())}  # fmt: skip

    @staticmethod
    def _intended_action(
        source_view: QtWidgets.QAbstractItemView | None,
    ) -> QtCore.Qt.DropAction:
        """The action a real drag from this view would use (see QAbstractItemView::startDrag)."""
        move: QtCore.Qt.DropAction = Qt.DropAction.MoveAction
        copy: QtCore.Qt.DropAction = Qt.DropAction.CopyAction
        if source_view is None:
            return copy
        if source_view.dragDropMode() == QAbstractItemView.DragDropMode.InternalMove:
            return move
        default = source_view.defaultDropAction()
        return copy if default == Qt.DropAction.IgnoreAction else default

    def _build_mime(
        self,
        src: Target,
        source_view: QtWidgets.QAbstractItemView | None,
        source_index: QtCore.QModelIndex | None,
        mime_spec: dict[str, str] | None,
    ) -> tuple[QtCore.QMimeData, list[QtCore.QPersistentModelIndex]]:
        persistent: list[QtCore.QPersistentModelIndex] = []
        mime = QMimeData()
        if mime_spec:
            for fmt, value in mime_spec.items():
                if fmt == "text/plain":
                    mime.setText(str(value))
                else:
                    mime.setData(fmt, QtCore.QByteArray(str(value).encode("utf-8")))
            return mime, persistent
        if source_view is not None:
            selection = source_view.selectionModel()
            if source_index is not None and selection is not None:
                source_view.setCurrentIndex(source_index)
                selection.select(
                    source_index, scoped(QtCore.QItemSelectionModel).SelectionFlag.ClearAndSelect
                )
            indexes = list(source_view.selectedIndexes())
            if indexes:
                persistent = [QtCore.QPersistentModelIndex(i) for i in indexes]
                built = source_view.model().mimeData(indexes)
                if built is not None:
                    return built, persistent
        widget = src.widget
        if isinstance(
            widget,
            QtWidgets.QLabel | QtWidgets.QLineEdit | QtWidgets.QAbstractButton,
        ):
            mime.setText(widget.text())
        return mime, persistent

    @staticmethod
    def _remove_sources(
        view: QtWidgets.QAbstractItemView, persistent: list[QtCore.QPersistentModelIndex]
    ) -> int:
        model = view.model()
        removed = 0
        rows = [p for p in persistent if p.isValid() and p.column() == 0]
        for index in sorted(rows, key=lambda p: (p.parent().row(), p.row()), reverse=True):
            if index.isValid() and model.removeRow(index.row(), index.parent()):
                removed += 1
        return removed


__all__ = ["DragDrop", "os_input", "resolve_target"]
