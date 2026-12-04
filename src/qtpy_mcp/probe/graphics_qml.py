"""QGraphicsView item interaction and basic QML (QQuickItem) inspection."""

from __future__ import annotations

import importlib
from typing import Any

from qtpy_mcp.probe._qt import QT_BINDING, QtCore, QtGui, QtWidgets, scoped
from qtpy_mcp.probe.ref_registry import RefRegistry

QApplication = QtWidgets.QApplication
QGraphicsView = QtWidgets.QGraphicsView
QPointF = QtCore.QPointF
QEvent = scoped(QtCore.QEvent)
Qt = scoped(QtCore.Qt)
QMouseEvent = QtGui.QMouseEvent

DRAG_STEPS = 6
MAX_QML_NODES = 500


def _quick() -> Any | None:
    """The binding's QtQuick module, or ``None`` when it is not installed."""
    try:
        return importlib.import_module(f"{QT_BINDING}.QtQuick")
    except ImportError:
        return None


def _plain(value: Any) -> Any:
    if isinstance(value, (bool, int, float, str)) or value is None:
        return value
    return str(value)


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
    ) -> dict[str, Any]:
        """Click, double-click or drag a scene item in a QGraphicsView.

        ``item`` is the index from ``qt_scene_snapshot`` (or pass ``text`` to match a text
        item). ``action`` is ``click`` or ``drag``; a drag ends at scene point ``to``
        ``[x, y]`` or the centre of ``to_item``. Real mouse events go to the viewport, so
        movable/selectable flags are honoured.
        """
        view = self._registry.resolve_or_raise(ref)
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
    def _pick(items: list[Any], index: int | None, text: str | None) -> Any:
        if index is not None:
            if index < 0 or index >= len(items):
                raise ValueError(f"item {index} out of range (0..{len(items) - 1})")
            return items[index]
        if text is not None:
            for candidate in items:
                if hasattr(candidate, "toPlainText") and text in candidate.toPlainText():
                    return candidate
            raise ValueError(f"No text item containing {text!r}")
        raise ValueError("Provide item (index) or text")

    @staticmethod
    def _viewport_point(view: Any, scene_pos: Any) -> tuple[QPointF, QPointF]:
        local = view.mapFromScene(scene_pos)
        point = QPointF(float(local.x()), float(local.y()))
        viewport = view.viewport()
        return point, QPointF(viewport.mapToGlobal(local))

    def _send(
        self, view: Any, kind: Any, scene_pos: Any, button: Any, buttons: Any, mods: Any = None
    ) -> None:
        local, global_pos = self._viewport_point(view, scene_pos)
        mods = Qt.KeyboardModifier.NoModifier if mods is None else mods
        event = QMouseEvent(kind, local, global_pos, button, buttons, mods)
        QApplication.sendEvent(view.viewport(), event)

    def _press_release(self, view: Any, pos: Any, button: Any, double: bool) -> None:
        none = Qt.MouseButton.NoButton
        press = QEvent.Type.MouseButtonPress
        release = QEvent.Type.MouseButtonRelease
        self._send(view, press, pos, button, button)
        self._send(view, release, pos, button, none)
        if double:
            self._send(view, QEvent.Type.MouseButtonDblClick, pos, button, button)
            self._send(view, release, pos, button, none)

    def _drag(self, view: Any, start: Any, end: Any, button: Any) -> None:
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

    def qml_items(self, ref: str | None = None, max_depth: int = 8) -> dict[str, Any]:
        """List the QQuickItem tree of a QQuickWidget / QQuickView / QQuickWindow.

        Without ``ref`` every open Quick window is searched. Returns
        ``{"available": False}`` when the binding has no QtQuick.
        """
        quick = _quick()
        if quick is None:
            return {"available": False, "reason": f"{QT_BINDING}.QtQuick is not installed"}

        roots: list[Any] = []
        if ref is not None:
            obj = self._registry.resolve_or_raise(ref)
            root = self._root_item(obj, quick)
            if root is None:
                raise ValueError(f"Ref {ref} ({type(obj).__name__}) has no QML root item")
            roots.append(root)
        else:
            roots.extend(self._discover_roots(quick))
        counter = [0]
        trees = [self._item(r, quick, max_depth, counter) for r in roots]
        return {"available": True, "roots": trees, "truncated": counter[0] >= MAX_QML_NODES}

    @staticmethod
    def _root_item(obj: Any, quick: Any) -> Any:
        if isinstance(obj, quick.QQuickItem):
            return obj
        if hasattr(obj, "rootObject"):  # QQuickView / QQuickWidget
            return obj.rootObject()
        if isinstance(obj, quick.QQuickWindow):
            return obj.contentItem()
        return None

    def _discover_roots(self, quick: Any) -> list[Any]:
        roots: list[Any] = []
        for window in QApplication.allWindows():
            if isinstance(window, quick.QQuickWindow):
                root = self._root_item(window, quick)
                if root is not None:
                    roots.append(root)
        try:
            qw = importlib.import_module(f"{QT_BINDING}.QtQuickWidgets").QQuickWidget
        except ImportError:
            return roots
        for widget in QApplication.allWidgets():
            if isinstance(widget, qw) and widget.rootObject() is not None:
                roots.append(widget.rootObject())
        return roots

    def _item(self, item: Any, quick: Any, depth: int, counter: list[int]) -> dict[str, Any]:
        counter[0] += 1
        meta = item.metaObject()
        class_name = str(meta.className()) if meta is not None else type(item).__name__
        info: dict[str, Any] = {
            "ref": self._registry.register(item, "q"),
            "class": class_name.split("_QML_")[0],
            "objectName": item.objectName(),
            "x": item.x(),
            "y": item.y(),
            "width": item.width(),
            "height": item.height(),
            "visible": item.isVisible(),
            "enabled": item.isEnabled(),
        }
        for prop in ("text", "source", "color", "checked", "value", "currentIndex"):
            val = item.property(prop)
            if val is not None:
                info[prop] = _plain(val)
        children = list(item.childItems())
        if depth > 0 and counter[0] < MAX_QML_NODES:
            info["children"] = [
                self._item(c, quick, depth - 1, counter)
                for c in children
                if counter[0] < MAX_QML_NODES
            ]
        elif children:
            info["children_hidden"] = len(children)
        return info
