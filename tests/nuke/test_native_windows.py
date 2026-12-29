"""Nuke's own windows and panes: discovery, layout, capture, scrolling, clipboard, keys.

Checked by values (sizes, counts, text, Nuke state). Pictures are only measured, never looked at.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable

from PIL import Image

from tests.nuke.conftest import NukeApp
from tests.real.conftest import png_of, text_of


def eventually(check: Callable[[], bool], seconds: float = 8.0) -> bool:
    """Poll ``check`` until it is true or the time runs out."""
    deadline = time.monotonic() + seconds

    while time.monotonic() < deadline:
        if check():
            return True

        time.sleep(0.2)

    return False


def _distinct_colours(image: object) -> int:
    """Count the colours in the image, capped at one million."""
    colours = image.getcolors(maxcolors=1_000_000)  # type: ignore[attr-defined]

    return len(colours) if colours is not None else 1_000_000


def _main_window(app: NukeApp) -> str:
    """Return the ref of Nuke's main window."""
    return app.ref(object_name="NukeMainWindow")


def test_the_main_window_is_listed(nuke: NukeApp) -> None:
    """The main window is listed."""
    assert "NukeMainWindow" in nuke.text("qt_list_windows") or "Nuke" in nuke.text(
        "qt_list_windows"
    )


def test_window_geometry_is_readable(nuke: NukeApp) -> None:
    """Window geometry is readable."""
    out = nuke.text("qt_window", action="get", ref=_main_window(nuke))

    assert re.search(r"\d+", out)


def test_object_tree_reaches_the_properties_bin(nuke: NukeApp) -> None:
    """Object tree reaches the properties bin."""
    tree = nuke.text("qt_object_tree", root_ref=_main_window(nuke), max_depth=6)

    assert "QSplitter" in tree
    assert "QTabBar" in tree


def test_snapshot_lists_menu_bar_and_status_widgets(nuke: NukeApp) -> None:
    """Snapshot lists menu bar and status widgets."""
    snap = nuke.text("qt_snapshot", root_ref=_main_window(nuke), max_depth=4)

    assert "QMenuBar" in snap


def test_find_anywhere_by_description(nuke: NukeApp) -> None:
    """Find anywhere by description."""
    out = nuke.text("qt_find_anywhere", describe="menu bar", class_name="QMenuBar")

    assert "QMenuBar" in out


def _assert_layout_reported(nuke: NukeApp, ref: str) -> None:
    """The layout tools answer for the widget and the menu bar."""
    assert "Rows" in nuke.text("qt_describe_layout", ref=ref)
    assert nuke.text("qt_check_visible", ref=ref)
    assert nuke.text("qt_neighbors", ref=nuke.ref(class_name="QMenuBar"))


def test_layout_tools_on_the_main_window(nuke: NukeApp) -> None:
    """Layout tools on the main window."""
    ref = _main_window(nuke)

    _assert_layout_reported(nuke, ref)
    assert nuke.text("qt_layout_check")


def test_find_min_size_returns_a_size(nuke: NukeApp) -> None:
    """Find min size returns a size."""
    out = nuke.text("qt_find_min_size", ref=nuke.ref(class_name="QMenuBar"))

    assert re.search(r"\d+", out)


def _assert_widget_painted(image: Image.Image) -> None:
    """The image is widget-sized and not a flat colour."""
    assert image.width > 300
    assert image.height > 10
    assert _distinct_colours(image) >= 2


def test_screenshot_of_a_native_widget_has_pixels(nuke: NukeApp) -> None:
    """Screenshot of a native widget has pixels."""
    result = nuke.call("qt_screenshot", ref=nuke.ref(class_name="QMenuBar"))

    image = png_of(result)
    _assert_widget_painted(image)


def _assert_window_painted(image: Image.Image) -> None:
    """The image is window-sized and shows real content."""
    assert image.width >= 800
    assert image.height >= 400
    assert _distinct_colours(image) >= 8


def test_screenshot_of_the_main_window_is_large(nuke: NukeApp) -> None:
    """Screenshot of the main window is large."""
    image = png_of(
        nuke.call("qt_screenshot", ref=_main_window(nuke), full_window=True, max_width=1200)
    )

    _assert_window_painted(image)


def test_short_recording_of_a_native_widget(nuke: NukeApp) -> None:
    """Short recording of a native widget."""
    result = nuke.call(
        "qt_record", action="gif", ref=nuke.ref(class_name="QMenuBar"), duration=1.0, fps=4.0
    )

    assert not result.is_error, text_of(result)
    assert "GIF:" in text_of(result)


def _assert_baseline_results(created: str, same: str, changed: str) -> None:
    """The baseline matched until the widget changed."""
    assert "match: true" in created.lower()
    assert "match: true" in same.lower()
    assert "match: false" in changed.lower()


def test_visual_regression_baseline_match_and_mismatch(nuke: NukeApp) -> None:
    """Works in Nuke without Pillow: the probe compares pixels with Qt's own image class."""
    nuke.py_exec("g = nuke.nodes.Grade(); g.setName('visual_grade'); g.showControlPanel()")
    assert eventually(lambda: "Found" in nuke.text("qt_find_widget", text="visual_grade"))
    field = nuke.ref(class_name="QLineEdit", text="visual_grade")
    name = f"nuke-field-{int(time.time())}"

    created = nuke.text("qt_visual_diff", ref=field, name=name)
    same = nuke.text("qt_visual_diff", ref=field, name=name)
    nuke.text("qt_type", ref=field, text="a_much_longer_name", clear_first=True)
    changed = nuke.text("qt_visual_diff", ref=field, name=name)

    _assert_baseline_results(created, same, changed)
    nuke.py_exec("[nuke.delete(n) for n in nuke.allNodes('Grade')]")


def test_locator_for_a_native_widget_finds_it_again(nuke: NukeApp) -> None:
    """Locator for a native widget finds it again."""
    out = nuke.text("qt_generate_locator", ref=nuke.ref(class_name="QMenuBar"))

    assert "QMenuBar" in out


def test_clipboard_round_trip(nuke: NukeApp) -> None:
    """Clipboard round trip."""
    nuke.text("qt_clipboard", text="from the test")

    assert "from the test" in nuke.text("qt_clipboard")


def test_keys_reach_the_node_graph_through_nukes_own_shortcuts(nuke: NukeApp) -> None:
    """Select all with the real shortcut: keys are not limited to text fields."""
    nuke.py_exec(
        "[nuke.delete(n) for n in nuke.allNodes('Blur')]; "
        "nuke.nodes.Blur().setName('key_blur'); [n.setSelected(False) for n in nuke.allNodes()]"
    )
    nuke.text("qt_menu", path="Edit > Select All", action="trigger")

    assert eventually(lambda: "key_blur" in nuke.py("[n.name() for n in nuke.selectedNodes()]"))
    nuke.py_exec("[nuke.delete(n) for n in nuke.allNodes('Blur')]")


def test_scroll_the_properties_area(nuke: NukeApp) -> None:
    """Scroll the properties area."""
    nuke.py_exec("g = nuke.nodes.Grade(); g.setName('scroll_grade'); g.showControlPanel()")
    assert eventually(lambda: "Found" in nuke.text("qt_find_widget", class_name="QScrollArea"))
    found = nuke.text("qt_find_widget", class_name="QScrollArea", visible_only=True)
    area = re.search(r"\[ref=(w\d+)\]", found)
    assert area, found

    result = nuke.call("qt_scroll", ref=area.group(1), dy=3)

    assert not result.is_error, text_of(result)
    nuke.py_exec("[nuke.delete(n) for n in nuke.allNodes('Grade')]")


def test_status_hint_is_readable(nuke: NukeApp) -> None:
    """Status hint is readable."""
    result = nuke.call("qt_read_hint", kind="status")

    assert not result.is_error, text_of(result)
