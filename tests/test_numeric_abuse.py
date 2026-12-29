"""Hostile arguments (NaN, infinity, huge, negative, wrong type) and hostile sizes.

Found by ``scripts/numeric_abuse_sweep.py``: every one of these used to give a raw
``TypeError``/``OverflowError``, hang the GUI thread, or crash the host. Each must now give a
clear ``ValueError`` (or a truncated, marked result) and leave the application usable.
"""

from __future__ import annotations

import time
from collections.abc import Iterator

import pytest

from qtpy_mcp.json_types import call_with_params
from qtpy_mcp.probe import Probe
from qtpy_mcp.probe._json import _MAX_TEXT_CHARS, to_json
from qtpy_mcp.probe._limits import MAX_STEPS
from qtpy_mcp.probe._qt import QtCore, QtWidgets
from tests.qml_core_support import has_quick, load_view, pump

pytestmark = pytest.mark.qt

_NAN = float("nan")
_INF = float("inf")


# ---------------------------------------------------------------- deep trees need no recursion

DEPTH = 1200  # deeper than Python's default recursion limit of 1000


@pytest.fixture
def probe(qapp: QtWidgets.QApplication) -> Iterator[Probe]:
    """Provide a probe and shut it down afterwards."""
    instance = Probe(qapp)

    yield instance
    instance.shutdown()
    instance.setParent(None)
    instance.deleteLater()
    qapp.processEvents()


@pytest.fixture
def button_ref(probe: Probe, qapp: QtWidgets.QApplication) -> Iterator[str]:
    """A ref to a live widget, so argument checks are reached rather than a stale-ref error."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    button = QtWidgets.QPushButton("numeric abuse")
    button.setObjectName("numericAbuseButton")
    button.show()
    qapp.processEvents()

    yield _first_ref(probe, "numericAbuseButton")
    button.close()
    button.deleteLater()
    qapp.processEvents()


def _first_ref(probe: Probe, object_name: str) -> str:
    found = probe._dispatch_guarded("find_widget", {"object_name": object_name})
    assert isinstance(found, dict)
    widgets = found["widgets"]
    assert isinstance(widgets, list)
    first = widgets[0]
    assert isinstance(first, dict)

    return str(first["ref"])


# ---------------------------------------------------------------- argument validation


def _numbers(count: int, label: str = "x", rect: list[int] | None = None) -> str:
    return f"{count}{label}{rect}"


def _optional(count: int | None = None, names: list[str] | None = None) -> str:
    return f"{count}{names}"


def _text(name: str) -> str:
    return name


def _floats(scale: float = 1.0, point: tuple[float, float] | None = None) -> str:
    return f"{scale}{point}"


def _rows(regions: list[list[int]] | None = None, mime: dict[str, str] | None = None) -> str:
    return f"{regions}{mime}"


@pytest.mark.parametrize("value", [_NAN, _INF, -_INF, 10**30, 2**63, "5", True, None, [1], {}])
def test_an_int_parameter_refuses_everything_that_is_not_a_usable_whole_number(
    value: object,
) -> None:
    """Non-numbers, NaN, infinity and oversized ints raise naming the parameter."""
    with pytest.raises(ValueError, match="count"):
        call_with_params(_numbers, {"count": value})  # type: ignore[dict-item]


def test_an_int_parameter_takes_whole_numbers_even_as_floats() -> None:
    """A whole float becomes an int; a fractional one is refused."""
    assert "3xNone" == call_with_params(_numbers, {"count": 3.0})
    assert "-4xNone" == call_with_params(_numbers, {"count": -4})

    with pytest.raises(ValueError, match="whole number"):
        call_with_params(_numbers, {"count": 2.5})


@pytest.mark.parametrize("value", [_NAN, _INF, -_INF, 1e308, "1.0", [1.0], True])
def test_a_float_parameter_refuses_nan_infinity_and_wrong_types(value: object) -> None:
    """NaN, infinity and non-numbers raise naming the parameter."""
    with pytest.raises(ValueError, match="scale"):
        call_with_params(_floats, {"scale": value})  # type: ignore[dict-item]


def test_a_float_parameter_takes_an_int_and_a_float() -> None:
    """Both ints and floats are accepted for a float."""
    assert "2None" == call_with_params(_floats, {"scale": 2})
    assert "0.5[1, 2.5]" == call_with_params(_floats, {"scale": 0.5, "point": [1, 2.5]})


@pytest.mark.parametrize(
    "value", [_NAN, [_NAN, 1], [_INF], ["a"], "12", {"x": 1}, 7, [[1]], [True]]
)
def test_a_list_of_numbers_parameter_refuses_bad_elements(value: object) -> None:
    """A list holding a bad element raises naming the parameter."""
    with pytest.raises(ValueError, match="rect"):
        call_with_params(_numbers, {"count": 1, "rect": value})  # type: ignore[dict-item]


def test_nested_lists_and_dicts_are_checked_recursively() -> None:
    """Errors name the nested position of the bad value."""
    with pytest.raises(ValueError, match=r"regions\[1\]\[0\]"):
        call_with_params(_rows, {"regions": [[1, 2], [_NAN, 4]]})

    with pytest.raises(ValueError, match="mime"):
        call_with_params(_rows, {"mime": {"text/plain": 5}})

    reply = call_with_params(_rows, {"regions": [[1, 2]], "mime": {"a": "b"}})
    assert "[[1, 2]]{'a': 'b'}" == reply


def test_none_is_only_accepted_where_the_annotation_allows_it() -> None:
    """``None`` is refused unless the type allows it."""
    assert "NoneNone" == call_with_params(_optional, {"count": None, "names": None})

    with pytest.raises(ValueError, match="names"):
        call_with_params(_optional, {"names": [1, 2]})

    with pytest.raises(ValueError, match="name must be a string"):
        call_with_params(_text, {"name": 5})


def test_unknown_and_missing_parameters_are_named() -> None:
    """The error lists accepted parameters or the missing one."""
    with pytest.raises(ValueError, match=r"unknown parameter 'bogus' \(accepted: count, label"):
        call_with_params(_numbers, {"count": 1, "bogus": 1})

    with pytest.raises(ValueError, match=r"missing required parameter.*count"):
        call_with_params(_numbers, {})


def test_probe_dispatch_gives_a_value_error_not_a_type_error(probe: Probe) -> None:
    """Bad numbers sent to the probe raise ``ValueError``."""
    for method, params in (
        ("click", {"ref": "w1", "position": _NAN}),
        ("scroll", {"ref": "w1", "dy": _INF}),
        ("window_control", {"action": "resize", "width": 10**12, "height": 5}),
        ("batch", {"steps": _NAN}),
        ("highlight", {"ref": "w1", "line_width": _NAN}),
    ):
        with pytest.raises(ValueError):  # noqa: PT011 - the message is checked by the sweep
            probe._dispatch_guarded(method, params)


# ---------------------------------------------------------------- one wait policy


def _assert_wait_rejected(reply: object, started: float) -> None:
    """Assert the first step failed quickly."""
    assert isinstance(reply, dict)
    assert 0 == reply["failed_at"]
    assert time.monotonic() - started < 2


@pytest.mark.parametrize("value", [_NAN, _INF, -_INF, -1, 10**9, 120_001])
def test_a_wait_over_the_limit_is_rejected_everywhere(probe: Probe, value: float) -> None:
    """One policy: reject, never clamp (a clamped 'infinite' wait still froze the GUI 120 s)."""
    started = time.monotonic()

    with pytest.raises(ValueError, match="between 0 and 120000"):
        probe._dispatch_guarded("wait_for", {"condition": "exists", "timeout_ms": value})

    reply = probe._dispatch_guarded(
        "batch", {"steps": [{"method": "wait", "params": {"ms": value}}]}
    )
    _assert_wait_rejected(reply, started)


# ---------------------------------------------------------------- counts and sizes


def test_drag_steps_are_capped(probe: Probe, button_ref: str) -> None:
    """A drag step count outside the limit is refused quickly."""
    started = time.monotonic()

    for steps in (0, -3, MAX_STEPS + 1, 10**9):
        with pytest.raises(ValueError, match="steps must be between 1 and"):
            probe._dispatch_guarded(
                "drag", {"source": button_ref, "target": button_ref, "steps": steps}
            )

    assert time.monotonic() - started < 2


def test_focus_steps_are_capped(probe: Probe) -> None:
    """A huge focus step count is refused."""
    with pytest.raises(ValueError, match="steps must be between 1 and"):
        probe._dispatch_guarded("focus", {"action": "next", "steps": 10**9})


def test_find_min_size_refuses_a_giant_start_size(
    qapp: QtWidgets.QApplication, probe: Probe
) -> None:
    """A start size too large for Qt is refused."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    window = QtWidgets.QWidget()
    window.setObjectName("minSizeWindow")
    window.show()

    try:
        ref = _first_ref(probe, "minSizeWindow")

        for start in (10**9, -5):
            with pytest.raises(ValueError, match="width and height"):
                probe._dispatch_guarded("find_min_size", {"ref": ref, "start_width": start})
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()


# ---------------------------------------------------------------- screenshot arguments


@pytest.mark.parametrize("fmt", ["bogus", "", "gif", "png; drop"])
def test_screenshot_refuses_an_unknown_format(probe: Probe, fmt: str) -> None:
    """Formats other than PNG and JPEG are refused."""
    with pytest.raises(ValueError, match="format must be 'png' or 'jpeg'"):
        probe._dispatch_guarded("screenshot", {"format": fmt})


@pytest.mark.parametrize("quality", [500, 0, -1, 101])
def test_screenshot_refuses_a_quality_outside_1_to_100(probe: Probe, quality: int) -> None:
    """A JPEG quality out of range is refused."""
    with pytest.raises(ValueError, match="quality must be an integer from 1 to 100"):
        probe._dispatch_guarded("screenshot", {"format": "jpeg", "quality": quality})


@pytest.mark.parametrize("size", [0, -5])
def test_screenshot_refuses_a_non_positive_size(probe: Probe, size: int) -> None:
    """A zero or negative maximum size is refused."""
    with pytest.raises(ValueError, match="at least 1"):
        probe._dispatch_guarded("screenshot", {"max_width": size})


def test_screenshot_accepts_jpg_as_jpeg(qapp: QtWidgets.QApplication, probe: Probe) -> None:
    """``jpg`` is an alias for the JPEG format."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    window = QtWidgets.QLabel("shot")
    window.show()

    try:
        shot = probe._dispatch_guarded("screenshot", {"full_window": True, "format": "jpg"})
        assert isinstance(shot, dict)
        assert "jpeg" == shot["format"]
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()


@pytest.mark.skipif(not has_quick(), reason="binding has no QtQuick")
def test_qml_screenshot_validates_arguments_before_grabbing(
    qapp: QtWidgets.QApplication, probe: Probe
) -> None:
    """Bad format or quality is refused for a QML item too."""
    view = load_view("basic.qml")

    try:
        ref = _first_ref(probe, "box")

        with pytest.raises(ValueError, match="format must be"):
            probe._dispatch_guarded("screenshot", {"ref": ref, "format": "bogus"})

        with pytest.raises(ValueError, match="quality must be"):
            probe._dispatch_guarded("screenshot", {"ref": ref, "format": "jpeg", "quality": 500})

        shot = probe._dispatch_guarded("screenshot", {"ref": ref, "format": "jpeg", "quality": 90})
        assert isinstance(shot, dict)
        assert "jpeg" == shot["format"]
    finally:
        view.close()
        view.deleteLater()
        pump(20)


# ---------------------------------------------------------------- highlight_stop


def test_highlight_stop_without_an_id_says_what_is_needed(probe: Probe) -> None:
    """A missing or non-string highlight id gives a clear error."""
    for params in ({}, {"highlight_id": None}, {"highlight_id": ""}):
        with pytest.raises(ValueError, match="needs the highlight_id"):
            probe._dispatch_guarded("highlight_stop", params)

    with pytest.raises(ValueError, match="highlight_id must be a string"):
        probe._dispatch_guarded("highlight_stop", {"highlight_id": 7})

    assert (
        {
            "ok": False,
            "error": "Unknown highlight_id 'h99'",
        }
    ) == probe._dispatch_guarded("highlight_stop", {"highlight_id": "h99"})


# ---------------------------------------------------------------- output budgets


def _assert_truncated_text(reply: object) -> None:
    """Assert the text was cut to the limit and reports its length."""
    assert isinstance(reply, dict)
    assert reply["truncated"] is True
    assert reply["length"] == _MAX_TEXT_CHARS + 5000


def test_get_text_cuts_a_huge_text_and_says_so(qapp: QtWidgets.QApplication, probe: Probe) -> None:
    """A huge text reply is cut and says how much was dropped."""
    edit = QtWidgets.QPlainTextEdit()
    edit.setObjectName("big")
    # Short lines: showing one 1M-character line hangs the layout on PyQt5 and Windows PyQt6.
    edit.setPlainText(("x" * 99 + "\n") * ((_MAX_TEXT_CHARS + 5000) // 100))
    edit.show()

    try:
        reply = probe._dispatch_guarded("get_text", {"ref": _first_ref(probe, "big")})
        _assert_truncated_text(reply)
        assert len(str(reply["text"])) < _MAX_TEXT_CHARS + 200
        assert "truncated: 5000 more characters" in str(reply["text"])
    finally:
        edit.close()
        edit.deleteLater()
        qapp.processEvents()


def _assert_whole_text(reply: object) -> None:
    """Assert the short text came back with no truncated marker."""
    assert isinstance(reply, dict)
    assert "hello" == reply["text"]
    assert "truncated" not in reply


def test_get_text_of_a_short_text_has_no_truncated_marker(
    qapp: QtWidgets.QApplication, probe: Probe
) -> None:
    """A short text reply is returned whole and unmarked."""
    field = QtWidgets.QLineEdit("hello")
    field.setObjectName("small")
    field.show()

    try:
        reply = probe._dispatch_guarded("get_text", {"ref": _first_ref(probe, "small")})
        _assert_whole_text(reply)
    finally:
        field.close()
        field.deleteLater()
        qapp.processEvents()


def _assert_truncated_clipboard(big: str, reply: object) -> None:
    """Assert the clipboard text was cut and reports its length."""
    assert isinstance(reply, dict)
    assert reply["truncated"] is True
    assert reply["length"] == len(big)


def test_clipboard_cuts_a_huge_text_and_says_so(qapp: QtWidgets.QApplication, probe: Probe) -> None:
    """A huge clipboard reply is cut and reports the full length."""
    big = "y" * (_MAX_TEXT_CHARS + 10)

    try:
        reply = probe._dispatch_guarded("clipboard", {"text": big})
        _assert_truncated_clipboard(big, reply)
        assert len(str(reply["text"])) < _MAX_TEXT_CHARS + 200
    finally:
        QtWidgets.QApplication.clipboard().setText("")


def test_to_json_stops_at_a_total_node_budget() -> None:
    """Converting a giant nested list stops early and is marked inexact."""
    wide = [[0] * 10_000 for _ in range(10_000)]  # 10**8 leaves if it were unbounded

    started = time.monotonic()
    converted, exact = to_json(wide)

    assert not exact
    assert time.monotonic() - started < 5
    assert isinstance(converted, list)
    leaves = sum(len(row) for row in converted if isinstance(row, list))
    assert leaves <= 100_000


def test_to_json_cuts_one_giant_string_and_a_pile_of_big_ones() -> None:
    """One huge string or many large ones are cut to a total budget."""
    one, exact = to_json("z" * (_MAX_TEXT_CHARS * 3))
    assert not exact
    assert isinstance(one, str)
    assert len(one) < _MAX_TEXT_CHARS + 200

    many, exact = to_json(["q" * (_MAX_TEXT_CHARS - 1)] * 50)
    assert not exact
    assert isinstance(many, list)
    assert sum(len(item) for item in many if isinstance(item, str)) < 4_000_000


def test_to_json_keeps_ordinary_values_exact() -> None:
    """Small values convert unchanged and are reported exact."""
    value = {"a": [1, 2.5, "x", None, True], "b": {"c": "d"}}

    assert (value, True) == to_json(value)


@pytest.fixture
def deep_window(qapp: QtWidgets.QApplication) -> Iterator[QtWidgets.QWidget]:
    """Build a very deeply nested widget tree."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    top = QtWidgets.QWidget()
    top.resize(300, 300)
    parent = top

    for index in range(DEPTH):
        # NOTE: test fixture widget; a tooltip would change what the tools under test see.
        child = QtWidgets.QWidget(parent)
        child.setObjectName(f"deepw{index}")
        child.resize(250, 250)
        parent = child

    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    label = QtWidgets.QLabel("deep label", parent)
    label.setObjectName("deepLabel")
    top.show()
    qapp.processEvents()

    yield top
    top.close()
    top.deleteLater()
    qapp.processEvents()


@pytest.mark.parametrize("method", ["layout_check", "accessibility_audit", "thread_check"])
def test_whole_tree_inspectors_survive_a_very_deep_widget_tree(
    probe: Probe, deep_window: QtWidgets.QWidget, method: str
) -> None:
    """Tree inspectors reply without a recursion error on a deep tree."""
    reply = probe._dispatch_guarded(method, {})

    assert isinstance(reply, dict)


def test_locator_walk_survives_a_very_deep_widget_tree(
    probe: Probe, deep_window: QtWidgets.QWidget
) -> None:
    """Locating the deepest widget does not overflow the stack."""
    reply = probe._dispatch_guarded("generate_locator", {"ref": _first_ref(probe, "deepLabel")})

    assert isinstance(reply, dict)


def _assert_deep_tree_replies(annotated: object, clicked: object) -> None:
    """Assert both calls replied and the annotation has a legend."""
    assert isinstance(annotated, dict)
    assert annotated["legend"]
    assert isinstance(clicked, dict)


@pytest.mark.skipif(not has_quick(), reason="binding has no QtQuick")
def test_qml_annotation_and_hit_scan_survive_a_very_deep_item_tree(
    qapp: QtWidgets.QApplication, probe: Probe
) -> None:
    """Annotated screenshots and hit tests handle a deep QML tree."""
    view = load_view("deep_tree.qml")

    try:
        root = view.rootObject()
        assert root is not None
        root.setProperty("deepLevels", DEPTH)
        pump(100)
        ref = _first_ref(probe, "visibleBox")

        annotated = probe._dispatch_guarded("screenshot_annotated", {"full_window": True})
        clicked = probe._dispatch_guarded("mouse", {"ref": ref, "action": "click"})

        _assert_deep_tree_replies(annotated, clicked)
    finally:
        view.close()
        view.deleteLater()
        pump(20)


# ---------------------------------------------------------------- destroyed QML targets


@pytest.mark.skipif(not has_quick(), reason="binding has no QtQuick")
@pytest.mark.parametrize("method", ["screenshot", "record_start", "highlight", "occlusion"])
def test_destroyed_qml_item_gives_a_clear_error_from_every_capture_entry_point(
    qapp: QtWidgets.QApplication, probe: Probe, method: str
) -> None:
    """Capturing a destroyed item says it no longer exists."""
    view = load_view("deep_tree.qml")

    try:
        ref = _first_ref(probe, "loaded")
        root = view.rootObject()
        assert root is not None
        QtCore.QMetaObject.invokeMethod(
            root, "dropLoaded", QtCore.Qt.ConnectionType.DirectConnection
        )
        pump(150)

        with pytest.raises(ValueError, match="no longer exists") as caught:
            probe._dispatch_guarded(method, {"ref": ref})

        assert "libshiboken" not in str(caught.value)
    finally:
        view.close()
        view.deleteLater()
        pump(20)


# ---------------------------------------------------------------- found by the sweep


def test_set_value_refuses_unusable_numbers_for_spin_boxes_and_sliders(
    qapp: QtWidgets.QApplication, probe: Probe
) -> None:
    """Out-of-range values are refused and the spin box keeps its value."""
    spin = QtWidgets.QSpinBox()
    spin.setObjectName("sweepSpin")
    spin.show()

    try:
        ref = _first_ref(probe, "sweepSpin")

        for value in (_NAN, _INF, 1e308, "abc", "1e999", 2**31):
            with pytest.raises(ValueError, match=r"value|number"):
                probe._dispatch_guarded("set_value", {"ref": ref, "value": value})

        probe._dispatch_guarded("set_value", {"ref": ref, "value": 7})
        assert 7 == spin.value()
    finally:
        spin.close()
        spin.deleteLater()
        qapp.processEvents()


@pytest.mark.parametrize("fps", [1e-300, 0, -1, _NAN, _INF, 31])
def test_record_start_refuses_an_unusable_fps(probe: Probe, button_ref: str, fps: float) -> None:
    """An unusable recording frame rate is refused."""
    with pytest.raises(ValueError, match="fps"):
        probe._dispatch_guarded("record_start", {"ref": button_ref, "fps": fps})


@pytest.mark.parametrize("locator", ["x", 5, None, [], _NAN])
def test_resolve_locator_refuses_a_non_object(probe: Probe, locator: object) -> None:
    """A locator that is not an object is refused."""
    with pytest.raises(ValueError, match="locator"):
        probe._dispatch_guarded("resolve_locator", {"locator": locator})  # type: ignore[dict-item]


def test_an_integer_too_large_for_qt_is_refused_before_it_reaches_the_binding(
    qapp: QtWidgets.QApplication, probe: Probe
) -> None:
    """Huge integers raise ``ValueError`` before reaching Qt."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    label = QtWidgets.QLabel("x")
    label.setObjectName("bigInt")
    label.show()

    try:
        ref = _first_ref(probe, "bigInt")

        with pytest.raises(ValueError, match="too large for Qt"):
            probe._dispatch_guarded(
                "set_property", {"ref": ref, "property_name": "x", "value": 10**30}
            )

        with pytest.raises(ValueError, match="too large for Qt"):
            probe._dispatch_guarded("settings_write", {"key": "k", "value": [1, {"a": 10**30}]})
    finally:
        label.close()
        label.deleteLater()
        qapp.processEvents()
