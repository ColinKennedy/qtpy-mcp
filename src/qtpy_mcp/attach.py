"""Retroactive qtpy-mcp probe installation through Frida."""

from __future__ import annotations

import importlib.util
import json
import logging
import queue
import shutil
import tempfile
import textwrap
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

from qtpy_mcp import audit

logger = logging.getLogger(__name__)


class AttachError(RuntimeError):
    """The target could not be instrumented safely."""


@dataclass(frozen=True)
class AttachResult:
    """Outcome reported by the bootstrap running in the target process."""

    pid: int
    message: str


def _default_package_root() -> Path:
    """Directory that must be importable by the target process."""
    return Path(__file__).resolve().parent.parent


def _find_qt_py_file() -> Path | None:
    """The ``Qt.py`` file this server's environment has, or ``None`` (extra not installed)."""
    try:
        spec = importlib.util.find_spec("Qt")
    except (ImportError, ValueError) as exc:
        logger.debug("could not look for a Qt.py to offer the target: '%s'", exc)

        return None

    origin = getattr(spec, "origin", None)

    if origin is None or Path(origin).name != "Qt.py":
        logger.debug("no Qt.py to offer the target (found %r)", origin)

        return None

    return Path(origin)


def _stage_qt_py(directory: Path) -> Path | None:
    """Copy the server's ``Qt.py`` alone into ``directory``; ``None`` when there is none.

    A host without Qt.py (Nuke ships none) can then import it from a folder that holds nothing
    else, so no other package of the server's environment becomes importable in the target.
    """
    source = _find_qt_py_file()

    if source is None:
        return None

    directory.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, directory / "Qt.py")

    return directory


def _bootstrap_body(name: str | None, package_root: Path, qt_py_dir: Path | None) -> str:
    """Build the unwrapped bootstrap script that installs the probe in the target."""
    root = str(package_root.resolve())
    qt_py = str(qt_py_dir.resolve()) if qt_py_dir is not None else None

    return textwrap.dedent(
        f"""
        import sys
        _qtpy_mcp_root = {root!r}
        if _qtpy_mcp_root not in sys.path:
            sys.path.insert(0, _qtpy_mcp_root)
        _qtpy_mcp_qt_py = {qt_py!r}
        if _qtpy_mcp_qt_py is not None:
            import importlib as _qtpy_mcp_importlib
            _qtpy_mcp_have_qt_py = False
            for _qtpy_mcp_name in ("Qt", "hutil.Qt"):
                try:
                    _qtpy_mcp_mod = _qtpy_mcp_importlib.import_module(_qtpy_mcp_name)
                except ImportError:
                    continue
                if hasattr(_qtpy_mcp_mod, "__binding__") and hasattr(_qtpy_mcp_mod, "QtCore"):
                    _qtpy_mcp_have_qt_py = True
                    break
            if not _qtpy_mcp_have_qt_py:
                sys.modules.pop("Qt", None)  # drop a namespace package that shadows Qt.py
                if _qtpy_mcp_qt_py not in sys.path:
                    sys.path.append(_qtpy_mcp_qt_py)
                _qtpy_mcp_importlib.invalidate_caches()
        from qtpy_mcp.probe import install as _qtpy_mcp_install
        from qtpy_mcp.probe._qt import QtCore as _qtpy_mcp_core, QtWidgets as _qtpy_mcp_widgets
        from qtpy_mcp.probe._qt import scoped as _qtpy_mcp_scoped
        def _qtpy_mcp_install_on_app_thread():
            _qtpy_mcp_app = _qtpy_mcp_widgets.QApplication.instance()
            if _qtpy_mcp_app is None:
                raise RuntimeError("target has no QApplication")
            try:
                _probe = _qtpy_mcp_install(name={name!r})
                if _probe is None:
                    raise RuntimeError("qtpy-mcp probe did not start")
            except BaseException:
                _qtpy_mcp_report()
                raise
        try:
            import bpy as _qtpy_mcp_bpy
        except ImportError:
            _qtpy_mcp_bpy = None
        if _qtpy_mcp_bpy is not None:
            # Blender has no native Qt event loop. Its timer executes on Blender's
            # main thread, which is the safe place to create and pump one for
            # Qt-based add-ons.
            def _qtpy_mcp_blender_install():
                global _qtpy_mcp_blender_app
                _qtpy_mcp_blender_app = _qtpy_mcp_widgets.QApplication.instance()
                if _qtpy_mcp_blender_app is None:
                    _qtpy_mcp_blender_app = _qtpy_mcp_widgets.QApplication(sys.argv[:1])
                _qtpy_mcp_install_on_app_thread()
                def _qtpy_mcp_blender_pump():
                    _qtpy_mcp_blender_app.processEvents()
                    return 0.01
                _qtpy_mcp_bpy.app.timers.register(_qtpy_mcp_blender_pump, persistent=True)
            _qtpy_mcp_bpy.app.timers.register(_qtpy_mcp_blender_install, first_interval=0.0)
        else:
            _qtpy_mcp_app = _qtpy_mcp_widgets.QApplication.instance()
            if _qtpy_mcp_app is None:
                raise RuntimeError("target has no QApplication")
            # Run the install on the application thread. QTimer.singleShot(0, app, callable)
            # is not accepted by PySide2, so post a queued call to an object that lives there.
            class _QtpyMcpRunner(_qtpy_mcp_core.QObject):
                @_qtpy_mcp_core.Slot()
                def run(self):
                    try:
                        _qtpy_mcp_install_on_app_thread()
                    finally:
                        # Delete it on its own thread. Dropping the Python reference later (a
                        # second attach rebinds the name) would destroy it from the wrong one.
                        self.deleteLater()
            _qtpy_mcp_runner = _QtpyMcpRunner()
            _qtpy_mcp_runner.moveToThread(_qtpy_mcp_app.thread())
            _qtpy_mcp_queued = _qtpy_mcp_scoped(_qtpy_mcp_core.Qt).ConnectionType.QueuedConnection
            _qtpy_mcp_core.QMetaObject.invokeMethod(_qtpy_mcp_runner, "run", _qtpy_mcp_queued)
        """
    ).strip()


def _bootstrap_source(
    package_root: Path,
    name: str | None = None,
    error_path: Path | None = None,
    qt_py_dir: Path | None = None,
) -> str:
    """Build the Python source run inside the target interpreter.

    The target usually has no console, so with ``error_path`` any exception raised by the
    bootstrap, or later by the queued probe installation, is written there as a traceback.

    ``qt_py_dir`` holds a ``Qt.py`` to use when the target has no working one of its own: it is
    added to the end of ``sys.path`` (in memory only) after a check that ``import Qt`` and
    Houdini's ``hutil.Qt`` both fail to give a real Qt.py. A host's own Qt.py always wins.
    """
    body = _bootstrap_body(name, package_root, qt_py_dir)

    return _with_error_report(body, error_path)


def _with_error_report(body: str, error_path: Path | None) -> str:
    """Wrap ``body`` so a failure is written to ``error_path`` before it propagates."""
    if not error_path:
        write = "    pass"
    else:
        write = (
            f"    with open({str(error_path)!r}, 'a', encoding='utf-8') as _f:\n"
            "        _f.write(_qtpy_mcp_tb.format_exc())"
        )

    return (
        "import traceback as _qtpy_mcp_tb\n"
        "def _qtpy_mcp_report():\n"
        f"{write}\n"
        "try:\n"
        f"{textwrap.indent(body, '    ')}\n"
        "except BaseException:\n"
        "    _qtpy_mcp_report()\n"
        "    raise"
    )


def _agent_source(bootstrap: str) -> str:
    encoded = json.dumps(bootstrap)

    return f"""
'use strict';
const source = {encoded};
function pythonExport(name) {{
  const global = Module.findGlobalExportByName(name);
  if (global !== null) return global;
  for (const module of Process.enumerateModules()) {{
    if (/python/i.test(module.name)) {{
      let address = null;
      try {{ address = module.getExportByName(name); }} catch (_) {{}}
      if (address === null) {{
        address = module.enumerateExports().find(e => e.name === name)?.address || null;
      }}
      if (address !== null) return address;
    }}
  }}
  return null;
}}
const ensure = pythonExport('PyGILState_Ensure');
const release = pythonExport('PyGILState_Release');
const run = pythonExport('PyRun_SimpleStringFlags');
if (ensure === null || release === null || run === null) {{
  send({{kind: 'error', message: 'Target does not expose the required CPython C API'}});
}} else {{
  const PyGILState_Ensure = new NativeFunction(ensure, 'int', []);
  const PyGILState_Release = new NativeFunction(release, 'void', ['int']);
  const PyRun_SimpleStringFlags = new NativeFunction(run, 'int', ['pointer', 'pointer']);
  const state = PyGILState_Ensure();
  try {{
    const result = PyRun_SimpleStringFlags(Memory.allocUtf8String(source), NULL);
    send(result === 0
      ? {{kind: 'ok', message: 'Probe installation queued on QApplication thread'}}
      : {{kind: 'error', message: 'Python bootstrap raised an exception (see target stderr)'}});
  }} finally {{ PyGILState_Release(state); }}
}}
"""


def _with_target_traceback(message: str, error_path: Path) -> str:
    """Append the traceback the bootstrap wrote inside the target, when there is one."""
    try:
        detail = error_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return message

    return f"{message}\n--- traceback from the target ---\n{detail}"


def _import_frida() -> ModuleType:
    """Import Frida, which only attaching needs."""
    try:
        # NOTE: optional dependency; the surrounding code handles it being absent.
        import frida
    except ImportError as exc:
        raise AttachError('Frida support is not installed; install "qtpy-mcp[frida]"') from exc

    return frida


def attach(
    pid: int, *, package_root: Path | None = None, name: str | None = None, timeout: float = 10
) -> AttachResult:
    """Queue probe installation in an already-running local CPython Qt process."""
    if pid <= 0:
        raise AttachError("pid must be a positive integer")

    frida = _import_frida()
    events: queue.Queue[dict[str, str]] = queue.Queue()

    def on_message(message: Mapping[str, object], _data: bytes | None) -> None:
        if message.get("type") == "send":
            payload = message.get("payload")

            if isinstance(payload, dict) and isinstance(payload.get("kind"), str):
                events.put({"kind": payload["kind"], "message": str(payload.get("message", ""))})
        elif message.get("type") == "error":
            detail = message.get("stack", "Frida agent failed")
            events.put({"kind": "error", "message": str(detail)})

    try:
        session = frida.attach(pid)
    except Exception as exc:
        raise AttachError(f"Could not attach to pid {pid}: {exc}") from exc

    report_dir = Path(tempfile.mkdtemp(prefix="qtpy-mcp-attach-"))
    error_path = report_dir / "error.txt"

    try:
        qt_py_dir = _stage_qt_py(report_dir / "qt_py")
        bootstrap = _bootstrap_source(
            package_root or _default_package_root(), name, error_path, qt_py_dir
        )
        script = session.create_script(_agent_source(bootstrap))
        script.on("message", on_message)
        script.load()

        try:
            event = events.get(timeout=timeout)
        except queue.Empty as exc:
            raise AttachError(
                f"Timed out waiting for pid {pid} to accept the probe bootstrap"
            ) from exc

        if event["kind"] != "ok":
            raise AttachError(_with_target_traceback(event["message"], error_path))

        audit.record("attach", target_pid=pid, outcome="ok")

        return AttachResult(pid=pid, message=event["message"])
    finally:
        session.detach()
        shutil.rmtree(report_dir, ignore_errors=True)
