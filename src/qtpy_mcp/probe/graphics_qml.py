"""QGraphicsView item interaction and basic QML (QQuickItem) inspection."""

from __future__ import annotations

from qtpy_mcp.json_types import JsonList
from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._qt import Q_ARG, QT_BINDING, QtCore, QtGui, QtWidgets, native, scoped
from qtpy_mcp.probe._quick_protocols import QuickItemLike
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.reply_types import (
    GraphicsReply,
    QmlItem,
    QmlItemsReply,
    QmlPropertyReply,
)

QApplication = QtWidgets.QApplication
QGraphicsView = QtWidgets.QGraphicsView
QPointF = QtCore.QPointF
QEvent = scoped(QtCore.QEvent)
Qt = scoped(QtCore.Qt)
QMouseEvent = QtGui.QMouseEvent

DRAG_STEPS = 6
MAX_QML_NODES = 500


class GraphicsQmlActions:
    """Click/drag QGraphicsItems; list QML item trees (when QtQuick is available)."""

    def __init__(self, registry: RefRegistry) -> None:
        self._registry = registry

    # --------------------------------------------------------------- graphics

    def graphics(
        self,
        ref: str,
        action: str = "click",
        item: int | None = None,
        text: str | None = None,
        to: list[float] | None = None,
        to_item: int | None = None,
        button: str = "left",
        double: bool = False,
    ) -> GraphicsReply:
        """Click, double-click or drag a scene item in a QGraphicsView.

        ``item`` is the index from ``qt_scene_snapshot`` (or pass ``text`` to match a text
        item). ``action`` is ``click`` or ``drag``; a drag ends at scene point ``to``
        ``[x, y]`` or the centre of ``to_item``. Real mouse events go to the viewport, so
        movable/selectable flags are honoured.
        """
        view = self._registry.resolve_or_raise(ref)
        _quick.reject_quick(
            view, ref, "a QGraphicsView", "Click or drag Quick items with qt_click or qt_drag."
        )
        if not isinstance(view, QGraphicsView):
            raise ValueError(f"Ref {ref} is not a QGraphicsView")
        scene = view.scene()
        if scene is None:
            raise ValueError("No scene attached to view")
        items = scene.items()
        target = self._pick(items, item, text)
        start = target.sceneBoundingRect().center()
        qt_button = Qt.MouseButton.RightButton if button == "right" else Qt.MouseButton.LeftButton

        if action == "click":
            self._press_release(view, start, qt_button, double)
        elif action == "drag":
            if to is not None:
                end = QPointF(float(to[0]), float(to[1]))
            elif to_item is not None:
                end = self._pick(items, to_item, None).sceneBoundingRect().center()
            else:
                raise ValueError("drag needs to=[x, y] or to_item")
            self._drag(view, start, end, qt_button)
        else:
            raise ValueError(f"Unknown action {action!r} (click, drag)")

        QApplication.processEvents()
        pos = target.pos()
        return {
            "ok": True,
            "class": type(target).__name__,
            "pos": [pos.x(), pos.y()],
            "selected": bool(target.isSelected()),
        }

    @staticmethod
    def _pick(
        items: list[QtWidgets.QGraphicsItem], index: int | None, text: str | None
    ) -> QtWidgets.QGraphicsItem:
        if index is not None:
            if index < 0 or index >= len(items):
                raise ValueError(f"item {index} out of range (0..{len(items) - 1})")
            return items[index]
        if text is not None:
            for candidate in items:
                if (
                    isinstance(candidate, QtWidgets.QGraphicsTextItem)
                    and text in candidate.toPlainText()
                ):
                    return candidate
            raise ValueError(f"No text item containing {text!r}")
        raise ValueError("Provide item (index) or text")

    @staticmethod
    def _viewport_point(view: QGraphicsView, scene_pos: QPointF) -> tuple[QPointF, QPointF]:
        local = view.mapFromScene(scene_pos)
        point = QPointF(float(local.x()), float(local.y()))
        viewport = view.viewport()
        return point, QPointF(viewport.mapToGlobal(local))

    def _send(
        self,
        view: QGraphicsView,
        kind: QtCore.QEvent.Type,
        scene_pos: QPointF,
        button: QtCore.Qt.MouseButton,
        buttons: QtCore.Qt.MouseButton,
        mods: QtCore.Qt.KeyboardModifier | None = None,
    ) -> None:
        local, global_pos = self._viewport_point(view, scene_pos)
        mods = Qt.KeyboardModifier.NoModifier if mods is None else mods
        event = QMouseEvent(kind, local, global_pos, button, buttons, mods)
        QApplication.sendEvent(view.viewport(), event)

    def _press_release(
        self, view: QGraphicsView, pos: QPointF, button: QtCore.Qt.MouseButton, double: bool
    ) -> None:
        none = Qt.MouseButton.NoButton
        press = QEvent.Type.MouseButtonPress
        release = QEvent.Type.MouseButtonRelease
        self._send(view, press, pos, button, button)
        self._send(view, release, pos, button, none)
        if double:
            self._send(view, QEvent.Type.MouseButtonDblClick, pos, button, button)
            self._send(view, release, pos, button, none)

    def _drag(
        self, view: QGraphicsView, start: QPointF, end: QPointF, button: QtCore.Qt.MouseButton
    ) -> None:
        none = Qt.MouseButton.NoButton
        self._send(view, QEvent.Type.MouseButtonPress, start, button, button)
        for step in range(1, DRAG_STEPS + 1):
            t = step / DRAG_STEPS
            point = QPointF(
                start.x() + (end.x() - start.x()) * t, start.y() + (end.y() - start.y()) * t
            )
            self._send(view, QEvent.Type.MouseMove, point, none, button)
            QApplication.processEvents()
        self._send(view, QEvent.Type.MouseButtonRelease, end, button, none)

    # -------------------------------------------------------------------- QML

    def qml_items(self, ref: str | None = None, max_depth: int = 8) -> QmlItemsReply:
        """List the QQuickItem tree of a QQuickWidget / QQuickView / QQuickWindow.

        Without ``ref`` every open Quick window is searched (popups included). Returns
        ``{"available": False}`` when the binding has no QtQuick.
        """
        if _quick.quick_module() is None:
            return {"available": False, "reason": f"{QT_BINDING}.QtQuick is not installed"}

        roots: list[QuickItemLike] = []
        if ref is not None:
            obj = self._registry.resolve_or_raise(ref)
            root = _quick.root_item(obj)
            if root is None:
                raise ValueError(f"Ref {ref} ({type(obj).__name__}) has no QML root item")
            roots.append(root)
        else:
            roots.extend(_quick.content_roots())
        counter = [0]
        trees = [self._item(r, max_depth, counter) for r in roots]
        return {"available": True, "roots": trees, "truncated": counter[0] >= MAX_QML_NODES}

    def _item(self, item: QuickItemLike, depth: int, counter: list[int]) -> QmlItem:
        counter[0] += 1
        info: QmlItem = {
            "ref": self._registry.register(item, "q"),
            "class": _quick.item_class_name(item),
            "objectName": item.objectName(),
            "id": _quick.item_id(item),
            "x": item.x(),
            "y": item.y(),
            "width": item.width(),
            "height": item.height(),
            "visible": item.isVisible(),
            "enabled": item.isEnabled(),
        }
        for prop in ("text", "source", "color", "checked", "value", "currentIndex"):
            if _quick.has_property(item, prop):
                info[prop] = _quick.plain(item.property(prop))
        children = _quick.child_items(item)
        if depth > 0 and counter[0] < MAX_QML_NODES:
            info["children"] = [
                self._item(c, depth - 1, counter) for c in children if counter[0] < MAX_QML_NODES
            ]
        elif children:
            info["children_hidden"] = len(children)
        return info

    def qml_property(
        self,
        ref: str,
        action: str = "get",
        name: str = "",
        value: object = None,
        args: JsonList | None = None,
    ) -> QmlPropertyReply:
        """Read/write properties and list members of a QML item, window or any QObject.

        ``action``: ``get`` / ``set`` (need ``name``; ``set`` also ``value``), ``list``
        (declared properties with values), ``signals``, ``methods`` (invokable), ``call``
        (invoke method ``name`` with ``args``; QML functions take and return plain values).
        """
        obj = self._registry.resolve_or_raise(ref)
        if _quick.is_quick_widget(obj):
            obj = _quick.root_item(obj) or obj
        info: QmlPropertyReply = {"ref": ref, "class": self._class(obj)}
        qobj = _quick.as_qobject(obj)
        if action == "list":
            info["properties"] = _quick.list_properties(qobj)
        elif action == "signals":
            info["signals"] = _quick.list_signals(qobj)
        elif action == "methods":
            info["methods"] = _quick.list_methods(qobj)
        elif action == "get":
            self._need_name(name, action)
            info["name"] = name
            info["value"] = _quick.plain(_quick.read_property(qobj, name))
        elif action == "set":
            self._need_name(name, action)
            info["name"] = name
            info["value"] = _quick.plain(_quick.write_property(qobj, name, value))
            QApplication.processEvents()
        elif action == "call":
            self._need_name(name, action)
            info["name"] = name
            info["result"] = _quick.plain(self._call(qobj, name, args or []))
            QApplication.processEvents()
        else:
            raise ValueError(f"Unknown action {action!r} (get, set, list, signals, methods, call)")
        return info

    @staticmethod
    def _class(obj: object) -> str:
        return _quick.item_class_name(obj) if _quick.is_item(obj) else type(obj).__name__

    @staticmethod
    def _need_name(name: str, action: str) -> None:
        if not name:
            raise ValueError(f"action {action!r} needs name")

    @staticmethod
    def _call(obj: QtCore.QObject, name: str, args: JsonList) -> object:
        """Invoke a QML function / ``Q_INVOKABLE`` / slot by name with plain-value arguments."""
        known = {m["name"] for m in _quick.list_methods(obj, include_base=True)}
        if name not in known:
            raise ValueError(f"{type(obj).__name__} has no invokable method {name!r}")
        if Q_ARG is None:
            # PySide2 ships no Q_ARG/Q_RETURN_ARG; its meta-object methods (a QML
            # ``function`` shows up as a ``Method``/``Slot``) are still callable directly.
            attribute = getattr(obj, name) if hasattr(obj, name) else None
            if not callable(attribute):
                raise ValueError(f"{type(obj).__name__} has no invokable method {name!r}")
            return attribute(*args)
        meta_object = QtCore.QMetaObject
        direct = Qt.ConnectionType.DirectConnection
        core = native("QtCore")
        ret = core.Q_RETURN_ARG("QVariant") if hasattr(core, "Q_RETURN_ARG") else None
        call_args = [Q_ARG("QVariant", a) for a in args]
        if ret is not None:
            return meta_object.invokeMethod(obj, name, direct, ret, *call_args)  # type: ignore[call-overload]
        return meta_object.invokeMethod(obj, name, direct, *call_args)  # type: ignore[call-overload]
