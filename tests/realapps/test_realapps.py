"""Every QML-capable tool, end to end, against real FOSS QML apps (see manifest.toml).

One test per tool so the per-app/per-tool outcome is a matrix (see ``matrix.py``). A test
fails when a tool does not work on QML; it skips only when the app has no suitable target.
"""

from __future__ import annotations

import io

import pytest
from PIL import Image

from qtpy_mcp.client import QtClientError
from tests.realapps.conftest import RunningApp

pytestmark = [pytest.mark.realapps, pytest.mark.requires_socket, pytest.mark.qt]

MIN_TREE_NODES = 15  # "non-trivial": a real app, not a single Rectangle


def _count(node: object) -> int:
    if isinstance(node, dict):
        return 1 + sum(_count(v) for v in node.get("children", []))

    return 0


def _first_ref(app: RunningApp, hint_key: str) -> str:
    return app.find_ref(app.hint(hint_key))


def _open_new_project(app: RunningApp) -> str:
    app.client.click(app.find_ref("ToolButton", text="New project"))

    return _first_ref(app, "input")


def _assert_typed_text(app: RunningApp, ref: str) -> None:
    app.client.type_text(ref, "qtpy", clear_first=True)
    assert "qtpy" in app.client.get_text(ref)["text"]


def test_list_windows(running_app: RunningApp) -> None:
    """List windows."""
    windows = running_app.client.list_windows(skip_hidden=True)["windows"]
    assert windows, "no window reported for a running QML app"


def test_qml_item_tree(running_app: RunningApp) -> None:
    """QML item tree."""
    tree = running_app.client.call("qml_items", max_depth=12)
    assert tree.get("available"), tree
    assert tree["roots"], "no QML roots found"
    total = sum(_count(r) for r in tree["roots"])
    assert total >= MIN_TREE_NODES, f"only {total} items in the tree"


def test_find_items(running_app: RunningApp) -> None:
    """A button-like item can be found."""
    assert _first_ref(running_app, "click")


def test_inspect_properties(running_app: RunningApp) -> None:
    """Inspect properties."""
    details = running_app.client.widget_details(_first_ref(running_app, "click"))
    assert "class" in details, details
    assert details.get("geometry") or details.get("properties"), details


def test_read_text(running_app: RunningApp) -> None:
    """The text tool reads a QML item."""
    result = running_app.client.get_text(_first_ref(running_app, "text"))
    assert "text" in result, result


def test_write_property(running_app: RunningApp) -> None:
    """Write property."""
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
    """A full-window screenshot has visible content."""
    png = running_app.client.screenshot(full_window=True)
    image = Image.open(io.BytesIO(png)).convert("RGB")
    assert image.width > 50 and image.height > 50
    assert len(set(image.resize((32, 32)).getdata())) > 3, "screenshot is blank/uniform"


def test_screenshot_of_item(running_app: RunningApp) -> None:
    """Screenshot of item."""
    png = running_app.client.screenshot(ref=_first_ref(running_app, "click"))
    assert Image.open(io.BytesIO(png)).width > 0


def test_click(running_app: RunningApp) -> None:
    """Clicking an item works."""
    if running_app.app.name == "ios-todolist":
        ref = _open_new_project(running_app)
        running_app.client.key_press("Escape", ref=ref)

        return

    if running_app.app.name == "samegame":
        # The board's MouseArea handles clicks on the dynamically created blocks.
        running_app.client.click(running_app.find_ref("MouseArea"))

        return

    running_app.client.click(_first_ref(running_app, "click"))


def test_type_text(running_app: RunningApp) -> None:
    """Type text."""
    uses_project_popup = running_app.app.name == "ios-todolist"
    ref = _open_new_project(running_app) if uses_project_popup else _first_ref(running_app, "input")

    try:
        _assert_typed_text(running_app, ref)
    finally:
        if uses_project_popup:
            running_app.client.key_press("Escape", ref=ref)


def test_key_press(running_app: RunningApp) -> None:
    """Key press."""
    running_app.client.key_press("Tab", ref=_first_ref(running_app, "click"))


def test_scroll(running_app: RunningApp) -> None:
    """Scrolling an item works."""
    ref = _first_ref(running_app, "scroll")
    result = running_app.client.call("scroll", ref=ref, dy=-120)
    assert result.get("ok", True) is not False, result


def test_wait_for(running_app: RunningApp) -> None:
    """Wait for."""
    ref = _first_ref(running_app, "click")
    result = running_app.client.wait_for("visible", timeout_ms=3000, ref=ref)
    assert result.get("ok", result.get("met", True)) is not False, result


def test_wait_until_idle(running_app: RunningApp) -> None:
    """Wait until idle."""
    result = running_app.client.call("wait_until", condition="event_loop_idle", timeout_ms=5000)
    assert result.get("ok", True) is not False, result


def test_expect_visible(running_app: RunningApp) -> None:
    """Expect visible."""
    ref = _first_ref(running_app, "click")
    result = running_app.client.call(
        "expect", ref=ref, kind="visible", expected=True, timeout_ms=1000
    )
    assert result.get("ok") is True, result


def _qml_errors(running_app: RunningApp) -> list[object]:
    """Collect the app's QML TypeError and ReferenceError warnings."""
    try:
        messages = running_app.client.qt_messages(level="warning")
    except QtClientError as exc:
        pytest.fail(f"qt_messages failed: {exc}")

    return [
        m
        for m in messages.get("messages", [])
        if "typeerror" in str(m).lower() or "referenceerror" in str(m).lower()
    ]


def test_no_qml_errors_logged(running_app: RunningApp) -> None:
    """No QML errors logged."""
    errors = _qml_errors(running_app)
    assert not errors, errors[:3]
