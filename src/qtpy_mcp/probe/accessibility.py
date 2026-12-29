"""Accessibility audit: missing accessible names, bad tab order, low contrast.

Report shape matches :mod:`~qtpy_mcp.probe.layout_inspector`: ``{"issues": [...],
"scanned": N}``, each issue a ``{type, ref, widget_class, object_name, severity,
detail}`` dict.
"""

from __future__ import annotations

import itertools
import logging

from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._qt import (
    QtCore,
    QtGui,
    QtWidgets,
    focus_chain,
    native,
    running_app,
    scoped,
    top_level_widgets,
)
from qtpy_mcp.probe._quick_protocols import QuickItemLike
from qtpy_mcp.probe.redaction import redact_text
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.spatial import SpatialInspector, item_is_internal, window_rect
from qtpy_mcp.reply_types import Issue, IssuesReply

logger = logging.getLogger(__name__)

_Qt = scoped(QtCore.Qt)
_QPalette = scoped(QtGui.QPalette)
_QApplication = QtWidgets.QApplication
_QWidget = QtWidgets.QWidget
_QLabel = QtWidgets.QLabel
# Not individually stubbed (see stubs/Qt/QtWidgets.pyi) — resolved at runtime via Qt.py's
# own module __getattr__, which isinstance() accepts just fine.
_QAbstractButton = QtWidgets.QAbstractButton
_QLineEdit = QtWidgets.QLineEdit
_QComboBox = QtWidgets.QComboBox
_QAbstractSpinBox = QtWidgets.QAbstractSpinBox
_QSlider = QtWidgets.QSlider

_INTERACTIVE_TYPES = (_QAbstractButton, _QLineEdit, _QComboBox, _QAbstractSpinBox, _QSlider)

_WCAG_AA_RATIO = 4.5
"""WCAG 2.x "AA" minimum contrast ratio for normal-size text."""
_WCAG_FAIL_RATIO = 3.0
"""Below this, contrast fails even the more lenient "AA Large Text" threshold — an error."""

_MAX_TAB_CHAIN_STEPS = 500
"""Hard cap on focus-chain traversal so a broken chain can't loop forever."""


_ACCESSIBLE_ATTACHED = "QQuickAccessibleAttached"


class AccessibilityAuditor:
    """Walks visible widgets and reports accessibility issues."""

    def __init__(self, registry: RefRegistry) -> None:
        """Report refs through the given registry."""
        self._registry = registry

    def audit(self) -> IssuesReply:
        """Run the accessibility checks over every visible window."""
        app = running_app()

        if app is None:
            return {"issues": [], "scanned": 0}

        windows = [w for w in top_level_widgets(app) if w.isVisible()]
        quick_roots = [
            r for r in _quick.content_roots(visible_only=True) if _quick.quick_widget_for(r) is None
        ]

        buddies: set[int] = set()

        for window in windows:
            self._collect_buddies(window, buddies)

        issues: list[Issue] = []
        scanned = 0

        for window in windows:
            scanned += self._check_widget(window, issues, buddies)

        for window in windows:
            issues.extend(self._check_tab_order(window))

        # QML: Quick windows plus the scenes inside any QQuickWidget
        for root in [*quick_roots, *self._hosted_roots(windows)]:
            scanned += self._check_item(root, root, issues)
            issues.extend(self._check_item_tab_order(root))

        return {"issues": issues, "scanned": scanned}

    @staticmethod
    def _hosted_roots(windows: list[_QWidget]) -> list[QuickItemLike]:
        roots: list[QuickItemLike] = []

        for window in windows:
            for widget in [window, *window.findChildren(_QWidget)]:
                if _quick.is_quick_widget(widget) and widget.isVisible():
                    content = _quick.content_item(widget)

                    if content is not None:
                        roots.append(content)

        return roots

    # ------------------------------------------------------------------ QML
    @staticmethod
    def _item_accessible_name(item: QuickItemLike) -> str:
        """Accessible name from the platform interface; falls back to visible text."""
        gui = native("QtGui")
        accessible = gui.QAccessible if hasattr(gui, "QAccessible") else None

        if accessible is not None:
            iface = accessible.queryAccessibleInterface(item)

            if iface is not None:
                name = iface.text(scoped(accessible).Text.Name)

                if name:
                    return str(name)
        else:
            # PyQt6 does not wrap QAccessible: read the ``Accessible.name`` attached property.
            name = _attached_accessible_name(item)

            if name:
                return name

        return _quick.item_text(item) or str(
            item.property("placeholderText") if _quick.has_property(item, "placeholderText") else ""
        )

    def _check_item(self, root: QuickItemLike, top: QuickItemLike, issues: list[Issue]) -> int:
        scanned = 0

        for item in _quick.iter_items(root):
            if not item.isVisible() or item.width() <= 0 or item.height() <= 0:
                continue

            scanned += 1
            chain = _quick.class_chain(item)
            interactive = any(c in chain for c in ("QQuickControl", "QQuickTextInput"))

            if interactive and item_is_internal(item, top) and not item.objectName():
                continue

            ref = self._registry.register(item, prefix="q")
            cls = _quick.item_class_name(item)

            if interactive and not self._item_accessible_name(item):
                issues.append(
                    {
                        "type": "missing_accessible_name",
                        "ref": ref,
                        "widget_class": cls,
                        "object_name": item.objectName(),
                        "severity": "warning",
                        "detail": (
                            "Interactive QML item has no Accessible.name, text, or "
                            "placeholder — a screen reader will announce it as unlabeled"
                        ),
                    }
                )

            if "QQuickText" in chain and item.property("text"):
                ratio = self._item_contrast(item)

                if ratio is not None and ratio < _WCAG_AA_RATIO:
                    issues.append(
                        {
                            "type": "low_contrast",
                            "ref": ref,
                            "widget_class": cls,
                            "object_name": item.objectName(),
                            "severity": "error" if ratio < _WCAG_FAIL_RATIO else "warning",
                            "detail": (
                                f"Contrast ratio {ratio:.2f}:1 between text and "
                                f"background (WCAG AA needs {_WCAG_AA_RATIO}:1)"
                            ),
                        }
                    )

        return scanned

    @staticmethod
    def _item_contrast(item: QuickItemLike) -> float | None:
        """Text colour against the nearest opaque ``Rectangle`` ancestor, if there is one."""
        foreground = item.property("color")

        if not isinstance(foreground, QtGui.QColor):
            return None

        parent = item.parentItem()

        while parent is not None:
            if "QQuickRectangle" in _quick.class_chain(parent):
                color = parent.property("color")

                if isinstance(color, QtGui.QColor) and color.alpha() == 255:
                    return _wcag_contrast_ratio(foreground, color)

            parent = parent.parentItem()

        return None

    def _item_order_issues(self, chain: list[QuickItemLike]) -> list[Issue]:
        """Report places where the item focus chain jumps upward."""
        issues: list[Issue] = []

        for a, b in itertools.pairwise(chain):
            ay, by = window_rect(a)[1], window_rect(b)[1]

            if by < ay - max(a.height(), b.height()):
                issues.append(
                    {
                        "type": "tab_order",
                        "ref": self._registry.register(b, prefix="q"),
                        "widget_class": _quick.item_class_name(b),
                        "object_name": b.objectName(),
                        "severity": "warning",
                        "detail": (
                            f"Tab order moves from {_quick.item_class_name(a)} "
                            f'"{a.objectName()}" upward on screen — likely does not follow '
                            f"the visual top-to-bottom reading order"
                        ),
                    }
                )

        return issues

    def _check_item_tab_order(self, root: QuickItemLike) -> list[Issue]:
        chain = SpatialInspector._item_tab_order(root)

        return self._item_order_issues(chain)

    def _collect_buddies(self, widget: _QWidget, buddies: set[int]) -> None:
        """Add the id of every label buddy under ``widget`` (iterative: trees may be deep)."""
        pending = [widget]

        while pending:
            current = pending.pop()

            if isinstance(current, _QLabel):
                try:
                    buddy = current.buddy()
                except RuntimeError:
                    buddy = None

                if buddy is not None:
                    buddies.add(id(buddy))

            pending.extend(c for c in current.children() if isinstance(c, _QWidget))

    def _check_widget(self, widget: _QWidget, issues: list[Issue], buddies: set[int]) -> int:
        """Check ``widget`` and every descendant, depth first. Returns the scanned count."""
        scanned = 0
        pending = [widget]

        while pending:
            children = self._check_one(pending.pop(), issues, buddies)

            if children is None:
                continue

            scanned += 1
            pending.extend(reversed(children))

        return scanned

    def _check_one(
        self, widget: _QWidget, issues: list[Issue], buddies: set[int]
    ) -> list[_QWidget] | None:
        """Check one widget. Returns its child widgets, or None when it is not visible."""
        try:
            if not widget.isVisible():
                return None
        except RuntimeError:
            return None

        ref = self._registry.register(widget, prefix="w")
        cls = type(widget).__name__
        name = widget.objectName()
        text = _safe_text(widget)

        if isinstance(widget, _INTERACTIVE_TYPES):
            try:
                accessible_name = widget.accessibleName()
            except RuntimeError:
                accessible_name = ""

            has_buddy = id(widget) in buddies

            if not accessible_name and not text and not has_buddy:
                issues.append(
                    {
                        "type": "missing_accessible_name",
                        "ref": ref,
                        "widget_class": cls,
                        "object_name": name,
                        "severity": "warning",
                        "detail": (
                            "Interactive widget has no accessibleName, text, or buddy "
                            "label — a screen reader will announce it as unlabeled"
                        ),
                    }
                )

        if text and self._has_low_contrast(widget, ref):
            ratio = self._contrast_ratio(widget, ref)

            if ratio is not None and ratio < _WCAG_AA_RATIO:
                issues.append(
                    {
                        "type": "low_contrast",
                        "ref": ref,
                        "widget_class": cls,
                        "object_name": name,
                        "severity": "error" if ratio < _WCAG_FAIL_RATIO else "warning",
                        "detail": (
                            f"Contrast ratio {ratio:.2f}:1 between text and "
                            f"background (WCAG AA needs {_WCAG_AA_RATIO}:1)"
                        ),
                    }
                )

        return [child for child in widget.children() if isinstance(child, _QWidget)]

    @staticmethod
    def _has_low_contrast(widget: _QWidget, ref: str) -> bool:
        """Check enabled state separately so a deleted Qt object is observable."""
        try:
            return bool(widget.isEnabled())
        except RuntimeError:
            logger.debug("Skipping contrast check for deleted widget '%s'", ref, exc_info=True)

            return False

    @staticmethod
    def _contrast_ratio(widget: _QWidget, ref: str) -> float | None:
        """Read each palette value in a narrowly-scoped, logged failure path."""
        try:
            palette = widget.palette()
        except RuntimeError:
            logger.debug("Could not read palette for widget '%s'", ref, exc_info=True)

            return None

        try:
            foreground = palette.color(_QPalette.ColorRole.WindowText)
            background = palette.color(_QPalette.ColorRole.Window)
        except (RuntimeError, AttributeError):
            logger.debug("Could not read palette colors for widget '%s'", ref, exc_info=True)

            return None

        return _wcag_contrast_ratio(foreground, background)

    def _jump_issues(
        self, chain: list[QtWidgets.QWidget], window: QtWidgets.QWidget
    ) -> list[Issue]:
        """Report each pair in the chain where focus moves upward."""
        issues: list[Issue] = []

        for a, b in itertools.pairwise(chain):
            try:
                a_top = a.mapTo(window, a.rect().topLeft())
                b_top = b.mapTo(window, b.rect().topLeft())
            except RuntimeError:
                continue

            # Heuristic: reading order is top-to-bottom. A jump back up the window by more
            # than either widget's own height suggests the tab order ignores the layout.
            if b_top.y() < a_top.y() - max(a.height(), b.height()):
                ref_a = self._registry.register(a, prefix="w")
                ref_b = self._registry.register(b, prefix="w")
                issues.append(
                    {
                        "type": "tab_order",
                        "ref": ref_b,
                        "widget_class": type(b).__name__,
                        "object_name": b.objectName(),
                        "severity": "warning",
                        "detail": (
                            f'Tab order moves from {type(a).__name__} "{a.objectName()}" '
                            f"[ref={ref_a}] upward on screen — likely does not follow the "
                            f"visual top-to-bottom reading order"
                        ),
                    }
                )

        return issues

    def _vertical_jumps(self, focusable_ids: set[int], window: QtWidgets.QWidget) -> list[Issue]:
        """Report places where the window's focus chain jumps upward."""
        chain = [w for w in focus_chain(window, _MAX_TAB_CHAIN_STEPS) if id(w) in focusable_ids]

        return self._jump_issues(chain, window)

    def _widget_order_issues(
        self, focusable: list[QtWidgets.QWidget], window: QtWidgets.QWidget
    ) -> list[Issue]:
        """Report places where the widget focus chain jumps upward."""
        focusable_ids = {id(w) for w in focusable}

        # Walk the whole chain (not step by step from a focusable widget): PySide2 5.15 leaks
        # and crashes at exit when nextInFocusChain() returns a Python-owned window.
        return self._vertical_jumps(focusable_ids, window)

    def _check_tab_order(self, window: _QWidget) -> list[Issue]:
        focusable = self._focusable_descendants(window)

        if len(focusable) < 2:
            return []

        return self._widget_order_issues(focusable, window)

    def _focusable_descendants(self, widget: _QWidget) -> list[_QWidget]:
        """Visible, enabled, focusable widgets under ``widget``, parents before children."""
        result: list[_QWidget] = []
        pending = [widget]

        while pending:
            w = pending.pop()

            if not _is_visible_widget(w):
                continue

            if _is_focusable_widget(w):
                result.append(w)

            children = [c for c in w.children() if isinstance(c, _QWidget)]
            pending.extend(reversed(children))

        return result


def _is_visible_widget(widget: _QWidget) -> bool:
    try:
        return widget.isVisible()
    except RuntimeError:
        logger.debug("Widget was deleted while walking for focusable widgets", exc_info=True)

        return False


def _is_focusable_widget(widget: _QWidget) -> bool:
    try:
        return widget.isEnabled() and widget.focusPolicy() != _Qt.FocusPolicy.NoFocus
    except RuntimeError:
        logger.debug("Widget was deleted while checking its focus policy", exc_info=True)

        return False


def _safe_text(widget: QtCore.QObject) -> str:
    for attr in ("text", "toPlainText", "title"):
        fn = getattr(widget, attr) if hasattr(widget, attr) else None

        if fn is not None and callable(fn):
            try:
                val = fn()

                if isinstance(val, str) and val:
                    return redact_text(widget, val)
            except (RuntimeError, TypeError):
                continue

    return ""  # colint: ignore[API-004]


def _attached_accessible_name(item: QuickItemLike) -> str:
    """``Accessible.name`` of a QML item, read from its attached object (``""`` if none).

    Evaluating ``Accessible.name`` through a ``QQmlExpression`` leaks about 2 KB inside Qt per
    call, which adds up over an audit of a big scene. The attached object only exists when the
    QML declared an ``Accessible.*`` property, and it is a plain child of the item.
    """
    for child in item.children():
        if _quick.text_of(child.metaObject().className()) == _ACCESSIBLE_ATTACHED:
            return str(child.property("name") or "")

    return ""  # colint: ignore[API-004]


def _relative_luminance(color: QtGui.QColor) -> float:
    def channel(value: int) -> float:
        c = value / 255.0

        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = channel(color.red()), channel(color.green()), channel(color.blue())

    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _order_luminance(a: QtGui.QColor, b: QtGui.QColor) -> tuple[float, float]:
    """Return the two colors' luminances as darker then lighter."""
    la, lb = _relative_luminance(a), _relative_luminance(b)
    lighter, darker = max(la, lb), min(la, lb)

    return darker, lighter


def _wcag_contrast_ratio(a: QtGui.QColor, b: QtGui.QColor) -> float:
    """WCAG 2.x contrast ratio between two ``QColor``s: 1.0 (none) to 21.0 (max)."""
    darker, lighter = _order_luminance(a, b)

    return (lighter + 0.05) / (darker + 0.05)
