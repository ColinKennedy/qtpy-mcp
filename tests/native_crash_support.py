"""Run a crash regression in a fresh interpreter and preserve failure evidence."""

from __future__ import annotations

import json
import logging
import os
import platform
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

logger = logging.getLogger(__name__)

_BOOTSTRAP = """
import faulthandler, json, os, runpy, sys
faulthandler.enable()
faulthandler.dump_traceback_later(float(os.environ["QTPY_MCP_TEST_STACK_AFTER"]))
sys.argv = sys.argv[1:]
sys.path.insert(0, os.path.dirname(os.path.abspath(sys.argv[0])))
print("QTPY_MCP_PHASE " + json.dumps({"phase": "script_started", "pid": os.getpid()}),
      file=sys.stderr, flush=True)
runpy.run_path(sys.argv[0], run_name="__main__")
modules = {}
for name in ("PySide6", "PySide6.QtCore", "shiboken6", "PySide2", "PySide2.QtCore",
             "shiboken2", "PyQt6", "PyQt6.QtCore", "PyQt5", "PyQt5.QtCore"):
    module = sys.modules.get(name)
    if module is None:
        continue
    info = {}
    if hasattr(module, "__file__"):
        info["path"] = module.__file__
    if hasattr(module, "__version__"):
        info["version"] = module.__version__
    if hasattr(module, "qVersion"):
        info["qt_version"] = module.qVersion()
    modules[name] = info
print("QTPY_MCP_PHASE " + json.dumps({"phase": "script_returned", "modules": modules}),
      file=sys.stderr, flush=True)
"""


def _text(output: str | bytes | None) -> str:
    if isinstance(output, bytes):
        return output.decode("utf-8", errors="replace")

    return output or ""


def _save_output(directory: Path, stdout: str | bytes | None, stderr: str | bytes | None) -> None:
    (directory / "stdout.txt").write_text(_text(stdout), encoding="utf-8")
    (directory / "stderr.txt").write_text(_text(stderr), encoding="utf-8")


def _assert_no_native_crash(diagnostics: str, require_return: bool, stderr: str) -> None:
    """Assert the case shows no fatal error and, if required, that the script returned."""
    assert "fatal python error" not in stderr, diagnostics
    assert "windows fatal exception" not in stderr, diagnostics

    if require_return:
        assert '"phase": "script_returned"' in stderr, diagnostics


def run_native_case(
    script: Path,
    *args: str,
    timeout: float = 100,
    artifact_root: Path | None = None,
    require_return: bool = False,
) -> subprocess.CompletedProcess[str]:
    """Run a native test script in a subprocess and return its result."""
    env = dict(os.environ)
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    env.setdefault("QT_QUICK_BACKEND", "software")
    # Request Python stacks before subprocess.run enforces its hard deadline.
    env["QTPY_MCP_TEST_STACK_AFTER"] = str(timeout * 0.85)

    if artifact_root is None and (configured_root := env.get("QTPY_MCP_NATIVE_ARTIFACTS")):
        artifact_root = Path(configured_root)

    if artifact_root is not None:
        artifact_root.mkdir(parents=True, exist_ok=True)

    directory = Path(tempfile.mkdtemp(prefix=f"qtpy-mcp-{script.stem}-", dir=artifact_root))
    command = [sys.executable, "-X", "faulthandler", "-c", _BOOTSTRAP, str(script), *args]
    manifest: dict[str, object] = {
        "script": str(script.resolve()),
        "args": list(args),
        "python": sys.version,
        "executable": sys.executable,
        "platform": platform.platform(),
        "timeout_seconds": timeout,
        "environment": {
            name: env[name]
            for name in (
                "QT_PREFERRED_BINDING",
                "QT_QPA_PLATFORM",
                "QT_QUICK_BACKEND",
                "QSG_RENDER_LOOP",
                "QT_QUICK_CONTROLS_STYLE",
            )
            if name in env
        },
    }
    (directory / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    started = time.monotonic()

    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=timeout, env=env, check=False
        )
    except subprocess.TimeoutExpired as exc:
        _save_output(directory, exc.stdout, exc.stderr)
        (directory / "result.json").write_text(
            json.dumps({"status": "timeout", "elapsed_seconds": time.monotonic() - started}),
            encoding="utf-8",
        )
        logger.error("Native regression %r timed out after %ss", command, timeout)
        pytest.fail(
            f"{command!r} timed out after {timeout}s\n"
            f"stdout:\n{exc.stdout!r}\nstderr:\n{exc.stderr!r}\nArtifacts: {directory}",
            pytrace=False,
        )

    _save_output(directory, result.stdout, result.stderr)
    (directory / "result.json").write_text(
        json.dumps(
            {"returncode": result.returncode, "elapsed_seconds": time.monotonic() - started}
        ),
        encoding="utf-8",
    )
    diagnostics = (
        f"{command!r} exited with {result.returncode:#x}\n"
        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}\nArtifacts: {directory}"
    )
    assert result.returncode == 0, diagnostics
    stderr = result.stderr.lower()
    _assert_no_native_crash(diagnostics, require_return, stderr)

    logger.debug("Native regression completed; artifacts retained at %s", directory)

    return result
