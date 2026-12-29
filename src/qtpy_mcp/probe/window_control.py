"""Window control, resize sweeps, minimum-size search and dock/toolbar control."""

from __future__ import annotations

import base64
import logging
from typing import Protocol

from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._qt import QtCore, QtGui, QtWidgets, active_window, scoped, top_level_widgets
from qtpy_mcp.probe.layout_inspector import CLIPPING_TYPES, LayoutInspector
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.screenshotter import Screenshotter
from qtpy_mcp.reply_types import (
    DockInfo,
    DockListing,
    DockStateReply,
    Issue,
    MinSizeReply,
    ResizeSweepReply,
    SweepPoint,
    ToolbarInfo,
    WindowClosedReply,
    WindowInfo,
)

logger = logging.getLogger(__name__)

_QApplication = QtWidgets.QApplication
_QWidget = QtWidgets.QWidget
_QMainWindow = QtWidgets.QMainWindow
_QDockWidget = QtWidgets.QDockWidget
_QToolBar = QtWidgets.QToolBar
_Qt = scoped(QtCore.Qt)

_WINDOW_ACTIONS = (
    "get",
    "resize",
    "move",
    "maximize",
    "minimize",
    "restore",
    "fullscreen",
    "close",
)
_DOCK_ACTIONS = (
    "list",
    "float",
    "dock",
    "tab",
    "move",
    "resize",
    "save_state",
    "restore_state",
)
_MAX_SWEEP_SIZES = 20
# Beyond the largest GPU texture a window cannot be rendered: resizing to 10**9 made the
# GUI thread spin for over a minute allocating the surface (Qt's own limit is 16777215).
_MAX_WINDOW_DIMENSION = 16384
_AREAS = {
    "left": _Qt.DockWidgetArea.LeftDockWidgetArea,
    "right": _Qt.DockWidgetArea.RightDockWidgetArea,
    "top": _Qt.DockWidgetArea.TopDockWidgetArea,
    "bottom": _Qt.DockWidgetArea.BottomDockWidgetArea,
}
_TOOLBAR_AREAS = {
    "left": _Qt.ToolBarArea.LeftToolBarArea,
    "right": _Qt.ToolBarArea.RightToolBarArea,
    "top": _Qt.ToolBarArea.TopToolBarArea,
    "bottom": _Qt.ToolBarArea.BottomToolBarArea,
}


class _TopLevel(Protocol):
    """The window calls this module makes; a ``QWidget`` window or :class:`_QuickWindow`."""

    def geometry(self) -> QtCore.QRect: ...
    def minimumSizeHint(self) -> QtCore.QSize: ...
    def windowTitle(self) -> str: ...
    def isMinimized(self) -> bool: ...
    def isMaximized(self) -> bool: ...
    def isFullScreen(self) -> bool: ...
    def isVisible(self) -> bool: ...
    def showNormal(self) -> None: ...
    def showMaximized(self) -> None: ...
    def showMinimized(self) -> None: ...
    def showFullScreen(self) -> None: ...
    def resize(self, width: int, height: int, /) -> None: ...
    def move(self, x: int, y: int, /) -> None: ...
    def width(self) -> int: ...
    def height(self) -> int: ...
    def close(self) -> bool: ...
    def layout(self) -> QtWidgets.QLayout | None: ...


class _QuickWindow:
    """A ``QWindow`` that answers the few ``QWidget`` window calls this module makes."""

    def __init__(self, window: QtGui.QWindow) -> None:
        self.raw = window

    def geometry(self) -> QtCore.QRect:
        return self.raw.geometry()

    def width(self) -> int:
        return self.raw.width()

    def height(self) -> int:
        return self.raw.height()

    def isVisible(self) -> bool:
        return self.raw.isVisible()

    def close(self) -> bool:
        return bool(self.raw.close())

    def resize(self, width: int, height: int, /) -> None:
        self.raw.resize(width, height)

    def showNormal(self) -> None:
        self.raw.showNormal()

    def showMaximized(self) -> None:
        self.raw.showMaximized()

    def showMinimized(self) -> None:
        self.raw.showMinimized()

    def showFullScreen(self) -> None:
        self.raw.showFullScreen()

    def windowTitle(self) -> str:
        return str(self.raw.title())

    def move(self, x: int, y: int) -> None:
        self.raw.setPosition(x, y)

    def layout(self) -> QtWidgets.QLayout | None:
        return None

    def minimumSizeHint(self) -> QtCore.QSize:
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
        """Manage windows of refs in the given registry."""
        self._registry = registry
        self._layout = layout_inspector
        self._screenshotter = screenshotter
        self._saved_states: dict[str, str] = {}

    # --- helpers -----------------------------------------------------------------

    def _window_of_ref(self, ref: str) -> _TopLevel:
        """Return the top-level window that owns the ref."""
        obj = self._registry.resolve_or_raise(ref)

        if isinstance(obj, _QWidget):
            return obj.window()

        if _quick.is_quick(obj):
            window = _quick.owning_window(obj)

            if window is None:
                raise ValueError(f"Ref {ref} is not shown in a window")

            return _QuickWindow(_quick.as_qwindow(window))

        raise ValueError(f"Ref {ref} ({type(obj).__name__}) is not a QWidget or Quick item")

    def _window(self, ref: str | None) -> _TopLevel:
        if ref:
            return self._window_of_ref(ref)

        app = _QApplication.instance()

        if app is None:
            raise ValueError("No QApplication running")

        active = active_window(app)

        if active is not None:
            return active

        for w in top_level_widgets(app):
            if w.isVisible():
                return w

        for quick_window in _quick.quick_windows():
            if quick_window.isVisible():
                return _QuickWindow(_quick.as_qwindow(quick_window))

        raise ValueError("No visible top-level window")

    def _issues(self, window: _TopLevel) -> list[Issue]:
        if isinstance(window, _QuickWindow):
            issues: list[Issue] = []
            self._layout.check_quick_window(window.raw, issues)

            return issues

        if not isinstance(window, _QWidget):
            raise TypeError(f"{type(window).__name__} is not a widget window")

        return self._layout.check_window(window)

    def _describe(self, window: _TopLevel) -> WindowInfo:
        g = window.geometry()
        hint = window.minimumSizeHint()

        return {
            "ref": self._registry.register(_raw(window), prefix="w"),
            "title": window.windowTitle(),
            "x": g.x(),
            "y": g.y(),
            "width": g.width(),
            "height": g.height(),
            "state": _states(window),
            "visible": window.isVisible(),
            "min_size_hint": [hint.width(), hint.height()],
        }

    def _set_size(self, window: _TopLevel, width: int, height: int) -> tuple[int, int]:
        app = _QApplication.instance()

        # A minimized window keeps its place on the taskbar: resizing it only changes the size
        # it will have when the person restores it. Maximized and fullscreen windows must leave
        # that state to take a size.
        if (window.isMaximized() or window.isFullScreen()) and not window.isMinimized():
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
    ) -> WindowInfo | WindowClosedReply:
        """Run one action on a window."""
        if action not in _WINDOW_ACTIONS:
            raise ValueError(f"Unknown action {action!r}; use one of {', '.join(_WINDOW_ACTIONS)}")

        window = self._window(ref)
        app = _QApplication.instance()

        if action == "resize":
            # Zero is a valid value here, not the same as None.
            if width is None or height is None:  # colint: ignore[API-006]
                raise ValueError("resize needs width and height")

            _check_dimensions(width, height)
            self._set_size(window, width, height)
        elif action == "move":
            # Zero is a valid value here, not the same as None.
            if x is None or y is None:  # colint: ignore[API-006]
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
            return _close_window(app, window)

        _pump(app)

        return self._describe(window)

    # --- responsive layout -------------------------------------------------------

    def _sweep_point(self, window: _TopLevel, w: int, h: int, screenshot: bool) -> SweepPoint:
        actual_w, actual_h = self._set_size(window, w, h)
        issues = self._issues(window)
        point: SweepPoint = {
            "requested": [w, h],
            "actual": [actual_w, actual_h],
            "constrained": (actual_w, actual_h) != (w, h),
            "issues": issues,
            "clipping": sum(1 for i in issues if i["type"] in CLIPPING_TYPES),
        }

        if screenshot:
            ref = self._registry.register(_raw(window), prefix="w")
            point["screenshot"] = self._screenshotter.screenshot(ref=ref)

        return point

    def resize_sweep(
        self,
        sizes: list[list[int]],
        ref: str | None = None,
        screenshot: bool = True,
    ) -> ResizeSweepReply:
        """Check the layout at each requested window size."""
        _check_sizes(sizes)

        window = self._window(ref)
        original = window.geometry()
        was_normal = _states(window) == ["normal"]
        points: list[SweepPoint] = []

        try:
            for size in sizes:
                points.append(self._sweep_point(window, int(size[0]), int(size[1]), screenshot))
        finally:
            if was_normal:
                self._set_size(window, original.width(), original.height())

        return {"window": self._describe(window), "points": points}

    def _clipping_keys(self, window: _TopLevel) -> set[tuple[str, str]]:
        return {(i["type"], i["ref"]) for i in self._issues(window) if i["type"] in CLIPPING_TYPES}

    def _clean(self, window: _TopLevel, w: int, h: int, baseline: set[tuple[str, str]]) -> bool:
        actual_w, actual_h = self._set_size(window, w, h)

        if (actual_w, actual_h) != (w, h):
            return False  # a minimum size constraint stopped the shrink

        return not (self._clipping_keys(window) - baseline)

    def find_min_size(
        self,
        ref: str | None = None,
        start_width: int | None = None,
        start_height: int | None = None,
    ) -> MinSizeReply:
        """Smallest window size that adds no clipping issues compared with the start size."""
        window = self._window(ref)
        original = window.geometry()
        was_normal = _states(window) == ["normal"]
        start_w = start_width or max(original.width(), 800)
        start_h = start_height or max(original.height(), 600)
        _check_dimensions(start_w, start_h)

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
            result: MinSizeReply = {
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

    def _main_window(self, obj: object) -> _QMainWindow:
        if isinstance(obj, _QMainWindow):
            return obj

        node = obj.parentWidget() if isinstance(obj, _QWidget) else None

        while node is not None:
            if isinstance(node, _QMainWindow):
                return node

            if node.inherits("QMainWindow"):
                raise _unwrapped_main_window(node)

            node = node.parentWidget()

        if isinstance(obj, _QWidget) and obj.inherits("QMainWindow"):
            raise _unwrapped_main_window(obj)

        raise ValueError("Widget is not inside a QMainWindow")

    def _dock_info(self, mw: _QMainWindow, dock: _QDockWidget) -> DockInfo:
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

    def _toolbar_info(self, mw: _QMainWindow, bar: _QToolBar) -> ToolbarInfo:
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

    def _listing(self, mw: _QMainWindow) -> DockListing:
        items: list[DockInfo | ToolbarInfo] = [
            self._dock_info(mw, d) for d in mw.findChildren(_QDockWidget)
        ]
        items.extend(self._toolbar_info(mw, b) for b in mw.findChildren(_QToolBar))

        return {"main_window": self._registry.register(mw, prefix="w"), "items": items}

    def _require_state(self, name: str, state: str | None) -> str:
        """Return the given or saved dock state."""
        saved = state or self._saved_states.get(name)

        if not saved:
            raise ValueError(f"No saved state named {name!r}; pass state or save first")

        return saved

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
    ) -> DockListing | DockStateReply | DockInfo | ToolbarInfo:
        """Run one action on dock widgets and toolbars."""
        if action not in _DOCK_ACTIONS:
            raise ValueError(f"Unknown action {action!r}; use one of {', '.join(_DOCK_ACTIONS)}")

        obj = self._registry.resolve_or_raise(ref)
        _quick.reject_quick(
            obj,
            ref,
            "a dock or toolbar",
            "Quick has no QMainWindow docks; use qt_window or qt_qml.",
        )
        mw = self._main_window(obj)
        app = _QApplication.instance()

        if action == "list":
            return self._listing(mw)

        if action == "save_state":
            data = bytes(mw.saveState())
            encoded = base64.b64encode(data).decode("ascii")
            self._saved_states[name] = encoded

            return {"name": name, "state": encoded, "bytes": len(data)}

        if action == "restore_state":
            saved = self._require_state(name, state)

            ok = bool(mw.restoreState(QtCore.QByteArray(base64.b64decode(saved))))
            _pump(app)

            if not ok:
                raise ValueError("restoreState failed (object names must match the saved ones)")

            return self._listing(mw)

        if isinstance(obj, _QDockWidget):
            self._dock_action(mw, obj, action, area, other_ref, x, y, width, height)
            _pump(app)

            return self._dock_info(mw, obj)

        if isinstance(obj, _QToolBar):
            self._toolbar_action(mw, obj, action, area, x, y)
            _pump(app)

            return self._toolbar_info(mw, obj)

        raise ValueError(f"Ref {ref} is not a QDockWidget or QToolBar")

    def _require_dock(self, other_ref: str) -> QtWidgets.QDockWidget:
        """Resolve a ref that must name a dock widget."""
        other = self._registry.resolve_or_raise(other_ref)

        if not isinstance(other, _QDockWidget):
            raise ValueError(f"Ref {other_ref} is not a QDockWidget")

        return other

    def _dock_action(
        self,
        mw: _QMainWindow,
        dock: _QDockWidget,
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

            other = self._require_dock(other_ref)

            if dock.isFloating():
                dock.setFloating(False)

            mw.tabifyDockWidget(other, dock)
            dock.show()
            dock.raise_()
        elif action == "move":
            # Zero is a valid value here, not the same as None.
            if x is None or y is None:  # colint: ignore[API-006]
                raise ValueError("move needs x and y (the dock must be floating)")

            if not dock.isFloating():
                raise ValueError("Only floating docks can be moved; use action float first")

            dock.move(x, y)
        elif action == "resize":
            # Zero is a valid value here, not the same as None.
            if width is None and height is None:  # colint: ignore[API-006]
                raise ValueError("resize needs width and/or height")

            if dock.isFloating():
                dock.resize(width or dock.width(), height or dock.height())
            else:
                # Zero is a valid value here, not the same as None.
                if width is not None:  # colint: ignore[API-006]
                    mw.resizeDocks([dock], [width], _Qt.Orientation.Horizontal)

                # Zero is a valid value here, not the same as None.
                if height is not None:  # colint: ignore[API-006]
                    mw.resizeDocks([dock], [height], _Qt.Orientation.Vertical)
        else:
            raise ValueError(f"Action {action!r} does not apply to a dock widget")

    def _toolbar_action(
        self,
        mw: _QMainWindow,
        bar: _QToolBar,
        action: str,
        area: str | None,
        x: int | None,
        y: int | None,
    ) -> None:
        # An empty string is a value of its own here, not the same as None.
        if action in ("dock", "move") and area is not None:  # colint: ignore[API-006]
            if area not in _TOOLBAR_AREAS:
                raise ValueError("area must be left, right, top or bottom")

            mw.addToolBar(_TOOLBAR_AREAS[area], bar)
            bar.show()
        elif (
            action == "move"
            and x is not None  # colint: ignore[API-006]
            and y is not None  # colint: ignore[API-006]
            and bar.isFloating()  # colint: ignore[API-006]
        ):
            bar.move(x, y)
        else:
            raise ValueError(
                f"Action {action!r} does not apply to a toolbar here; "
                "use dock or move with area (Qt cannot float a toolbar programmatically)"
            )


def _is_visible(window: _TopLevel) -> bool:
    """Whether ``window`` is still shown; a window deleted by its own close is not."""
    try:
        return bool(window.isVisible())
    except RuntimeError:
        logger.debug("window %r was deleted by its own close", window)

        return False


def _pump(app: QtWidgets.QApplication | None, rounds: int = 3) -> None:
    if not app:
        return

    for _ in range(rounds):
        app.processEvents()


def _check_dimensions(width: int, height: int) -> None:
    if width < 1 or height < 1:
        raise ValueError("width and height must be positive")

    if width > _MAX_WINDOW_DIMENSION or height > _MAX_WINDOW_DIMENSION:
        raise ValueError(
            f"width and height must be at most {_MAX_WINDOW_DIMENSION} pixels, got {width}x{height}"
        )


def _states(window: _TopLevel) -> list[str]:
    out: list[str] = []

    if window.isMinimized():
        out.append("minimized")

    if window.isMaximized():
        out.append("maximized")

    if window.isFullScreen():
        out.append("fullscreen")

    return out or ["normal"]


def _visibility(name: str) -> QtGui.QWindow.Visibility:
    if not hasattr(QtGui.QWindow.Visibility, name):
        raise ValueError(f"QWindow.Visibility has no {name!r}")

    visibility: QtGui.QWindow.Visibility = getattr(QtGui.QWindow.Visibility, name)

    return visibility


def _unwrapped_main_window(widget: _QWidget) -> ValueError:
    return ValueError(
        f"{widget.metaObject().className()} is a QMainWindow whose Python wrapper is a plain "
        "QWidget (the host's own C++ subclass has no PySide type), so its dock and toolbar API "
        "is not reachable from Python; its menu bar still works with qt_menu."
    )


def _raw(window: _TopLevel) -> object:
    """The object behind ``window`` (the wrapped ``QWindow`` for a Quick window)."""
    return window.raw if isinstance(window, _QuickWindow) else window


def _close_window(app: QtWidgets.QApplication, window: _TopLevel) -> WindowInfo | WindowClosedReply:
    """Close a window and report whether it went away."""
    title = window.windowTitle()
    closed = window.close()
    _pump(app)

    return {"closed": bool(closed) and not _is_visible(window), "title": title}


def _check_sizes(sizes: list[list[int]]) -> None:
    """Reject an empty, oversized or non-positive list of sizes."""
    if not sizes:
        raise ValueError("sizes must not be empty")

    if len(sizes) > _MAX_SWEEP_SIZES:
        raise ValueError(f"At most {_MAX_SWEEP_SIZES} sizes per sweep")

    for size in sizes:
        if len(size) != 2 or size[0] < 1 or size[1] < 1:
            raise ValueError(f"Bad size {size!r}; expected [width, height]")

        _check_dimensions(size[0], size[1])
