"""``Accessible.name`` of QML items is read without the leaking ``QQmlExpression``.

(``tests/fixtures/qml/accessible_names.qml``, Basic style).
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._qt import QtCore, QtWidgets
from qtpy_mcp.probe.accessibility import AccessibilityAuditor
from tests.test_qml_input import QtQuick, Scene, _destroy  # noqa: F401 (skips without QtQuick)


@pytest.fixture
def scene(qapp: QtWidgets.QApplication) -> Iterator[Scene]:
    """A loaded QML scene, destroyed after the test."""
    s = Scene(qapp, "accessible_names.qml")

    yield s
    _destroy(qapp, s.window, s.engine)


def _name(scene: Scene, name: str) -> str:
    item = scene.window.findChild(QtCore.QObject, name)
    assert item is not None, name

    return AccessibilityAuditor._item_accessible_name(item)


def test_declared_accessible_names_are_read(scene: Scene) -> None:
    """Declared accessible names are read."""
    assert "Save file" == _name(scene, "named")
    assert "Your name" == _name(scene, "namedField")


def test_items_without_a_name_fall_back_to_their_text(scene: Scene) -> None:
    """Items without a name fall back to their text."""
    assert "Plain" == _name(scene, "plain")
    assert "" == _name(scene, "bareField")
    assert "" == _name(scene, "bare")


def _expect_accessible_names(scene: Scene) -> None:
    """Expect accessible names."""
    assert "Save file" == _name(scene, "named")
    assert "Your name" == _name(scene, "namedField")
    assert "" == _name(scene, "bareField")


def test_reading_names_never_evaluates_a_qml_expression(
    scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reading names never evaluates a QML expression."""

    def forbidden(scope: object, expression: str) -> object:
        """Fail if QML is evaluated."""
        raise AssertionError(f"qml_eval({expression!r}) leaks ~2 KB inside Qt per call")

    monkeypatch.setattr(_quick, "qml_eval", forbidden)

    for _ in range(50):
        _expect_accessible_names(scene)


def test_audit_flags_only_the_control_with_no_name(scene: Scene) -> None:
    """Audit flags only the control with no name."""
    for name in ("named", "plain", "namedField", "bareField"):
        scene.ref(name)

    issues = AccessibilityAuditor(scene.reg).audit()["issues"]
    unnamed = {i["object_name"] for i in issues if i["type"] == "missing_accessible_name"}
    assert "bareField" in unnamed
    assert not unnamed & {"named", "plain", "namedField"}
