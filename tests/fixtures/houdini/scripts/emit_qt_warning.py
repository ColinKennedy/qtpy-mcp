"""Run inside Houdini: log one Qt warning so the message collector has something to report."""

from PySide2 import QtCore

QtCore.qWarning("qtpy-mcp-test-marker")
