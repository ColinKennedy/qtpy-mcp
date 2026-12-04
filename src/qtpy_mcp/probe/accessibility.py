"""Accessibility audit: missing accessible names, bad tab order, low contrast.

Report shape matches :mod:`~qtpy_mcp.probe.layout_inspector`: ``{"issues": [...],
"scanned": N}``, each issue a ``{type, ref, widget_class, object_name, severity,
detail}`` dict.
"""

from __future__ import annotations

import itertools
import logging
from typing import Any

from qtpy_mcp.probe._qt import QtCore, QtGui, QtWidgets, running_app, scoped
from qtpy_mcp.probe.ref_registry import RefRegistry

logger = logging.getLogger(__name__)

Qt = scoped(QtCore.Qt)
QPalette = scoped(QtGui.QPalette)
QApplication = QtWidgets.QApplication
QWidget = QtWidgets.QWidget
QLabel = QtWidgets.QLabel
# Not individually stubbed (see stubs/Qt/QtWidgets.pyi) — resolved at runtime via Qt.py's
# own module __getattr__, typed Any, which isinstance() accepts just fine.
QAbstractButton = QtWidgets.QAbstractButton
QLineEdit = QtWidgets.QLineEdit
QComboBox = QtWidgets.QComboBox
QAbstractSpinBox = QtWidgets.QAbstractSpinBox
QSlider = QtWidgets.QSlider

_INTERACTIVE_TYPES = (QAbstractButton, QLineEdit, QComboBox, QAbstractSpinBox, QSlider)

WCAG_AA_RATIO = 4.5
"""WCAG 2.x "AA" minimum contrast ratio for normal-size text."""
WCAG_FAIL_RATIO = 3.0
"""Below this, contrast fails even the more lenient "AA Large Text" threshold — an error."""

MAX_TAB_CHAIN_STEPS = 500
"""Hard cap on focus-chain traversal so a broken chain can't loop forever."""


def _safe_text(widget: Any) -> str:
    for attr in ("text", "toPlainText", "title"):
        fn = getattr(widget, attr, None)
        if fn is not None and callable(fn):
            try:
                val = fn()
                if isinstance(val, str) and val:
                    return val
            except (RuntimeError, TypeError):
                continue
    return ""


def _relative_luminance(color: Any) -> float:
    def channel(value: int) -> float:
        c = value / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = channel(color.red()), channel(color.green()), channel(color.blue())
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(a: Any, b: Any) -> float:
    """WCAG 2.x contrast ratio between two ``QColor``s: 1.0 (none) to 21.0 (max)."""
    la, lb = _relative_luminance(a), _relative_luminance(b)
    lighter, darker = max(la, lb), min(la, lb)
    return (lighter + 0.05) / (darker + 0.05)


class AccessibilityAuditor:
    """Walks visible widgets and reports accessibility issues."""

    def __init__(self, registry: RefRegistry) -> None:
        self._registry = registry

    def audit(self) -> dict[str, Any]:
        app = running_app()
        if app is None:
            return {"issues": [], "scanned": 0}

        windows = [w for w in app.topLevelWidgets() if w.isVisible()]

        buddies: set[int] = set()
        for window in windows:
            self._collect_buddies(window, buddies)

        issues: list[dict[str, Any]] = []
        scanned = 0
        for window in windows:
            scanned += self._check_widget(window, issues, buddies)
        for window in windows:
            issues.extend(self._check_tab_order(window))

        return {"issues": issues, "scanned": scanned}

    def _collect_buddies(self, widget: Any, buddies: set[int]) -> None:
        if isinstance(widget, QLabel):
            try:
                buddy = widget.buddy()
            except RuntimeError:
                buddy = None
            if buddy is not None:
                buddies.add(id(buddy))
        for child in widget.children():
            if isinstance(child, QWidget):
                self._collect_buddies(child, buddies)

    def _check_widget(self, widget: Any, issues: list[dict[str, Any]], buddies: set[int]) -> int:
        try:
            if not widget.isVisible():
                return 0
        except RuntimeError:
            return 0

        scanned = 1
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
            if ratio is not None and ratio < WCAG_AA_RATIO:
                issues.append(
                    {
                        "type": "low_contrast",
                        "ref": ref,
                        "widget_class": cls,
                        "object_name": name,
                        "severity": "error" if ratio < WCAG_FAIL_RATIO else "warning",
                        "detail": (
                            f"Contrast ratio {ratio:.2f}:1 between text and "
                            f"background (WCAG AA needs {WCAG_AA_RATIO}:1)"
                        ),
                    }
                )

        for child in widget.children():
            if isinstance(child, QWidget):
                scanned += self._check_widget(child, issues, buddies)

        return scanned

    @staticmethod
    def _has_low_contrast(widget: Any, ref: str) -> bool:
        """Check enabled state separately so a deleted Qt object is observable."""
        try:
            return bool(widget.isEnabled())
        except RuntimeError:
            logger.debug("Skipping contrast check for deleted widget %s", ref, exc_info=True)
            return False

    @staticmethod
    def _contrast_ratio(widget: Any, ref: str) -> float | None:
        """Read each palette value in a narrowly-scoped, logged failure path."""
        try:
            palette = widget.palette()
        except RuntimeError:
            logger.debug("Could not read palette for widget %s", ref, exc_info=True)
            return None
        try:
            foreground = palette.color(QPalette.ColorRole.WindowText)
            background = palette.color(QPalette.ColorRole.Window)
        except (RuntimeError, AttributeError):
            logger.debug("Could not read palette colors for widget %s", ref, exc_info=True)
            return None
        return contrast_ratio(foreground, background)

    def _check_tab_order(self, window: Any) -> list[dict[str, Any]]:
        focusable = self._focusable_descendants(window)
        if len(focusable) < 2:
            return []
        focusable_ids = {id(w) for w in focusable}

        chain: list[Any] = [focusable[0]]
        seen = {id(focusable[0])}
        current = focusable[0]
        for _ in range(min(MAX_TAB_CHAIN_STEPS, len(focusable) * 2)):
            try:
                nxt = current.nextInFocusChain()
            except RuntimeError:
                break
            if nxt is None or id(nxt) in seen or id(nxt) not in focusable_ids:
                break
            chain.append(nxt)
            seen.add(id(nxt))
            current = nxt

        issues: list[dict[str, Any]] = []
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

    def _focusable_descendants(self, widget: Any) -> list[Any]:
        result: list[Any] = []

        def _walk(w: Any) -> None:
            try:
                if not w.isVisible():
                    return
                if w.isEnabled() and w.focusPolicy() != Qt.FocusPolicy.NoFocus:
                    result.append(w)
            except RuntimeError:
                return
            for child in w.children():
                if isinstance(child, QWidget):
                    _walk(child)

        _walk(widget)
        return result
