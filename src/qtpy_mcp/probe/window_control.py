"""Window control, resize sweeps, minimum-size search and dock/toolbar control."""

from __future__ import annotations

import base64
from typing import Any

from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._qt import QtCore, QtGui, QtWidgets, scoped
from qtpy_mcp.probe.layout_inspector import CLIPPING_TYPES, LayoutInspector
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.screenshotter import Screenshotter

QApplication = QtWidgets.QApplication
QWidget = QtWidgets.QWidget
QMainWindow = QtWidgets.QMainWindow
QDockWidget = QtWidgets.QDockWidget
QToolBar = QtWidgets.QToolBar
Qt = scoped(QtCore.Qt)

WINDOW_ACTIONS = ("get", "resize", "move", "maximize", "minimize", "restore", "fullscreen", "close")
DOCK_ACTIONS = (
    "list",
    "float",
    "dock",
    "tab",
    "move",
    "resize",
    "save_state",
    "restore_state",
)
MAX_SWEEP_SIZES = 20
_AREAS = {
    "left": Qt.DockWidgetArea.LeftDockWidgetArea,
    "right": Qt.DockWidgetArea.RightDockWidgetArea,
    "top": Qt.DockWidgetArea.TopDockWidgetArea,
    "bottom": Qt.DockWidgetArea.BottomDockWidgetArea,
}
_TOOLBAR_AREAS = {
    "left": Qt.ToolBarArea.LeftToolBarArea,
    "right": Qt.ToolBarArea.RightToolBarArea,
    "top": Qt.ToolBarArea.TopToolBarArea,
    "bottom": Qt.ToolBarArea.BottomToolBarArea,
}


def _pump(app: Any, rounds: int = 3) -> None:
    if app is None:
        return
    for _ in range(rounds):
        app.processEvents()


def _states(window: Any) -> list[str]:
    out = []
    if window.isMinimized():
        out.append("minimized")
    if window.isMaximized():
        out.append("maximized")
    if window.isFullScreen():
        out.append("fullscreen")
    return out or ["normal"]


def _visibility(name: str) -> Any:
    return getattr(QtGui.QWindow.Visibility, name)


class _QuickWindow:
    """A ``QWindow`` that answers the few ``QWidget`` window calls this module makes."""

    def __init__(self, window: Any) -> None:
        self.raw = window

    def __getattr__(self, name: str) -> Any:
        return getattr(self.raw, name)

    def windowTitle(self) -> str:
        return str(self.raw.title())

    def move(self, x: int, y: int) -> None:
        self.raw.setPosition(x, y)

    def layout(self) -> None:
        return None

    def minimumSizeHint(self) -> Any:
        return QtCore.QSize(self.raw.minimumWidth(), self.raw.minimumHeight())

    def isMinimized(self) -> bool:
        return bool(self.raw.visibility() == _visibility("Minimized"))

    def isMaximized(self) -> bool:
        return bool(self.raw.visibility() == _visibility("Maximized"))

    def isFullScreen(self) -> bool:
        return bool(self.raw.visibility() == _visibility("FullScreen"))


class WindowControl:
    """Top-level window actions, responsive-layout probing and dock management."""

    def __init__(
        self,
        registry: RefRegistry,
        layout_inspector: LayoutInspector,
        screenshotter: Screenshotter,
    ) -> None:
        self._registry = registry
        self._layout = layout_inspector
        self._screenshotter = screenshotter
        self._saved_states: dict[str, str] = {}

    # --- helpers -----------------------------------------------------------------

    def _window(self, ref: str | None) -> Any:
        if ref:
            obj = self._registry.resolve_or_raise(ref)
            if isinstance(obj, QWidget):
                return obj.window()
            if _quick.is_quick(obj):
                window = _quick.owning_window(obj)
                if window is None:
                    raise ValueError(f"Ref {ref} is not shown in a window")
                return _QuickWindow(window)
            raise ValueError(f"Ref {ref} ({type(obj).__name__}) is not a QWidget or Quick item")
        app = QApplication.instance()
        if app is None:
            raise ValueError("No QApplication running")
        active = app.activeWindow()
        if active is not None:
            return active
        for w in app.topLevelWidgets():
            if w.isVisible():
                return w
        for quick_window in _quick.quick_windows():
            if quick_window.isVisible():
                return _QuickWindow(quick_window)
        raise ValueError("No visible top-level window")

    def _issues(self, window: Any) -> list[dict[str, Any]]:
        if isinstance(window, _QuickWindow):
            issues: list[dict[str, Any]] = []
            self._layout.check_quick_window(window.raw, issues)
            return issues
        return self._layout.check_window(window)

    def _describe(self, window: Any) -> dict[str, Any]:
        g = window.geometry()
        hint = window.minimumSizeHint()
        return {
            "ref": self._registry.register(getattr(window, "raw", window), prefix="w"),
            "title": window.windowTitle(),
            "x": g.x(),
            "y": g.y(),
            "width": g.width(),
            "height": g.height(),
            "state": _states(window),
            "visible": window.isVisible(),
            "min_size_hint": [hint.width(), hint.height()],
        }

    def _set_size(self, window: Any, width: int, height: int) -> tuple[int, int]:
        app = QApplication.instance()
        if window.isMaximized() or window.isFullScreen() or window.isMinimized():
            window.showNormal()
        window.resize(width, height)
        _pump(app)
        layout = window.layout()
        if layout is not None:
            layout.activate()
        _pump(app)
        return int(window.width()), int(window.height())

    # --- window actions ----------------------------------------------------------

    def window(
        self,
        action: str,
        ref: str | None = None,
        width: int | None = None,
        height: int | None = None,
        x: int | None = None,
        y: int | None = None,
    ) -> dict[str, Any]:
        if action not in WINDOW_ACTIONS:
            raise ValueError(f"Unknown action {action!r}; use one of {', '.join(WINDOW_ACTIONS)}")
        window = self._window(ref)
        app = QApplication.instance()
        if action == "resize":
            if width is None or height is None:
                raise ValueError("resize needs width and height")
            if width < 1 or height < 1:
                raise ValueError("width and height must be positive")
            self._set_size(window, width, height)
        elif action == "move":
            if x is None or y is None:
                raise ValueError("move needs x and y")
            window.move(x, y)
        elif action == "maximize":
            window.showMaximized()
        elif action == "minimize":
            window.showMinimized()
        elif action == "restore":
            window.showNormal()
        elif action == "fullscreen":
            window.showFullScreen()
        elif action == "close":
            title = window.windowTitle()
            closed = window.close()
            _pump(app)
            return {"closed": bool(closed) and not window.isVisible(), "title": title}
        _pump(app)
        return self._describe(window)

    # --- responsive layout -------------------------------------------------------

    def _sweep_point(self, window: Any, w: int, h: int, screenshot: bool) -> dict[str, Any]:
        actual_w, actual_h = self._set_size(window, w, h)
        issues = self._issues(window)
        point: dict[str, Any] = {
            "requested": [w, h],
            "actual": [actual_w, actual_h],
            "constrained": (actual_w, actual_h) != (w, h),
            "issues": issues,
            "clipping": sum(1 for i in issues if i["type"] in CLIPPING_TYPES),
        }
        if screenshot:
            ref = self._registry.register(getattr(window, "raw", window), prefix="w")
            point["screenshot"] = self._screenshotter.screenshot(ref=ref)
        return point

    def resize_sweep(
        self,
        sizes: list[list[int]],
        ref: str | None = None,
        screenshot: bool = True,
    ) -> dict[str, Any]:
        if not sizes:
            raise ValueError("sizes must not be empty")
        if len(sizes) > MAX_SWEEP_SIZES:
            raise ValueError(f"At most {MAX_SWEEP_SIZES} sizes per sweep")
        for size in sizes:
            if len(size) != 2 or size[0] < 1 or size[1] < 1:
                raise ValueError(f"Bad size {size!r}; expected [width, height]")
        window = self._window(ref)
        original = window.geometry()
        was_normal = _states(window) == ["normal"]
        points = []
        try:
            for size in sizes:
                points.append(self._sweep_point(window, int(size[0]), int(size[1]), screenshot))
        finally:
            if was_normal:
                self._set_size(window, original.width(), original.height())
        return {"window": self._describe(window), "points": points}

    def _clipping_keys(self, window: Any) -> set[tuple[Any, ...]]:
        return {(i["type"], i["ref"]) for i in self._issues(window) if i["type"] in CLIPPING_TYPES}

    def _clean(self, window: Any, w: int, h: int, baseline: set[tuple[Any, ...]]) -> bool:
        actual_w, actual_h = self._set_size(window, w, h)
        if (actual_w, actual_h) != (w, h):
            return False  # a minimum size constraint stopped the shrink
        return not (self._clipping_keys(window) - baseline)

    def find_min_size(
        self,
        ref: str | None = None,
        start_width: int | None = None,
        start_height: int | None = None,
    ) -> dict[str, Any]:
        """Smallest window size that adds no clipping issues compared with the start size."""
        window = self._window(ref)
        original = window.geometry()
        was_normal = _states(window) == ["normal"]
        start_w = start_width or max(original.width(), 800)
        start_h = start_height or max(original.height(), 600)
        try:
            self._set_size(window, start_w, start_h)
            baseline = self._clipping_keys(window)
            # Shrink width first (full height), then height at that width.
            lo, hi = 1, start_w
            while lo < hi:
                mid = (lo + hi) // 2
                if self._clean(window, mid, start_h, baseline):
                    hi = mid
                else:
                    lo = mid + 1
            min_w = hi
            lo, hi = 1, start_h
            while lo < hi:
                mid = (lo + hi) // 2
                if self._clean(window, min_w, mid, baseline):
                    hi = mid
                else:
                    lo = mid + 1
            min_h = hi
            final = self._set_size(window, min_w, min_h)
            verified = final == (min_w, min_h) and not (self._clipping_keys(window) - baseline)
            result: dict[str, Any] = {
                "min_width": min_w,
                "min_height": min_h,
                "verified": verified,
                "start": [start_w, start_h],
                "preexisting_issues": len(baseline),
            }
        finally:
            if was_normal:
                self._set_size(window, original.width(), original.height())
        return result

    # --- docks and toolbars ------------------------------------------------------

    def _main_window(self, obj: Any) -> Any:
        if isinstance(obj, QMainWindow):
            return obj
        node = obj.parentWidget() if hasattr(obj, "parentWidget") else None
        while node is not None:
            if isinstance(node, QMainWindow):
                return node
            node = node.parentWidget()
        raise ValueError("Widget is not inside a QMainWindow")

    def _dock_info(self, mw: Any, dock: Any) -> dict[str, Any]:
        area = mw.dockWidgetArea(dock)
        area_name = next((k for k, v in _AREAS.items() if v == area), "none")
        return {
            "ref": self._registry.register(dock, prefix="w"),
            "kind": "dock",
            "title": dock.windowTitle(),
            "object_name": dock.objectName(),
            "floating": dock.isFloating(),
            "area": area_name,
            "tabbed_with": [d.windowTitle() for d in mw.tabifiedDockWidgets(dock)],
            "visible": dock.isVisible(),
            "width": dock.width(),
            "height": dock.height(),
        }

    def _toolbar_info(self, mw: Any, bar: Any) -> dict[str, Any]:
        area = mw.toolBarArea(bar)
        area_name = next((k for k, v in _TOOLBAR_AREAS.items() if v == area), "none")
        return {
            "ref": self._registry.register(bar, prefix="w"),
            "kind": "toolbar",
            "title": bar.windowTitle(),
            "object_name": bar.objectName(),
            "floating": bar.isFloating(),
            "area": area_name,
            "visible": bar.isVisible(),
        }

    def _listing(self, mw: Any) -> dict[str, Any]:
        docks = [self._dock_info(mw, d) for d in mw.findChildren(QDockWidget)]
        bars = [self._toolbar_info(mw, b) for b in mw.findChildren(QToolBar)]
        return {"main_window": self._registry.register(mw, prefix="w"), "items": docks + bars}

    def dock(
        self,
        action: str,
        ref: str,
        area: str | None = None,
        other_ref: str | None = None,
        x: int | None = None,
        y: int | None = None,
        width: int | None = None,
        height: int | None = None,
        name: str = "default",
        state: str | None = None,
    ) -> dict[str, Any]:
        if action not in DOCK_ACTIONS:
            raise ValueError(f"Unknown action {action!r}; use one of {', '.join(DOCK_ACTIONS)}")
        obj = self._registry.resolve_or_raise(ref)
        _quick.reject_quick(
            obj,
            ref,
            "a dock or toolbar",
            "Quick has no QMainWindow docks; use qt_window or qt_qml.",
        )
        mw = self._main_window(obj)
        app = QApplication.instance()

        if action == "list":
            return self._listing(mw)
        if action == "save_state":
            data = bytes(mw.saveState())
            encoded = base64.b64encode(data).decode("ascii")
            self._saved_states[name] = encoded
            return {"name": name, "state": encoded, "bytes": len(data)}
        if action == "restore_state":
            saved = state or self._saved_states.get(name)
            if not saved:
                raise ValueError(f"No saved state named {name!r}; pass state or save first")
            ok = bool(mw.restoreState(QtCore.QByteArray(base64.b64decode(saved))))
            _pump(app)
            if not ok:
                raise ValueError("restoreState failed (object names must match the saved ones)")
            return self._listing(mw)

        if isinstance(obj, QDockWidget):
            self._dock_action(mw, obj, action, area, other_ref, x, y, width, height)
            _pump(app)
            return self._dock_info(mw, obj)
        if isinstance(obj, QToolBar):
            self._toolbar_action(mw, obj, action, area, x, y)
            _pump(app)
            return self._toolbar_info(mw, obj)
        raise ValueError(f"Ref {ref} is not a QDockWidget or QToolBar")

    def _dock_action(
        self,
        mw: Any,
        dock: Any,
        action: str,
        area: str | None,
        other_ref: str | None,
        x: int | None,
        y: int | None,
        width: int | None,
        height: int | None,
    ) -> None:
        if action == "float":
            dock.setFloating(True)
        elif action == "dock":
            if area not in _AREAS:
                raise ValueError("dock needs area: left, right, top or bottom")
            if dock.isFloating():
                dock.setFloating(False)
            mw.addDockWidget(_AREAS[area], dock)
            dock.show()
        elif action == "tab":
            if not other_ref:
                raise ValueError("tab needs other_ref (the dock to tab with)")
            other = self._registry.resolve_or_raise(other_ref)
            if not isinstance(other, QDockWidget):
                raise ValueError(f"Ref {other_ref} is not a QDockWidget")
            if dock.isFloating():
                dock.setFloating(False)
            mw.tabifyDockWidget(other, dock)
            dock.show()
            dock.raise_()
        elif action == "move":
            if x is None or y is None:
                raise ValueError("move needs x and y (the dock must be floating)")
            if not dock.isFloating():
                raise ValueError("Only floating docks can be moved; use action float first")
            dock.move(x, y)
        elif action == "resize":
            if width is None and height is None:
                raise ValueError("resize needs width and/or height")
            if dock.isFloating():
                dock.resize(width or dock.width(), height or dock.height())
            else:
                if width is not None:
                    mw.resizeDocks([dock], [width], Qt.Orientation.Horizontal)
                if height is not None:
                    mw.resizeDocks([dock], [height], Qt.Orientation.Vertical)
        else:
            raise ValueError(f"Action {action!r} does not apply to a dock widget")

    def _toolbar_action(
        self, mw: Any, bar: Any, action: str, area: str | None, x: int | None, y: int | None
    ) -> None:
        if action in ("dock", "move") and area is not None:
            if area not in _TOOLBAR_AREAS:
                raise ValueError("area must be left, right, top or bottom")
            mw.addToolBar(_TOOLBAR_AREAS[area], bar)
            bar.show()
        elif action == "move" and x is not None and y is not None and bar.isFloating():
            bar.move(x, y)
        else:
            raise ValueError(
                f"Action {action!r} does not apply to a toolbar here; "
                "use dock or move with area (Qt cannot float a toolbar programmatically)"
            )
