"""``qt_set_property`` must not report a plain success for a property the class does not have.

Qt's ``setProperty`` answers false and silently creates a dynamic property for an unknown name, so
a typo (``qt_set_property(ref, "tex", ...)``) used to say ``Set tex.`` while changing nothing
visible. A declared property given a value of the wrong type is an error.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest

from qtpy_mcp.probe._qt import QtWidgets
from qtpy_mcp.probe.interactor import Interactor
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.server import mcp_server


@pytest.fixture
def field(qapp: QtWidgets.QApplication) -> Iterator[QtWidgets.QLineEdit]:
    """A shown line edit."""
    edit = QtWidgets.QLineEdit()
    edit.show()
    qapp.processEvents()

    yield edit
    edit.close()
    qapp.processEvents()


class _FakeClient:
    """Answers ``set_property`` with what the probe's interactor returns."""

    def __init__(self, interactor: Interactor) -> None:
        """Store the fake's state."""
        self._interactor = interactor

    async def call(self, method: str, params: dict[str, object]) -> dict[str, object]:
        """Record the call and return a canned reply."""
        assert method == "set_property"
        reply = self._interactor.set_property(
            str(params["ref"]), str(params["property_name"]), params["value"]
        )

        return dict(reply)


def _tool_text(
    monkeypatch: pytest.MonkeyPatch, interactor: Interactor, ref: str, name: str, value: str
) -> str:
    async def connected(_instance: object) -> _FakeClient:
        """Stand in for connecting to an instance."""
        return _FakeClient(interactor)

    monkeypatch.setattr(mcp_server, "_ensure_connected", connected)

    return asyncio.run(mcp_server.qt_set_property(ref, name, value))


def test_unknown_property_is_reported_as_dynamic(
    monkeypatch: pytest.MonkeyPatch, registry: RefRegistry, field: QtWidgets.QLineEdit
) -> None:
    """Unknown property is reported as dynamic."""
    ref = str(registry.register(field))

    out = _tool_text(monkeypatch, Interactor(registry), ref, "tex", "x")

    assert "dynamic property" in out
    assert "declares no property" in out


def test_declared_property_reports_a_plain_success(
    monkeypatch: pytest.MonkeyPatch, registry: RefRegistry, field: QtWidgets.QLineEdit
) -> None:
    """Declared property reports a plain success."""
    ref = str(registry.register(field))

    out = _tool_text(monkeypatch, Interactor(registry), ref, "text", "hello")

    assert out.startswith("Set text.")
    assert field.text() == "hello"


def test_known_property_with_a_wrong_type_is_an_error(
    registry: RefRegistry, field: QtWidgets.QLineEdit
) -> None:
    """Known property with a wrong type is an error."""
    ref = str(registry.register(field))

    with pytest.raises(ValueError, match="rejected"):
        Interactor(registry).set_property(ref, "maxLength", "not a number")

    assert field.maxLength() == 32767
