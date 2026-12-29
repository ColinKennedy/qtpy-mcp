"""``qt_close`` ends an attached Nuke. It runs last (``zz``): the session's Nuke is gone after it.

The script is cleared first so Nuke has no unsaved-changes question to ask on the way out.
"""

from __future__ import annotations

import time

from tests.nuke.conftest import NukeApp
from tests.real.conftest import text_of


def test_qt_close_quits_an_attached_nuke(nuke: NukeApp) -> None:
    """Qt close quits an attached Nuke."""
    nuke.py_exec("nuke.scriptClear()")

    result = nuke.call("qt_close", timeout=40.0)

    assert not result.is_error, text_of(result)
    deadline = time.monotonic() + 40

    while nuke.alive() and time.monotonic() < deadline:
        time.sleep(0.5)

    assert not nuke.alive(), text_of(result)
