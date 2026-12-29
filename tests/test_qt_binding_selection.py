"""Qt binding selection prefers the binding the host already loaded.

A Houdini 20.5 session (PySide2) crashed in ``Qt6Core.dll`` when a user-site Qt.py picked
PySide6 and loaded a second Qt major version into the process. Selection happens at import
time, so each case runs in a fresh subprocess with ``sys.modules`` stubs standing in for the
host's already-imported binding, and a fake ``Qt.py`` that behaves like the real one: it uses
``QT_PREFERRED_BINDING`` if set and otherwise picks PySide6 (which is "also importable").
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

SRC = str(Path(__file__).resolve().parent.parent / "src")

FAKE_QT_PY = """
import os
from types import ModuleType

__binding__ = os.environ.get("QT_PREFERRED_BINDING") or "PySide6"
__version__ = "2.0.7"


class _Base:
    def __call__(self, *args, **kwargs):
        return self

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return self


class _Meta(type):
    def __getattr__(cls, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return _Meta(name, (_Base,), {})


class _Anything(ModuleType):
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return _Meta(name, (_Base,), {})


QtCore = _Anything("Qt.QtCore")
QtGui = _Anything("Qt.QtGui")
QtNetwork = _Anything("Qt.QtNetwork")
QtWidgets = _Anything("Qt.QtWidgets")
"""

CHILD = """
import sys
from types import ModuleType
sys.path.insert(0, sys.argv[1])
sys.path.insert(0, sys.argv[2])
for binding in sys.argv[3].split(","):
    if binding:
        sys.modules[binding + ".QtCore"] = ModuleType(binding + ".QtCore")


# Last-resort finder so the chosen binding imports even where it is not installed.
class _StubFinder:

    ROOTS = {"PySide2", "PySide6", "PyQt5", "PyQt6"}

    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] not in self.ROOTS:
            return None
        import importlib.machinery
        return importlib.machinery.ModuleSpec(name, self, is_package="." not in name)

    def create_module(self, spec):
        module = ModuleType(spec.name)
        if "." not in spec.name:
            module.__path__ = []
        return module

    def exec_module(self, module):
        pass


sys.meta_path.append(_StubFinder())
from qtpy_mcp.probe._qt import QT_BINDING
print(QT_BINDING)
"""


def _selected(tmp_path: Path, loaded: str, preferred: str | None = None) -> str:
    fake_dir = tmp_path / "fake"
    fake_dir.mkdir(exist_ok=True)
    (fake_dir / "Qt.py").write_text(FAKE_QT_PY, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "QT_PREFERRED_BINDING"}

    # An empty string is a value of its own here, not the same as None.
    if preferred is not None:  # colint: ignore[API-006]
        env["QT_PREFERRED_BINDING"] = preferred

    result = subprocess.run(
        [sys.executable, "-c", CHILD, str(fake_dir), SRC, loaded],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert 0 == result.returncode, result.stderr

    return result.stdout.strip().splitlines()[-1]


def test_nothing_loaded_is_unchanged(tmp_path: Path) -> None:
    """Nothing loaded is unchanged."""
    assert "PySide6" == _selected(tmp_path, "")


def test_host_pyside2_beats_importable_pyside6(tmp_path: Path) -> None:
    """Host PySide2 beats importable pyside6."""
    assert "PySide2" == _selected(tmp_path, "PySide2")


def test_host_pyside6_is_kept(tmp_path: Path) -> None:
    """Host pyside6 is kept."""
    assert "PySide6" == _selected(tmp_path, "PySide6")


def test_host_pyqt5_wins(tmp_path: Path) -> None:
    """Host pyqt5 wins."""
    assert "PyQt5" == _selected(tmp_path, "PyQt5")


def test_explicit_preference_overrides_loaded_binding(tmp_path: Path) -> None:
    """Explicit preference overrides loaded binding."""
    assert "PySide6" == _selected(tmp_path, "PySide2", preferred="PySide6")
