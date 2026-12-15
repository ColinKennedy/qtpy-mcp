"""Fixtures for the QML-in-Maya suite: the two demos, each hosted three ways.

The hostings are a ``QQuickWidget`` inside a ``workspaceControl``, a ``QQuickWidget`` in a
floating window and a ``QQuickView`` window. Everything is checked by values (properties,
labels, ``maya.cmds`` state) and, where it matters, by pixels.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Iterator
from typing import TYPE_CHECKING, Any

import pytest

from tests.real.conftest import text_of

if TYPE_CHECKING:
    from tests.maya.conftest import MayaApp

FIXTURES_QML = "qml"

# Every demo runs under the three ways a Maya tool opens QML.
VARIANTS = [
    ("demo_controls", "workspace"),
    ("demo_controls", "widget"),
    ("demo_controls", "view"),
    ("demo_plain", "workspace"),
    ("demo_plain", "widget"),
    ("demo_plain", "view"),
]
# Transforms that exist in the demo scene: the cube the slider drives. Cameras are filtered.
SCENE_NODES = ("qmlCube",)
CUBE = "qmlCube"
DEFAULT_CAMERAS = ("persp", "top", "front", "side")


def exact_refs(listing: str, object_name: str) -> list[str]:
    """Refs in a ``qt_find_widget`` listing whose objectName is exactly ``object_name``.

    The tool matches substrings, and Maya has widgets such as ``characterNameField`` that a
    search for ``nameField`` also finds.
    """
    pattern = re.compile(r'"' + re.escape(object_name) + r'" \[ref=([^\]]+)\]')
    return [m.group(1) for m in pattern.finditer(listing)]


class QmlDemo:
    """The QML demo open in Maya, addressed by QML ``objectName``."""

    def __init__(self, app: MayaApp, qml: str, hosting: str) -> None:
        self.app = app
        self.qml = qml
        self.hosting = hosting

    @property
    def is_controls(self) -> bool:
        return self.qml == "demo_controls"

    def ref(self, object_name: str, wait_seconds: float = 3.0) -> str:
        """Ref of a QML item; QML creates items asynchronously (popups, delegates), so retry."""
        deadline = time.monotonic() + wait_seconds
        while True:
            out = self.app.text("qt_find_widget", visible_only=False, object_name=object_name)
            refs = exact_refs(out, object_name)
            if refs:
                return refs[0]
            if time.monotonic() >= deadline:
                pytest.fail(
                    f"no QML item named {object_name!r} in {self.qml} ({self.hosting}): {out}"
                )
            time.sleep(0.2)

    def has(self, object_name: str) -> bool:
        """Whether an item with this objectName exists right now (no waiting)."""
        result = self.app.call("qt_find_widget", visible_only=False, object_name=object_name)
        return not result.is_error and bool(exact_refs(text_of(result), object_name))

    def call(self, tool: str, **args: Any) -> Any:
        return self.app.call(tool, **args)

    def text(self, tool: str, **args: Any) -> str:
        return self.app.text(tool, **args)

    def label(self, object_name: str) -> str:
        """The text of a QML label or field, read through ``qt_get_text``."""
        out = self.app.text("qt_get_text", ref=self.ref(object_name))
        return out.split("\n", 2)[-1].strip()

    def show_page(self, tab_name: str) -> None:
        """Click a tab and wait until its page is the current one."""
        index = {"tabControls": 0, "tabNodes": 1, "tabLog": 2}[tab_name]
        self.app.text("qt_click", ref=self.ref(tab_name))
        if self.is_controls:
            self.app.text(
                "qt_expect", ref=self.ref(tab_name), kind="property",
                property_name="checked", expected=True, timeout_ms=3000,
            )  # fmt: skip
        else:
            self.app.text(
                "qt_expect", ref=self.ref("tabs"), kind="property",
                property_name="currentIndex", expected=index, timeout_ms=3000,
            )  # fmt: skip

    # --- the Maya side ---------------------------------------------------------------------
    def amount(self) -> float:
        return float(self.app.py(f"__import__('maya.cmds').cmds.getAttr('{CUBE}.translateX')"))

    def set_amount(self, value: float) -> None:
        self.app.py_exec(f"import maya.cmds as c; c.setAttr('{CUBE}.translateX', {value})")

    def scene_nodes(self) -> list[str]:
        out = self.app.py("__import__('maya.cmds').cmds.ls(assemblies=True)")
        return re.findall(r"'([^']+)'", out)

    def make_node(self, name: str) -> None:
        self.app.py_exec(f"import maya.cmds as c; c.createNode('transform', name={name!r})")


def qt_binding_version(app: MayaApp) -> str:
    return app.py("__import__('PySide6').__version__")


@pytest.fixture(scope="session")
def qml_imports(maya: MayaApp) -> str:
    """Extra QML import path for the host script: empty, Maya's bundled modules are found."""
    return ""


HOSTINGS = ("workspace", "widget", "view")


def _demo_is_open(app: MayaApp) -> bool:
    found = app.call("qt_find_widget", object_name="demoRoot", visible_only=False)
    return not found.is_error and bool(exact_refs(text_of(found), "demoRoot"))


def open_qml(app: MayaApp, qml: str, hosting: str, imports: str = "") -> QmlDemo:
    """Open ``tests/fixtures/maya/qml/<qml>.qml`` in Maya the given way and wait for it."""
    from tests.maya.conftest import FIXTURES

    file = (FIXTURES / FIXTURES_QML / f"{qml}.qml").as_posix()
    app.run_script(
        FIXTURES / "scripts" / "qml_host.py",
        QML_FILE=file,
        QML_IMPORTS=imports,
        HOSTING=hosting,
    )
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if _demo_is_open(app):
            return QmlDemo(app, qml, hosting)
        time.sleep(1)
    pytest.fail(f"the {qml} demo never appeared ({hosting})")


def close_qml(app: MayaApp, hosting: str) -> None:
    """Close the QML window opened by :func:`open_qml` and wait until it is really gone."""
    from tests.maya.conftest import FIXTURES

    app.run_script(FIXTURES / "scripts" / "close_qml_demo.py", HOSTING=hosting)
    # The next module opens its own copy: a lookup must not see two while this one dies.
    gone = time.monotonic() + 15
    while time.monotonic() < gone:
        if not _demo_is_open(app):
            return
        time.sleep(0.3)


@pytest.fixture(
    scope="module", params=VARIANTS, ids=lambda v: f"{v[0].removeprefix('demo_')}-{v[1]}"
)
def qml_demo(request: pytest.FixtureRequest, maya: MayaApp, qml_imports: str) -> Iterator[QmlDemo]:
    """The QML demo opened inside Maya from outside: no start-up script, no module."""
    qml, hosting = request.param
    wanted = getattr(request.module, "VARIANTS", None)
    if wanted is not None and request.param not in wanted:
        pytest.skip(f"{qml}/{hosting} is not covered by this module")
    yield open_qml(maya, qml, hosting, qml_imports)
    close_qml(maya, hosting)


@pytest.fixture
def demo(qml_demo: QmlDemo) -> QmlDemo:
    """The QML demo in a known state: first page, no popup, empty name, amount 0."""
    app = qml_demo.app
    app.text("qt_invoke_slot", ref=qml_demo.ref("demoRoot"), method_name="closeAllPopups")
    qml_demo.show_page("tabControls")
    app.text("qt_set_property", ref=qml_demo.ref("nameField"), property_name="text", value="")
    app.text(
        "qt_set_property", ref=qml_demo.ref("enabledCheck"), property_name="checked", value=True
    )
    app.py_exec(
        "import maya.cmds as c\n"
        f"keep = {tuple(SCENE_NODES) + DEFAULT_CAMERAS!r}\n"
        "for n in c.ls(assemblies=True):\n"
        "    if n not in keep and c.objExists(n):\n"
        "        c.delete(n)\n"
        f"c.setAttr('{CUBE}.translateX', 0)\n"
    )
    deadline = time.monotonic() + 5
    while qml_demo.label("amountLabel") != "0" and time.monotonic() < deadline:
        time.sleep(0.2)
    return qml_demo


def json_of(text: str) -> object:
    return json.loads(text)
