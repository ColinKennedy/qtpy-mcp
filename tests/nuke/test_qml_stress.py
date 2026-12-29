"""Crash regressions: the animated stress scene driven inside a real Nuke.

Each test checks that the Nuke process is still alive afterwards. The scene
(``tests/fixtures/nuke/qml/stress_animated.qml``) never stands still: infinite animations, a
Canvas, particles, layer effects, a swapping Loader and churning Repeater/ListView models.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Iterator

import pytest

from tests.nuke.conftest import FIXTURES, NukeApp
from tests.real.conftest import png_of, text_of


class Stress:
    """The stress scene open in Nuke under one hosting kind."""

    def __init__(self, app: NukeApp, hosting: str) -> None:
        """Store the collaborators and initial state."""
        self.app = app
        self.hosting = hosting

    def ref(self, object_name: str) -> str:
        """Return the ref of the item with this object name."""
        out = self.app.text("qt_find_widget", visible_only=False, object_name=object_name)
        match = re.search(r"\[ref=([^\]]+)\]", out)
        assert match, f"no item named {object_name!r}: {out}"

        return match.group(1)


@pytest.fixture(scope="module", params=["container", "view", "widget"])
def stress(request: pytest.FixtureRequest, nuke: NukeApp, qml_imports: str) -> Iterator[Stress]:
    """Host the stress scene and yield a helper for driving it."""
    hosting: str = request.param
    nuke.run_script(
        FIXTURES / "scripts" / "stress_host.py",
        QML_FILE=(FIXTURES / "qml" / "stress_animated.qml").as_posix(),
        QML_IMPORTS=qml_imports,
        HOSTING=hosting,
        TAG=hosting,
    )
    deadline = time.monotonic() + 60

    while time.monotonic() < deadline:
        found = nuke.call("qt_find_widget", object_name="stressRoot", visible_only=False)

        if not found.is_error and "Found" in text_of(found):
            break

        time.sleep(1)
    else:
        pytest.fail(f"the stress scene never appeared ({hosting})")

    yield Stress(nuke, hosting)
    nuke.py_exec(
        "import __main__; "
        f"[w.close() for w in __main__.stress_hosts.pop({hosting!r}, []) if hasattr(w, 'close')]"
    )


@pytest.mark.parametrize(
    ("opener", "visibility"),
    [("popupButton", "popupVisible"), ("menuButton", "menuVisible"), ("combo", "comboVisible")],
)
def test_screenshot_after_a_popup_does_not_crash_nuke(
    stress: Stress, opener: str, visibility: str
) -> None:
    """QQuickWindow.grabWindow() on a window-container view crashed Nuke after any popup."""
    root = stress.ref("stressRoot")
    landmark = stress.ref("captureLandmark")
    tick = json.loads(stress.app.text("qt_qml_property", ref=root, action="get", name="tick"))

    for _ in range(4):
        _wait_for_visibility(stress, root, visibility, False)
        click = stress.app.call("qt_click", ref=stress.ref(opener))
        assert not click.is_error, text_of(click)
        _wait_for_visibility(stress, root, visibility, True)
        dismissed = stress.app.call("qt_invoke_slot", ref=root, method_name="dismissPopups")
        assert not dismissed.is_error, text_of(dismissed)
        _wait_for_visibility(stress, root, visibility, False)

        for annotate in (True, False):
            for ref, full_window in ((root, True), (landmark, False)):
                capture = stress.app.call(
                    "qt_screenshot", ref=ref, full_window=full_window, annotate=annotate
                )
                assert not capture.is_error, text_of(capture)
                image = png_of(capture).convert("RGB")
                assert image.width >= (100 if full_window else 32)
                assert image.height >= (100 if full_window else 32)
                colors = image.getcolors(maxcolors=image.width * image.height)
                assert colors is not None
                assert any(count >= 64 and rgb == (237, 18, 122) for count, rgb in colors), (
                    stress.hosting,
                    full_window,
                    annotate,
                    image.size,
                    sorted(colors, reverse=True)[:8],
                )

    assert stress.app.alive()
    current = json.loads(stress.app.text("qt_qml_property", ref=root, action="get", name="tick"))
    assert current["value"] > tick["value"]


def _wait_for_visibility(stress: Stress, ref: str, name: str, visible: bool) -> None:
    result = stress.app.call(
        "qt_wait_for",
        condition="property_equals",
        ref=ref,
        property_name=name,
        value=visible,
        timeout_ms=4000,
    )
    assert not result.is_error, text_of(result)
