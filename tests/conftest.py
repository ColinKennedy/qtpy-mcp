"""Shared pytest fixtures for qtpy-mcp tests."""

from __future__ import annotations

import os
import socket
import sys

import pytest

from qtpy_mcp.server import capabilities

# Probes require a token; the raw-socket tests send this one.
TEST_TOKEN = "qtpy-mcp-test-token"
os.environ["QTPY_MCP_TOKEN"] = TEST_TOKEN

# Qt Quick on Qt 5 aborts the process when a QQuickView is shown without OpenGL (CI runners);
# the software scene-graph backend needs none. Harmless for Qt 6 (it also honours it).
os.environ.setdefault("QT_QUICK_BACKEND", "software")

# Force offscreen before any Qt import
if "-platform" not in sys.argv:
    sys.argv += ["-platform", "offscreen"]


# PySide2 + offscreen Qt Quick aborts or fails on CI runners (and on main), and an abort kills the
# whole session, so the QML-driving modules are skipped there.
_PYSIDE2_QML_MODULES = {
    "test_capture_qml.py",
    "test_launch_qml.py",
    "test_qml_core.py",
    "test_qml_coverage.py",
    "test_qml_current_behaviour.py",
    "test_capture_qml_fallback.py",
    "test_background_matrix_qml.py",
    "test_headless_focus_qml.py",
    "test_inprocess_client_qml.py",
    "test_qml_focus_host.py",
    "test_qml_input.py",
    "test_qml_os_foreground.py",
    "test_qml_parity.py",
    "test_qml_typed_call.py",
    "test_qgui_application.py",
    # Added with the QML stress and gap-fix tests; all drive an offscreen Quick window.
    "test_qml_accessible_names.py",
    "test_qml_big_scene_scaling.py",
    "test_qml_controls_scroll.py",
    "test_qml_double_click.py",
    "test_qml_drag_interruption.py",
    "test_qml_named_row_churn.py",
    "test_qml_without_qttest.py",
}


def _socket_supported() -> bool:
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    except OSError:
        return False

    sock.close()

    return True


# Uses, or must run after, a definition above it, so it cannot move up.
SOCKET_SUPPORTED = _socket_supported()  # colint: ignore[STY-004]


@pytest.fixture(autouse=True)
def _every_tool_but_eval() -> None:
    """Tests call tools from every group; ``tests/test_capabilities.py`` covers the real default."""
    capabilities.apply(capabilities.CapabilitiesConfig(groups=capabilities._ALL_BUT_EVAL))


def pytest_configure(config) -> None:
    """Register the custom markers."""
    config.addinivalue_line("markers", "requires_socket: requires socket creation support")


def pytest_collection_modifyitems(config, items) -> None:
    """Skip tests that this environment cannot run."""
    try:
        # NOTE: Qt is optional; the no-Qt unit job has no binding to import.
        from qtpy_mcp.probe._qt import QT_BINDING
    except ImportError:  # the no-Qt unit job
        return

    if QT_BINDING != "PySide2":
        return

    skip = pytest.mark.skip(reason="Qt Quick is unstable on PySide2 offscreen")

    for item in items:
        if item.path.name in _PYSIDE2_QML_MODULES:
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def _skip_requires_socket(request):
    if "requires_socket" in request.keywords and not SOCKET_SUPPORTED:
        pytest.skip("Sockets are not permitted in this environment")


@pytest.fixture(scope="session")
def qapp():
    """Session-scoped QApplication (one per test run)."""
    # NOTE: Qt is optional; this module must load without it.
    from qtpy_mcp.probe._qt import QtWidgets as _QtWidgets
    from qtpy_mcp.probe._qt import running_app

    app = running_app()

    if app is None:
        app = _QtWidgets.QApplication(sys.argv)

    return app


@pytest.fixture
def sample_window(qapp):
    """Create a sample app window, clean up after test."""
    # NOTE: Qt is optional; this module must load without it.
    from tests.fixtures.sample_app import build_sample_app

    win = build_sample_app(qapp)
    win.show()
    qapp.processEvents()

    yield win
    win.close()
    qapp.processEvents()


@pytest.fixture
def registry():
    """Provide a fresh ref registry."""
    # NOTE: Qt is optional; this module must load without it.
    from qtpy_mcp.probe.ref_registry import RefRegistry

    return RefRegistry()


@pytest.fixture
def introspector(registry):
    """Provide an introspector over the registry."""
    # NOTE: Qt is optional; this module must load without it.
    from qtpy_mcp.probe.introspector import Introspector

    return Introspector(registry)


@pytest.fixture
def interactor(registry):
    """Provide an interactor over the registry."""
    # NOTE: Qt is optional; this module must load without it.
    from qtpy_mcp.probe.interactor import Interactor

    return Interactor(registry)


@pytest.fixture
def screenshotter(registry):
    """Provide a screenshotter over the registry."""
    # NOTE: Qt is optional; this module must load without it.
    from qtpy_mcp.probe.screenshotter import Screenshotter

    return Screenshotter(registry)


@pytest.fixture
def scene_inspector(registry):
    """Provide a scene inspector over the registry."""
    # NOTE: Qt is optional; this module must load without it.
    from qtpy_mcp.probe.scene_inspector import SceneInspector

    return SceneInspector(registry)


@pytest.fixture
def evidence_dir(tmp_path, monkeypatch):
    """Isolated QTPY_MCP_EVIDENCE_DIR for a single test (baselines, traces)."""
    monkeypatch.setenv("QTPY_MCP_EVIDENCE_DIR", str(tmp_path))

    return tmp_path


@pytest.fixture
def visual_regression(registry, screenshotter):
    """Provide a visual regression checker."""
    # NOTE: Qt is optional; this module must load without it.
    from qtpy_mcp.probe.evidence import VisualRegression

    return VisualRegression(registry, screenshotter)


@pytest.fixture
def trace_recorder(registry, screenshotter, introspector):
    """Provide a trace recorder."""
    # NOTE: Qt is optional; this module must load without it.
    from qtpy_mcp.probe.trace import TraceRecorder

    return TraceRecorder(registry, screenshotter, introspector)


@pytest.fixture
def highlighter(registry, screenshotter):
    """Provide a highlighter."""
    # NOTE: Qt is optional; this module must load without it.
    from qtpy_mcp.probe.highlight import Highlighter

    return Highlighter(registry, screenshotter)


@pytest.fixture
def accessibility_auditor(registry):
    """Provide an accessibility auditor."""
    # NOTE: Qt is optional; this module must load without it.
    from qtpy_mcp.probe.accessibility import AccessibilityAuditor

    return AccessibilityAuditor(registry)


@pytest.fixture
def timing_probe(registry):
    """Provide a timing probe."""
    # NOTE: Qt is optional; this module must load without it.
    from qtpy_mcp.probe.timing import TimingProbe

    return TimingProbe(registry)


# wanna-split: ignore[WS208]
def pytest_sessionstart(session: pytest.Session) -> None:
    """With QTPY_MCP_REQUIRE_QUICK=1 (CI), a binding without Qt Quick fails the run."""
    # pytest calls this hook; there is no caller of ours to move this into.
    if os.environ.get("QTPY_MCP_REQUIRE_QUICK") != "1":  # colint: ignore[API-001]
        return

    # NOTE: Qt is optional; this module must load without it.
    from qtpy_mcp.probe._qt import QT_BINDING, native

    for name in ("QtQuick", "QtQml", "QtQuickWidgets", "QtTest"):
        try:
            native(name)
        except ImportError as exc:
            pytest.exit(f"{QT_BINDING}.{name} is required for the QML tests: {exc}", returncode=3)
