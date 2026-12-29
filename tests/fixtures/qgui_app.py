"""A pure Qt Quick host: a ``QGuiApplication`` (no ``QApplication``) with the probe installed.

Run as ``python qgui_app.py [--widgets]``. It drives the probe in-process and prints one JSON
line with each call's outcome, so a test can assert on a real ``QGuiApplication`` host (the
pytest process owns a ``QApplication`` and Qt allows only one application object).
``--widgets`` uses ``QApplication`` instead, as a control.
"""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

from qtpy_mcp.probe import Probe, install
from qtpy_mcp.probe._qt import QtGui, native

log = logging.getLogger("qgui_app")
QML = Path(__file__).resolve().parent / "qml" / "qgui_main.qml"


def _call(probe: Probe, method: str, **params: object) -> dict[str, object]:
    """One probe call as ``{"ok": True, "result": ...}`` or ``{"ok": False, "error": ...}``."""
    try:
        result = probe._dispatch_guarded(method, params)
    except (AttributeError, KeyError, RuntimeError, TypeError, ValueError) as exc:
        log.warning("'%s' failed: '%s': '%s'", method, type(exc).__name__, exc)

        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    return {"ok": True, "result": result}


def _ref(reply: dict[str, object]) -> str:
    result = reply["result"]
    assert isinstance(result, dict)

    return str(result["widgets"][0]["ref"])


def _make_application(use_widgets: bool) -> QtGui.QGuiApplication:
    """Create the requested kind of application object."""
    if use_widgets:
        sys.argv.remove("--widgets")
        app = native("QtWidgets").QApplication(sys.argv)
    else:
        app = native("QtGui").QGuiApplication(sys.argv)

    return app


def _drive(app: QtGui.QGuiApplication, probe: Probe) -> dict[str, object]:
    """Call the probe tools against the scene and collect each outcome."""
    out: dict[str, object] = {"application": type(app).__name__}

    for method in ("instance_info", "list_windows", "snapshot", "active_popup", "screenshot"):
        out[method] = _call(probe, method)

    entry = _call(probe, "find_widget", object_name="entry")
    button = _call(probe, "find_widget", object_name="button")
    out["find_entry"] = entry
    out["find_button"] = button
    entry_ref = _ref(entry)
    out["type"] = _call(probe, "type_text", ref=entry_ref, text="MCP typed", clear_first=True)
    out["text_after_type"] = _call(probe, "get_text", ref=entry_ref)
    out["click"] = _call(probe, "click", ref=_ref(button))
    out["text_after_click"] = _call(probe, "get_text", ref=entry_ref)
    out["screenshot_ref"] = _call(probe, "screenshot", ref=entry_ref)

    return out


def main() -> None:
    """Drive the probe in a QGuiApplication host and print the outcomes."""
    use_widgets = "--widgets" in sys.argv

    app = _make_application(use_widgets)

    probe = install(name="qgui-fixture")
    engine = native("QtQml").QQmlApplicationEngine()
    engine.load(str(QML))

    for _ in range(20):
        app.processEvents()

    out = _drive(app, probe)
    print("QGUI_RESULT " + json.dumps(out, default=str), flush=True)


if __name__ == "__main__":
    main()
