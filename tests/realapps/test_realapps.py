"""Every QML-capable tool, end to end, against real FOSS QML apps (see manifest.toml).

One test per tool so the per-app/per-tool outcome is a matrix (see ``matrix.py``). A test
fails when a tool does not work on QML; it skips only when the app has no suitable target.
"""

from __future__ import annotations

import io
from typing import Any

import pytest
from PIL import Image

from qtpy_mcp.client import QtClientError
from tests.realapps.conftest import RunningApp

pytestmark = [pytest.mark.realapps, pytest.mark.requires_socket, pytest.mark.qt]

MIN_TREE_NODES = 15  # "non-trivial": a real app, not a single Rectangle


def _count(node: Any) -> int:
    if isinstance(node, dict):
        return 1 + sum(_count(v) for v in node.get("children", []))
    return 0


def _first_ref(app: RunningApp, hint_key: str) -> str:
    cls = app.hint(hint_key)
    found = app.client.find_widget(class_name=cls, visible_only=True)
    if not found.get("widgets"):
        pytest.fail(f"find_widget(class_name={cls!r}) returned no items: {found}")
    return str(found["widgets"][0]["ref"])


def test_list_windows(running_app: RunningApp) -> None:
    windows = running_app.client.list_windows(skip_hidden=True)["windows"]
    assert windows, "no window reported for a running QML app"


def test_qml_item_tree(running_app: RunningApp) -> None:
    tree = running_app.client.call("qml_items", max_depth=12)
    assert tree.get("available"), tree
    assert tree["roots"], "no QML roots found"
    total = sum(_count(r) for r in tree["roots"])
    assert total >= MIN_TREE_NODES, f"only {total} items in the tree"


def test_find_items(running_app: RunningApp) -> None:
    assert _first_ref(running_app, "click")


def test_inspect_properties(running_app: RunningApp) -> None:
    details = running_app.client.widget_details(_first_ref(running_app, "click"))
    assert "class" in details, details
    assert details.get("geometry") or details.get("properties"), details


def test_read_text(running_app: RunningApp) -> None:
    result = running_app.client.get_text(_first_ref(running_app, "text"))
    assert "text" in result, result


def test_write_property(running_app: RunningApp) -> None:
    ref = _first_ref(running_app, "click")
    result = running_app.client.set_property(ref, "opacity", 0.5)
    assert result.get("ok") is True, result
    check = running_app.client.call(
        "expect",
        ref=ref,
        kind="property",
        property_name="opacity",
        expected=0.5,
        timeout_ms=1000,
    )
    assert check.get("ok") is True, check


def test_screenshot(running_app: RunningApp) -> None:
    png = running_app.client.screenshot(full_window=True)
    image = Image.open(io.BytesIO(png)).convert("RGB")
    assert image.width > 50 and image.height > 50
    assert len(set(image.resize((32, 32)).getdata())) > 3, "screenshot is blank/uniform"


def test_screenshot_of_item(running_app: RunningApp) -> None:
    png = running_app.client.screenshot(ref=_first_ref(running_app, "click"))
    assert Image.open(io.BytesIO(png)).width > 0


def test_click(running_app: RunningApp) -> None:
    running_app.client.click(_first_ref(running_app, "click"))


def test_type_text(running_app: RunningApp) -> None:
    ref = _first_ref(running_app, "input")
    running_app.client.type_text(ref, "qtpy", clear_first=True)
    assert "qtpy" in running_app.client.get_text(ref)["text"]


def test_key_press(running_app: RunningApp) -> None:
    running_app.client.key_press("Tab", ref=_first_ref(running_app, "click"))


def test_scroll(running_app: RunningApp) -> None:
    ref = _first_ref(running_app, "scroll")
    result = running_app.client.call("scroll", ref=ref, dy=-120)
    assert result.get("ok", True) is not False, result


def test_wait_for(running_app: RunningApp) -> None:
    ref = _first_ref(running_app, "click")
    result = running_app.client.wait_for("visible", timeout_ms=3000, ref=ref)
    assert result.get("ok", result.get("met", True)) is not False, result


def test_wait_until_idle(running_app: RunningApp) -> None:
    result = running_app.client.call("wait_until", condition="event_loop_idle", timeout_ms=5000)
    assert result.get("ok", True) is not False, result


def test_expect_visible(running_app: RunningApp) -> None:
    ref = _first_ref(running_app, "click")
    result = running_app.client.call(
        "expect", ref=ref, kind="visible", expected=True, timeout_ms=1000
    )
    assert result.get("ok") is True, result


def test_no_qml_errors_logged(running_app: RunningApp) -> None:
    try:
        messages = running_app.client.qt_messages(level="warning")
    except QtClientError as exc:
        pytest.fail(f"qt_messages failed: {exc}")
    errors = [
        m
        for m in messages.get("messages", [])
        if "typeerror" in str(m).lower() or "referenceerror" in str(m).lower()
    ]
    assert not errors, errors[:3]
