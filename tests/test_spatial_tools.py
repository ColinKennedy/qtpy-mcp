"""MCP wrappers for the spatial tools, against a stub probe client (no Qt needed)."""

from __future__ import annotations

import pytest
from mcp import Client
from mcp.types import CallToolResult

from qtpy_mcp.json_types import JsonObject
from qtpy_mcp.server import mcp_server
from tests.fakes import call, png_b64, run

WIDGET = {
    "ref": "w2",
    "class": "QLineEdit",
    "objectName": "mailEdit",
    "text": None,
    "geometry": {"x": 0, "y": 0, "width": 80, "height": 20},
    "visible": True,
    "enabled": True,
}


class StubClient:
    """A probe client returning canned replies."""

    def __init__(self) -> None:
        """Start with no recorded calls."""
        self.calls: list[tuple[str, JsonObject]] = []

    async def call(self, method: str, params: JsonObject, timeout: float | None = None) -> object:
        """Record the call and return a canned reply."""
        self.calls.append((method, params))

        if method == "find_relative":
            return {
                "widgets": [{**WIDGET, "gap": 6, "aligned": False}],
                "count": 1,
                "relation": "below",
                "reference": {**WIDGET, "ref": "w1", "class": "QLabel"},
            }

        if method == "neighbors":
            return {
                "reference": {**WIDGET, "ref": "w1"},
                "above": None,
                "below": {**WIDGET, "gap": 4, "aligned": True},
                "left_of": None,
                "right_of": None,
            }

        if method == "describe_layout":
            return {
                "text": "Window QWidget ...\nRows (1)",
                "widgets": [],
                "rows": [],
                "buddies": [],
                "tab_order": [],
            }

        if method == "occlusion":
            return {
                "ref": "w1",
                "class": "QPushButton",
                "visible": True,
                "fully_visible": False,
                "visible_fraction": 0.5,
                "covered_fraction": 0.5,
                "clipped_fraction": 0.0,
                "z_index": 2,
                "occluders": [{"class": "QFrame", "ref": "w7"}],
            }

        if method == "screenshot_annotated":
            return {
                "image": png_b64((1, 2, 3)),
                "width": 48,
                "height": 32,
                "format": "png",
                "legend": [{"n": 1, "ref": "w2", "class": "QLineEdit", "objectName": "x"}],
            }

        raise AssertionError(method)


@pytest.fixture
def stub(monkeypatch: pytest.MonkeyPatch) -> StubClient:
    """A stub client the server uses in place of a probe."""
    client = StubClient()

    async def connected(instance: object = None) -> StubClient:
        """Stand in for connecting to an instance."""
        return client

    monkeypatch.setattr(mcp_server, "_ensure_connected", connected)

    return client


def _expect_relation_text(error: bool, text: str) -> None:
    """Expect relation text."""
    assert not error
    assert "below QLabel [ref=w1]" in text
    assert "gap=6px (offset)" in text


def test_find_widget_relation(stub: StubClient) -> None:
    """Find widget relation."""
    text, error = run(
        lambda: call(
            "qt_find_widget", {"relation": "below", "to": "Name:", "class_name": "QLineEdit"}
        )
    )
    _expect_relation_text(error, text)
    method, params = stub.calls[0]
    assert method == "find_relative"
    assert params["to"] == "Name:" and params["class_name"] == "QLineEdit"


def test_neighbors_describe_and_visible(stub: StubClient) -> None:
    """Neighbors describe and visible."""
    text, _ = run(lambda: call("qt_neighbors", {"ref": "w1"}))
    assert "below: QLineEdit" in text and "gap=4px" in text and "above: none" in text
    text, _ = run(lambda: call("qt_describe_layout", {"ref": "w1"}))
    assert text.startswith("Window QWidget")
    text, _ = run(lambda: call("qt_check_visible", {"ref": "w3"}))
    assert "partly visible" in text and "covered by QFrame [ref=w7]" in text


def test_screenshot_annotate(stub: StubClient) -> None:
    """Screenshot annotate."""

    async def main() -> CallToolResult:
        """Run the client calls and return what the test checks."""
        async with Client(mcp_server.mcp) as client:
            return await client.call_tool("qt_screenshot", {"ref": "w1", "annotate": True})

    result = run(main)
    assert [c.type for c in result.content] == ["image", "text"]
    assert "1: QLineEdit" in result.content[1].text and "[ref=w2]" in result.content[1].text
    assert stub.calls[0][0] == "screenshot_annotated"
