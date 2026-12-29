"""``describe_layout`` skips an item whose C++ object QML destroyed while the layout was read."""

from __future__ import annotations

from qtpy_mcp.probe import spatial


class _Dead:
    def isEnabled(self) -> bool:
        """Answer the enabled query."""
        raise RuntimeError("Internal C++ object (QQuickItem) already deleted.")

    def objectName(self) -> str:
        """Return the fake's object name."""
        raise RuntimeError("Internal C++ object (QQuickItem) already deleted.")


class _Alive:
    def isEnabled(self) -> bool:
        """Answer the enabled query."""
        return False

    def objectName(self) -> str:
        """Return the fake's object name."""
        return "alive"


def test_a_deleted_item_has_no_label() -> None:
    """A deleted item has no label."""
    assert spatial._safe_label_and_flags(_Dead()) is None


def test_a_live_item_reports_its_enabled_state() -> None:
    """A live item reports its enabled state."""
    info = spatial._safe_label_and_flags(_Alive())

    assert info is not None
    assert info[1] is False
