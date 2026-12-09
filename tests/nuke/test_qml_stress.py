"""Crash regressions: the animated stress scene driven inside a real Nuke.

Each test checks that the Nuke process is still alive afterwards. The scene
(``tests/fixtures/nuke/qml/stress_animated.qml``) never stands still: infinite animations, a
Canvas, particles, layer effects, a swapping Loader and churning Repeater/ListView models.
"""

from __future__ import annotations

import re
import time
from collections.abc import Iterator

import pytest

from tests.nuke.conftest import FIXTURES, NukeApp
from tests.real.conftest import text_of


class Stress:
    """The stress scene open in Nuke under one hosting kind."""

    def __init__(self, app: NukeApp, hosting: str) -> None:
        self.app = app
        self.hosting = hosting

    def ref(self, object_name: str) -> str:
        out = self.app.text("qt_find_widget", visible_only=False, object_name=object_name)
        match = re.search(r"\[ref=([^\]]+)\]", out)
        assert match, f"no item named {object_name!r}: {out}"
        return match.group(1)


@pytest.fixture(scope="module", params=["container", "view", "widget"])
def stress(request: pytest.FixtureRequest, nuke: NukeApp, qml_imports: str) -> Iterator[Stress]:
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


@pytest.mark.parametrize("opener", ["popupButton", "menuButton", "combo"])
def test_screenshot_after_a_popup_does_not_crash_nuke(stress: Stress, opener: str) -> None:
    """QQuickWindow.grabWindow() on a window-container view crashed Nuke after any popup."""
    root = stress.ref("stressRoot")
    for _ in range(4):
        stress.app.call("qt_click", ref=stress.ref(opener))
        stress.app.call("qt_keys", keys="Escape")
        stress.app.call("qt_screenshot", ref=root, full_window=True, annotate=True)
        stress.app.call("qt_screenshot", ref=root, full_window=True)

    assert stress.app.alive()
