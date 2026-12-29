"""A QML drag whose source item is destroyed during the gesture still reports success."""

from __future__ import annotations

from typing import NoReturn

from qtpy_mcp.probe._quick_input import QuickInput
from qtpy_mcp.probe.ref_registry import RefRegistry


class _Gone:
    def metaObject(self) -> NoReturn:
        """Fail like a deleted Qt object."""
        raise RuntimeError("Internal C++ object (QQuickItem) already deleted.")


def test_describe_of_a_deleted_item_is_none() -> None:
    """Describe of a deleted item is none."""
    quick_input = QuickInput(RefRegistry())

    assert quick_input._describe_or_none(_Gone()) is None
