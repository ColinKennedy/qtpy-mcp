"""Shared helpers for the ``test_widgets_*`` Maya tests (not a test module)."""

from __future__ import annotations

import json
import re

from tests.maya.conftest import FIXTURES, MayaApp

SCRIPTS = FIXTURES / "scripts"


def build_windows(maya: MayaApp) -> None:
    """(Re)create the ``maya.cmds`` panel and the extra window with plain Qt widgets."""
    maya.run_script(SCRIPTS / "ui_window.py")
    maya.run_script(SCRIPTS / "widgets_extra.py")


def panel_state(maya: MayaApp) -> dict[str, object]:
    return dict(json.loads(maya.py("__import__('json').dumps(__import__('__main__').qtmcp_state)")))


def extra_state(maya: MayaApp) -> dict[str, object]:
    return dict(json.loads(maya.py("__import__('json').dumps(__import__('__main__').qtmcp_extra)")))


def cmds(maya: MayaApp, expression: str) -> str:
    """Evaluate ``maya.cmds.<expression>`` in Maya and return it as text."""
    return maya.py("__import__('maya.cmds', fromlist=['x'])." + expression)


def ref_in(maya: MayaApp, root_ref: str, **query: str) -> str:
    """Ref of the single widget ``qt_find_widget`` finds below ``root_ref``."""
    out = maya.text("qt_find_widget", root_ref=root_ref, visible_only=False, **query)
    match = re.search(r"\[ref=([^\]]+)\]", out)
    assert match, f"nothing found below {root_ref} for {query}: {out}"
    return match.group(1)


def object_ref(maya: MayaApp, root_ref: str, name: str) -> str:
    """Ref of a (non-widget) ``QObject`` named ``name`` in ``qt_object_tree`` of ``root_ref``."""
    out = maya.text("qt_object_tree", root_ref=root_ref, max_depth=6)
    match = re.search(rf'"{re.escape(name)}" \[ref=([^\]]+)\]', out)
    assert match, f"no object {name!r} in the tree: {out}"
    return match.group(1)
