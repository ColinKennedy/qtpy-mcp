"""Layout health diagnostics — detects sizing and layout issues in the widget tree."""

from __future__ import annotations

from typing import TYPE_CHECKING

from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._limits import MAX_ISSUES, Budget
from qtpy_mcp.probe._qt import QtCore, QtWidgets, running_app, scoped, top_level_widgets
from qtpy_mcp.probe._quick_protocols import WindowLike
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.reply_types import Issue, IssuesReply

if TYPE_CHECKING:
    from collections.abc import Callable

    from qtpy_mcp.probe._qt import QtGui

_QApplication = QtWidgets.QApplication
QWidget = QtWidgets.QWidget
_QLabel = QtWidgets.QLabel
_QAbstractButton = QtWidgets.QAbstractButton
_QTabBar = QtWidgets.QTabBar

# Issue types that mean content is cut off (used by the minimum-size finder).
CLIPPING_TYPES = frozenset(
    {
        "zero_size",
        "smaller_than_hint",
        "text_truncated",
        "text_overflow",
        "text_elided",
        "clipped_by_window",
    }
)
_BUTTON_TEXT_PADDING = 8  # horizontal px a button needs around its text
_TAB_TEXT_PADDING = 12  # horizontal px a tab needs around its text


_TEXT_WRAP_FLAGS = scoped(QtCore.Qt).TextFlag.TextWordWrap
_ELIDE_NONE = scoped(QtCore.Qt).TextElideMode.ElideNone


class LayoutInspector:
    """Walks visible widgets and reports layout issues."""

    def __init__(self, registry: RefRegistry) -> None:
        """Report refs through the given registry."""
        self._registry = registry

    def _scan_windows(self, app: QtWidgets.QApplication, issues: list[Issue]) -> IssuesReply:
        """Check widget and Quick windows until the budget runs out."""
        scanned = 0
        # A scene with tens of thousands of clipped items made a 15 MB reply and a multi-second
        # stall: stop at an issue cap or a time budget and say so.
        budget = Budget()

        for window in top_level_widgets(app):
            if not window.isVisible():
                continue

            if _scan_cut(budget, issues):
                break

            scanned += self._check_widget(window, issues, budget)

        for quick_window in _quick.quick_windows():
            if _scan_cut(budget, issues):
                break

            if quick_window.isVisible() and _quick.quick_widget_for(quick_window) is None:
                scanned += self.check_quick_window(quick_window, issues, budget)

        reply: IssuesReply = {"issues": issues[:MAX_ISSUES], "scanned": scanned}

        if budget.truncated:
            reply["truncated"] = True

        return reply

    def _check_all_windows(self, app: QtWidgets.QApplication) -> IssuesReply:
        """Check every visible window within the scan budget."""
        issues: list[Issue] = []

        return self._scan_windows(app, issues)

    def layout_check(self) -> IssuesReply:
        """Report layout problems in every visible window."""
        app = running_app()

        if app is None:
            return {"issues": [], "scanned": 0}

        return self._check_all_windows(app)

    def check_quick_window(
        self, window: WindowLike, issues: list[Issue], budget: Budget | None = None
    ) -> int:
        """Append layout issues for a Qt Quick window; returns the number of items scanned.

        Quick has no layout-manager hints to compare against, so the checks are the ones that
        are observable: an item the window cuts off, and a ``Text`` that is elided. With a
        ``budget`` the scan stops at its time or issue cap (``budget.truncated`` is then set).
        """
        root = _quick.content_item(window)

        if root is None:
            return 0

        width, height = int(window.width()), int(window.height())
        scanned = 0

        for item in _quick.iter_items(root, include_root=False):
            if budget and _scan_cut(budget, issues):
                break

            if not _quick.effective_visible(item):
                continue

            scanned += 1
            x, y, w, h = _quick.item_window_rect(item)

            if w <= 0 or h <= 0:
                continue

            clipped = x < 0 or y < 0 or x + w > width or y + h > height
            elided = item.property("truncated") is True

            if not (clipped or elided):
                continue  # most items have no issue: do not register a ref for each of them

            ref = self._registry.register(item)
            cls = _quick.item_class_name(item)
            name = item.objectName()

            if clipped:
                issues.append(
                    {
                        "type": "clipped_by_window",
                        "ref": ref,
                        "widget_class": cls,
                        "object_name": name,
                        "qml": True,
                        "severity": "warning",
                        "detail": (
                            f"Item rect {[x, y, w, h]} extends past the {width}x{height} window"
                        ),
                    }
                )

            if elided:
                issues.append(
                    {
                        "type": "text_truncated",
                        "ref": ref,
                        "widget_class": cls,
                        "object_name": name,
                        "qml": True,
                        "severity": "warning",
                        "detail": "Text is elided: it does not fit its item",
                    }
                )

        return scanned

    def check_window(self, window: QWidget) -> list[Issue]:
        """Issues for one top-level window and its children."""
        issues: list[Issue] = []
        self._check_widget(window, issues)

        return issues

    def _check_widget(
        self, widget: QWidget, issues: list[Issue], budget: Budget | None = None
    ) -> int:
        """Check ``widget`` and every descendant, depth first. Returns the scanned count.

        Iterative: a window nested a thousand levels deep must not hit the recursion limit.
        With a ``budget`` the walk stops at its time or issue cap (``budget.truncated`` is set).
        """
        scanned = 0
        pending = [widget]

        while pending:
            if budget and _scan_cut(budget, issues):
                break

            children = self._check_one(pending.pop(), issues)

            if children is None:
                continue

            scanned += 1
            pending.extend(reversed(children))

        return scanned

    def _report_overlaps(
        self, issues: list[Issue], visible_children: list[QtWidgets.QWidget]
    ) -> None:
        """Add an issue for each pair of overlapping sibling widgets."""
        for i, a in enumerate(visible_children):
            for b in visible_children[i + 1 :]:
                try:
                    ga = a.geometry()
                    gb = b.geometry()

                    if ga.intersects(gb):
                        ref_a = self._registry.register(a, prefix="w")
                        ref_b = self._registry.register(b, prefix="w")
                        issues.append(
                            {
                                "type": "overlapping_siblings",
                                "ref": ref_a,
                                "widget_class": type(a).__name__,
                                "object_name": a.objectName(),
                                "severity": "info",
                                "detail": (
                                    f"Overlaps with {type(b).__name__} "
                                    f'"{b.objectName()}" [ref={ref_b}]'
                                ),
                            }
                        )
                except RuntimeError:
                    continue

    def _check_one(self, widget: QWidget, issues: list[Issue]) -> list[QWidget] | None:
        """Check a single widget. Returns its child widgets, or None when it is not visible."""
        try:
            if not widget.isVisible():
                return None
        except RuntimeError:
            return None

        ref = self._registry.register(widget, prefix="w")
        cls = type(widget).__name__
        name = widget.objectName()

        g = widget.geometry()
        w, h = g.width(), g.height()

        # Zero-size visible widget
        if w == 0 and h == 0:
            issues.append(
                {
                    "type": "zero_size",
                    "ref": ref,
                    "widget_class": cls,
                    "object_name": name,
                    "severity": "error",
                    "detail": "Visible widget has 0x0 geometry",
                }
            )

        # No layout manager but has visible widget children
        child_widgets = [c for c in widget.children() if isinstance(c, QWidget)]
        visible_children = []

        for c in child_widgets:
            try:
                if c.isVisible():
                    visible_children.append(c)
            except RuntimeError:
                continue

        if visible_children and widget.layout() is None:
            issues.append(
                {
                    "type": "no_layout",
                    "ref": ref,
                    "widget_class": cls,
                    "object_name": name,
                    "severity": "warning",
                    "detail": f"Has {len(visible_children)} visible children but no layout manager",
                }
            )

        # Smaller than size hint
        try:
            hint = widget.sizeHint()

            if hint.isValid() and (w < hint.width() or h < hint.height()):
                issues.append(
                    {
                        "type": "smaller_than_hint",
                        "ref": ref,
                        "widget_class": cls,
                        "object_name": name,
                        "severity": "warning",
                        "detail": (
                            f"Size {w}x{h} is smaller than sizeHint {hint.width()}x{hint.height()}"
                        ),
                    }
                )
        except RuntimeError:
            # NOTE: the widget was deleted mid-check; report what was found so far.
            pass

        # Text truncation
        text = _safe_text(widget)
        truncated = False

        if text and w > 0:
            try:
                fm = widget.fontMetrics()
                text_width = fm.horizontalAdvance(text)

                if text_width > w and not (isinstance(widget, _QLabel) and widget.wordWrap()):
                    truncated = True
                    issues.append(
                        {
                            "type": "text_truncated",
                            "ref": ref,
                            "widget_class": cls,
                            "object_name": name,
                            "severity": "warning",
                            "detail": (f"Text needs {text_width}px but widget is only {w}px wide"),
                        }
                    )
            except (RuntimeError, AttributeError):
                # NOTE: the widget was deleted mid-check; report what was found so far.
                pass

        if not truncated:
            self._check_text_fit(widget, ref, issues)

        # Overlapping siblings
        if len(visible_children) > 1:
            self._report_overlaps(issues, visible_children)

        return child_widgets

    def _check_text_fit(self, widget: QWidget, ref: str, issues: list[Issue]) -> None:
        """Text that is wider or taller than the room the widget leaves for it."""
        cls = type(widget).__name__
        name = widget.objectName()

        def report(kind: str, detail: str) -> None:
            issues.append(
                {
                    "type": kind,
                    "ref": ref,
                    "widget_class": cls,
                    "object_name": name,
                    "severity": "warning",
                    "detail": detail,
                }
            )

        if isinstance(widget, _QLabel):
            try:
                text = widget.text()
            except RuntimeError:
                return  # The underlying Qt object was deleted while walking the widget tree.

            if not text:
                return

            rect = widget.contentsRect()
            fm = widget.fontMetrics()

            if widget.wordWrap():
                needed = fm.boundingRect(
                    0, 0, rect.width(), 100000, int(_TEXT_WRAP_FLAGS), text
                ).height()

                if rect.width() > 0 and needed > rect.height():
                    report(
                        "text_overflow",
                        f"Wrapped text needs {needed}px height but only {rect.height()}px "
                        "is available",
                    )
            elif "\n" not in text and "<" not in text:
                needed = fm.horizontalAdvance(text)

                if needed > rect.width():
                    report(
                        "text_overflow",
                        f"Text needs {needed}px but only {rect.width()}px is available "
                        "inside the margins",
                    )
        elif isinstance(widget, _QAbstractButton):
            try:
                text = widget.text()
            except RuntimeError:
                return  # The underlying Qt object was deleted while walking the widget tree.

            text = text.replace("&", "")

            if text:
                needed = widget.fontMetrics().horizontalAdvance(text) + _BUTTON_TEXT_PADDING

                if needed > widget.width():
                    report(
                        "text_overflow",
                        f"Button text needs {needed}px (with padding) but widget is "
                        f"{widget.width()}px wide",
                    )
        elif isinstance(widget, _QTabBar):
            try:
                elide_mode = widget.elideMode()
            except RuntimeError:
                return  # The underlying Qt object was deleted while walking the widget tree.

            if elide_mode == _ELIDE_NONE:
                return

            _check_tab_text_fit(report, widget)


def _scan_cut(budget: Budget, issues: list[Issue]) -> bool:
    """Whether the scan must stop: the issue cap is reached or the time budget is spent."""
    if len(issues) >= MAX_ISSUES:
        budget.truncated = True

    return budget.spent()


def _safe_text(widget: QWidget) -> str | None:
    """Try to read displayable text from a widget."""
    for attr in ("text", "toPlainText", "title"):
        fn = getattr(widget, attr) if hasattr(widget, attr) else None

        if fn is not None and callable(fn):
            try:
                val = fn()

                if isinstance(val, str) and val:
                    return val
            except (RuntimeError, TypeError):
                continue

    return None


def _report_elided_tabs(
    fm: QtGui.QFontMetrics, report: Callable[[str, str], None], widget: QtWidgets.QTabBar
) -> None:
    """Report each tab label wider than its tab."""
    for i in range(widget.count()):
        label = widget.tabText(i)
        avail = widget.tabRect(i).width() - _TAB_TEXT_PADDING

        if label and fm.horizontalAdvance(label) > avail:
            report(
                "text_elided",
                f'Tab {i} "{label}" is elided: needs '
                f"{fm.horizontalAdvance(label)}px, has {max(avail, 0)}px",
            )


def _check_tab_text_fit(report: Callable[[str, str], None], widget: QtWidgets.QTabBar) -> None:
    """Report tab labels that do not fit their tab."""
    fm = widget.fontMetrics()

    _report_elided_tabs(fm, report, widget)
