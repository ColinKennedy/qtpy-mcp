"""Tests for the accessibility module: missing names, bad tab order, low contrast."""

from __future__ import annotations

from qtpy_mcp.probe._qt import QtGui, QtWidgets, scoped
from qtpy_mcp.probe.accessibility import AccessibilityAuditor, _wcag_contrast_ratio
from qtpy_mcp.probe.ref_registry import RefRegistry

QColor = QtGui.QColor
QPalette = scoped(QtGui.QPalette)
QHBoxLayout = QtWidgets.QHBoxLayout
QLabel = QtWidgets.QLabel
QLineEdit = QtWidgets.QLineEdit
QPushButton = QtWidgets.QPushButton
QVBoxLayout = QtWidgets.QVBoxLayout
QWidget = QtWidgets.QWidget


def _auditor(registry: RefRegistry) -> AccessibilityAuditor:
    return AccessibilityAuditor(registry)


# --- contrast_ratio: pure, numeric ---


def test_contrast_ratio_black_on_white_is_max() -> None:
    """Contrast ratio black on white is max."""
    ratio = _wcag_contrast_ratio(QColor(0, 0, 0), QColor(255, 255, 255))
    assert 21.0 == round(ratio, 1)


def test_contrast_ratio_identical_colors_is_one() -> None:
    """Contrast ratio identical colors is one."""
    ratio = _wcag_contrast_ratio(QColor(128, 128, 128), QColor(128, 128, 128))
    assert 1.0 == round(ratio, 2)


def test_contrast_ratio_is_symmetric() -> None:
    """Contrast ratio is symmetric."""
    a, b = QColor(10, 20, 30), QColor(200, 210, 220)
    assert _wcag_contrast_ratio(a, b) == _wcag_contrast_ratio(b, a)


# --- missing accessible name ---


def test_audit_flags_unlabeled_button(qapp: QtWidgets.QApplication, registry: RefRegistry) -> None:
    """Audit flags unlabeled button."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    win = QWidget()
    win.setObjectName("UnlabeledWindow")
    layout = QVBoxLayout()
    win.setLayout(layout)
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    button = QPushButton("")  # no text, no accessibleName
    button.setObjectName("IconOnlyButton")
    layout.addWidget(button)
    win.show()
    qapp.processEvents()

    try:
        result = _auditor(registry).audit()
        missing = [
            i
            for i in result["issues"]
            if i["type"] == "missing_accessible_name" and i["object_name"] == "IconOnlyButton"
        ]
        assert 1 == len(missing)
        assert "warning" == missing[0]["severity"]
    finally:
        win.close()
        qapp.processEvents()


def test_audit_does_not_flag_button_with_text(
    qapp: QtWidgets.QApplication, registry: RefRegistry
) -> None:
    """Audit does not flag button with text."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    win = QWidget()
    win.setObjectName("LabeledWindow")
    layout = QVBoxLayout()
    win.setLayout(layout)
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    button = QPushButton("Save")
    button.setObjectName("SaveButton")
    layout.addWidget(button)
    win.show()
    qapp.processEvents()

    try:
        result = _auditor(registry).audit()
        missing = [i for i in result["issues"] if i["object_name"] == "SaveButton"]
        assert [] == missing
    finally:
        win.close()
        qapp.processEvents()


# wanna-split: ignore[WS201]
def test_audit_does_not_flag_line_edit_with_buddy_label(
    qapp: QtWidgets.QApplication, registry: RefRegistry
) -> None:
    """Audit does not flag line edit with buddy label."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    win = QWidget()
    win.setObjectName("BuddyWindow")
    layout = QHBoxLayout()
    win.setLayout(layout)
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    label = QLabel("&Name:")
    edit = QLineEdit()
    edit.setObjectName("NameField")
    label.setBuddy(edit)
    layout.addWidget(label)
    layout.addWidget(edit)
    win.show()
    qapp.processEvents()

    try:
        result = _auditor(registry).audit()
        missing = [i for i in result["issues"] if i["object_name"] == "NameField"]
        assert [] == missing
    finally:
        win.close()
        qapp.processEvents()


def test_audit_flags_line_edit_without_buddy(
    qapp: QtWidgets.QApplication, registry: RefRegistry
) -> None:
    """Audit flags line edit without buddy."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    win = QWidget()
    win.setObjectName("NoBuddyWindow")
    layout = QVBoxLayout()
    win.setLayout(layout)
    edit = QLineEdit()
    edit.setObjectName("OrphanField")
    layout.addWidget(edit)
    win.show()
    qapp.processEvents()

    try:
        result = _auditor(registry).audit()
        missing = [i for i in result["issues"] if i["object_name"] == "OrphanField"]
        assert 1 == len(missing)
        assert "missing_accessible_name" == missing[0]["type"]
    finally:
        win.close()
        qapp.processEvents()


# --- low contrast ---


# wanna-split: ignore[WS201, WS204]
def test_audit_flags_low_contrast_label(
    qapp: QtWidgets.QApplication, registry: RefRegistry
) -> None:
    """Audit flags low contrast label."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    win = QWidget()
    win.setObjectName("LowContrastWindow")
    layout = QVBoxLayout()
    win.setLayout(layout)
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    label = QLabel("Barely visible")
    label.setObjectName("FaintLabel")
    palette = label.palette()
    palette.setColor(QPalette.ColorRole.WindowText, QColor(250, 250, 250))
    palette.setColor(QPalette.ColorRole.Window, QColor(255, 255, 255))
    label.setPalette(palette)
    label.setAutoFillBackground(True)
    layout.addWidget(label)
    win.show()
    qapp.processEvents()

    try:
        result = _auditor(registry).audit()
        low_contrast = [i for i in result["issues"] if i["object_name"] == "FaintLabel"]
        assert 1 == len(low_contrast)
        assert "low_contrast" == low_contrast[0]["type"]
        assert "error" == low_contrast[0]["severity"]
    finally:
        win.close()
        qapp.processEvents()


# wanna-split: ignore[WS201]
def test_audit_does_not_flag_high_contrast_label(
    qapp: QtWidgets.QApplication, registry: RefRegistry
) -> None:
    """Audit does not flag high contrast label."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    win = QWidget()
    win.setObjectName("HighContrastWindow")
    layout = QVBoxLayout()
    win.setLayout(layout)
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    label = QLabel("Very readable")
    label.setObjectName("ClearLabel")
    palette = label.palette()
    palette.setColor(QPalette.ColorRole.WindowText, QColor(0, 0, 0))
    palette.setColor(QPalette.ColorRole.Window, QColor(255, 255, 255))
    label.setPalette(palette)
    label.setAutoFillBackground(True)
    layout.addWidget(label)
    win.show()
    qapp.processEvents()

    try:
        result = _auditor(registry).audit()
        low_contrast = [i for i in result["issues"] if i["object_name"] == "ClearLabel"]
        assert [] == low_contrast
    finally:
        win.close()
        qapp.processEvents()


# --- tab order ---


# wanna-split: ignore[WS201]
def test_audit_flags_reversed_tab_order(
    qapp: QtWidgets.QApplication, registry: RefRegistry
) -> None:
    """Audit flags reversed tab order."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    win = QWidget()
    win.setObjectName("BadTabOrderWindow")
    top = QLineEdit(win)
    top.setObjectName("TopField")
    top.setGeometry(0, 0, 100, 20)
    middle = QLineEdit(win)
    middle.setObjectName("MiddleField")
    middle.setGeometry(0, 60, 100, 20)
    bottom = QLineEdit(win)
    bottom.setObjectName("BottomField")
    bottom.setGeometry(0, 120, 100, 20)

    # Deliberately reverse the tab order against the visual top-to-bottom layout.
    QWidget.setTabOrder(bottom, middle)
    QWidget.setTabOrder(middle, top)

    win.show()
    qapp.processEvents()

    try:
        result = _auditor(registry).audit()
        tab_issues = [i for i in result["issues"] if i["type"] == "tab_order"]
        assert len(tab_issues) >= 1
    finally:
        win.close()
        qapp.processEvents()


# wanna-split: ignore[WS201, WS209]
def test_audit_no_tab_order_issue_for_natural_order(
    qapp: QtWidgets.QApplication, registry: RefRegistry
) -> None:
    """Audit no tab order issue for natural order."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    win = QWidget()
    win.setObjectName("GoodTabOrderWindow")
    layout = QVBoxLayout()
    win.setLayout(layout)
    top = QLineEdit()
    top.setObjectName("GoodTop")
    middle = QLineEdit()
    middle.setObjectName("GoodMiddle")
    bottom = QLineEdit()
    bottom.setObjectName("GoodBottom")
    layout.addWidget(top)
    layout.addWidget(middle)
    layout.addWidget(bottom)
    win.show()
    qapp.processEvents()

    try:
        result = _auditor(registry).audit()
        tab_issues = [
            i
            for i in result["issues"]
            if i["type"] == "tab_order"
            and i["object_name"] in ("GoodTop", "GoodMiddle", "GoodBottom")
        ]
        assert [] == tab_issues
    finally:
        win.close()
        qapp.processEvents()


def test_audit_no_app_returns_empty(registry: RefRegistry) -> None:
    """Audit no app returns empty."""
    # Structural guard check, matching the layout_inspector pattern — a QApplication
    # always exists within the test suite, so this exercises the empty-issues shape.
    result = _auditor(registry).audit()
    assert "issues" in result
    assert "scanned" in result
