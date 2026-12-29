"""Tests for the qt_messages (Qt warning capture) feature."""

import pytest

from qtpy_mcp.probe import Probe


@pytest.fixture
def probe(qapp):
    """Create a Probe, yield it, and clean up."""
    p = Probe(qapp, port=0)
    assert p.start()
    qapp.processEvents()

    yield p
    p._rpc._server.close()
    p.setParent(None)
    p.deleteLater()
    qapp.processEvents()


def test_message_capture(qapp, probe):
    """Probe captures Qt messages emitted via qWarning."""
    from qtpy_mcp.probe._qt import QtCore as _QtCore

    qWarning = _QtCore.qWarning

    qWarning("test warning message")
    qapp.processEvents()

    result = probe._get_messages(level="warning")
    assert result["count"] >= 1
    msgs = [m["message"] for m in result["messages"]]
    assert any("test warning message" in m for m in msgs)

    # Buffer should be cleared after retrieval
    result2 = probe._get_messages()
    assert result2["count"] == 0


def test_message_level_filter(qapp, probe):
    """Level filter should exclude lower-severity messages."""
    from qtpy_mcp.probe._qt import QtCore as _QtCore

    qDebug = _QtCore.qDebug
    qWarning = _QtCore.qWarning

    qDebug("debug msg")
    qWarning("warning msg")
    qapp.processEvents()

    # Only get warnings and above
    result = probe._get_messages(level="warning")
    levels = [m["level"] for m in result["messages"]]
    assert "debug" not in levels
    assert "warning" in levels


def test_message_buffer_limit(qapp, probe):
    """Buffer should not exceed MESSAGE_BUFFER_MAX."""
    from qtpy_mcp.probe._qt import QtCore as _QtCore

    qWarning = _QtCore.qWarning

    from qtpy_mcp.probe import _MESSAGE_BUFFER_MAX

    for i in range(_MESSAGE_BUFFER_MAX + 100):
        qWarning(f"msg {i}")

    qapp.processEvents()

    # Buffer should be capped
    assert len(probe._messages) <= _MESSAGE_BUFFER_MAX


def test_message_via_dispatch(qapp, probe):
    """The qt_messages RPC method should work via dispatch."""
    from qtpy_mcp.probe._qt import QtCore as _QtCore

    qWarning = _QtCore.qWarning

    qWarning("dispatch test")
    qapp.processEvents()

    result = probe._dispatch("qt_messages", {"level": "warning"})
    assert result["count"] >= 1


def test_shutdown_restores_previous_message_handler(qapp):
    """After shutdown Qt must call the earlier handler only, never the probe's Python one.

    A Python handler left installed while a host (Nuke) finalises Python crashes the host on exit.
    """
    from qtpy_mcp.probe._qt import QtCore as _QtCore

    seen: list[str] = []

    def earlier(_msg_type, _context, message):
        """Record a message as the previously installed handler."""
        seen.append(message)

    _QtCore.qInstallMessageHandler(earlier)
    p = Probe(qapp, port=0)

    try:
        _QtCore.qWarning("while installed")
        assert "while installed" in [m["message"] for m in p._messages]

        p.shutdown()
        p._messages.clear()
        seen.clear()
        _QtCore.qWarning("after shutdown")

        assert "after shutdown" in seen
        assert not [m for m in p._messages if m["message"] == "after shutdown"]

        assert not p._rpc._server.isListening()  # no socket callback can run after shutdown
        p.shutdown()  # a second call must be harmless
    finally:
        _QtCore.qInstallMessageHandler(None)
        p._rpc._server.close()
        p.setParent(None)
        p.deleteLater()
        qapp.processEvents()
