"""An ephemeral wrapper's recycled Python ID must not hide another item."""

from collections.abc import Iterator

import pytest

from qtpy_mcp.locator_types import Locator
from qtpy_mcp.probe import _quick, _quick_locators


class EphemeralItem:
    """A short-lived fake item."""

    __slots__ = ("name",)

    def __init__(self, name: str) -> None:
        """Store the item's name."""
        self.name = name

    def objectName(self) -> str:
        """Return the fake's object name."""
        return self.name


def test_locator_walk_keeps_identity_stable_for_ephemeral_wrappers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Locator walk keeps identity stable for ephemeral wrappers."""
    root = object()
    created: list[int] = []

    def items(_root: object) -> Iterator[object]:
        """The items the test uses."""
        for index in range(100):
            item = EphemeralItem("target" if index == 99 else "other")
            created.append(id(item))

            yield item

    monkeypatch.setattr(_quick, "content_roots", lambda: [root])
    monkeypatch.setattr(_quick, "iter_items", items)
    locator: Locator = {
        "version": 1,
        "kind": "quick",
        "strategy": "object_name",
        "object_name": "target",
    }
    found = _quick_locators.matching(locator, visible_only=False)
    assert 1 == len(found), f"visited {len(set(created))} distinct IDs for {len(created)} items"
    assert "target" == found[0].objectName()
