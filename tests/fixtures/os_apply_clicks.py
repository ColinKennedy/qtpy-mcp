"""Standalone QTMCP-001 check: repeated OS-level clicks on a dialog's Apply button.

Run ``python os_apply_clicks.py [clicks]`` on a real (or virtual) display. Prints one JSON line
``{"clicks": N, "applied": M}``; every click must register, so ``applied == clicks``. Not
collected by pytest.
"""

from __future__ import annotations

import json
import sys
import time

from qtpy_mcp.probe._qt import QtWidgets
from qtpy_mcp.probe.inputs import InputController
from qtpy_mcp.probe.ref_registry import RefRegistry


def _pump(app: QtWidgets.QApplication, seconds: float) -> None:
    end = time.monotonic() + seconds

    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.005)


def main(clicks: int) -> None:
    """Click a dialog button with real OS input and report the result."""
    app = QtWidgets.QApplication(sys.argv)
    dialog = QtWidgets.QDialog()
    layout = QtWidgets.QVBoxLayout(dialog)
    layout.addWidget(QtWidgets.QLineEdit())
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    apply_button = QtWidgets.QPushButton("Apply")
    layout.addWidget(apply_button)
    applied = {"count": 0}

    def on_apply() -> None:
        applied["count"] += 1

    apply_button.clicked.connect(on_apply)
    dialog.move(40, 40)
    dialog.show()
    _pump(app, 0.5)

    registry = RefRegistry()
    inputs = InputController(registry)
    ref = str(registry.register(apply_button))

    for _ in range(clicks):
        inputs.mouse.mouse(ref, input_mode="os")
        _pump(app, 0.05)

    _pump(app, 0.3)
    print(json.dumps({"clicks": clicks, "applied": applied["count"]}), flush=True)
    dialog.close()


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 20)
