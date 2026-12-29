"""Standalone: run one probe call, then let the interpreter exit normally.

Run ``python exit_clean.py <scenario>``. The exit code is the verdict: PySide2 5.15 used to
access-violate in garbage collection at exit after ``describe_layout`` (its focus-chain walk
made C++ the owner of a Python-created window) and while diffing images (a ``QImage`` over a
freed temporary buffer). Not collected by pytest.
"""

from __future__ import annotations

import faulthandler
import os
import sys

from qtpy_mcp.probe._qt import QtGui, QtWidgets
from qtpy_mcp.probe._qt_image import decode_png, diff_images, encode_png
from qtpy_mcp.probe.accessibility import AccessibilityAuditor
from qtpy_mcp.probe.finder import SemanticFinder
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.spatial import SpatialInspector

DIFF_ROUNDS = 30


def _window() -> QtWidgets.QWidget:
    """A parentless, Python-owned window: the case whose ownership the bug flipped."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    window = QtWidgets.QWidget()
    layout = QtWidgets.QVBoxLayout(window)

    for index in range(3):
        layout.addWidget(QtWidgets.QLabel(f"label {index}"))
        layout.addWidget(QtWidgets.QPushButton(f"button {index}"))

    window.show()
    QtWidgets.QApplication.processEvents()

    return window


def _diff() -> None:
    first = QtGui.QImage(40, 30, QtGui.QImage.Format.Format_RGB32)
    first.fill(0xFF102030)
    second = first.copy()
    second.fill(0xFF304050)

    for _ in range(DIFF_ROUNDS):
        result = diff_images(
            decode_png(encode_png(first)),
            decode_png(encode_png(second)),
            tolerance=0.0,
            pixel_threshold=0,
            ignore_regions=None,
        )
        assert result["diff_pixel_count"] == 40 * 30


def _run_scenario(scenario: str, registry: RefRegistry) -> None:
    """Run the named probe operation, dropping its window afterwards."""
    if scenario == "describe_layout":
        window = _window()
        reply = SpatialInspector(registry, SemanticFinder(registry)).describe_layout()
        assert 3 == len(reply["tab_order"]), reply
        del window
    elif scenario == "accessibility_audit":
        window = _window()
        AccessibilityAuditor(registry).audit()
        del window
    elif scenario == "diff_images":
        _diff()
    else:
        raise SystemExit(f"unknown scenario {scenario!r}")


def main(scenario: str) -> None:
    """Run one probe operation and return, so the test can check for a clean exit."""
    faulthandler.enable()

    if stack_after := os.environ.get("QTPY_MCP_TEST_STACK_AFTER"):
        faulthandler.dump_traceback_later(float(stack_after))

    app = QtWidgets.QApplication(sys.argv)
    registry = RefRegistry()

    _run_scenario(scenario, registry)

    app.processEvents()
    print("done", flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
