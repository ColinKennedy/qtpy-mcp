"""``InProcessQtClient``: drive widgets built in the test process, headless, no sockets."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator

import pytest

from qtpy_mcp.client import InProcessQtClient, QtClientError
from qtpy_mcp.probe._qt import QtWidgets


class _Counter(QtWidgets.QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("counter")
        self.count = 0
        # NOTE: test fixture widget; a tooltip would change what the tools under test see.
        self.button = QtWidgets.QPushButton("Increment")
        self.button.setObjectName("IncrementButton")
        # NOTE: test fixture widget; a tooltip would change what the tools under test see.
        self.label = QtWidgets.QLabel("0")
        self.label.setObjectName("CounterLabel")
        self.edit = QtWidgets.QLineEdit()
        self.edit.setObjectName("Field")
        layout = QtWidgets.QVBoxLayout(self)

        for child in (self.button, self.label, self.edit):
            layout.addWidget(child)

        self.button.clicked.connect(self._bump)

    def _bump(self) -> None:
        self.count += 1
        self.label.setText(str(self.count))


@pytest.fixture
def window(qapp: QtWidgets.QApplication) -> Iterator[_Counter]:
    """Show the counter window."""
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    w = _Counter()
    w.show()
    qapp.processEvents()

    yield w
    w.close()


@pytest.fixture
def qt(qapp: QtWidgets.QApplication, window: _Counter) -> Iterator[InProcessQtClient]:
    """Provide an in-process client for the counter window."""
    client = InProcessQtClient.create()

    yield client
    client.close()


def _ref(qt: InProcessQtClient, name: str) -> str:
    return qt.find_widget(object_name=name)["widgets"][0]["ref"]


def test_it_has_no_server_and_registers_nowhere(qt: InProcessQtClient) -> None:
    """The in-process client neither listens on a socket nor registers an instance."""
    assert qt.probe._rpc._server.isListening() is False
    assert "in-process" == qt.instance_id


def test_click_and_read_back(qt: InProcessQtClient, window: _Counter) -> None:
    """Two clicks on the button are reflected in the label text."""
    qt.click(_ref(qt, "IncrementButton"))
    qt.click(_ref(qt, "IncrementButton"))
    assert 2 == window.count
    assert "2" == qt.get_text(_ref(qt, "CounterLabel"))["text"]


def test_keys_type_without_the_desktop(qt: InProcessQtClient, window: _Counter) -> None:
    """``method="keys"`` types into the field without OS input."""
    qt.call("keys", ref=_ref(qt, "Field"), text="hello", method="keys")
    assert "hello" == window.edit.text()


def test_screenshot_and_expect_and_snapshot(qt: InProcessQtClient) -> None:
    """Expect, screenshot and snapshot all work in process."""
    assert b"\x89PNG" == qt.screenshot(full_window=True)[:4]
    qt.call("expect", ref=_ref(qt, "CounterLabel"), kind="text", expected="0")  # raises if false
    assert "IncrementButton" in qt.snapshot()["tree"]


def test_errors_look_like_the_remote_clients(qt: InProcessQtClient) -> None:
    """Unknown methods and refs raise ``QtClientError`` as a remote client would."""
    with pytest.raises(QtClientError, match="Probe error"):
        qt.call("no_such_method")

    with pytest.raises(QtClientError, match="Probe error"):
        qt.click("w999")


def test_close_shuts_the_probe_down(qapp: QtWidgets.QApplication, window: _Counter) -> None:
    """Closing the client marks its probe as shut down."""
    client = InProcessQtClient.create()
    client.close()
    assert client.probe.is_down


def _run_click_script() -> subprocess.CompletedProcess[str]:
    """Click a button in a subprocess that has no Qt platform set."""
    code = (
        "from qtpy_mcp.client import InProcessQtClient\n"
        "from qtpy_mcp.probe._qt import QtWidgets, QtGui\n"
        "w = None\n"
        "qt = InProcessQtClient.create()\n"
        "w = QtWidgets.QPushButton('go'); w.setObjectName('b'); w.show()\n"
        "ref = qt.find_widget(object_name='b')['widgets'][0]['ref']\n"
        "qt.click(ref)\n"
        "print('PLATFORM', QtGui.QGuiApplication.platformName())\n"
        "qt.close()\n"
    )
    env = {k: v for k, v in os.environ.items() if k not in ("QT_QPA_PLATFORM", "QTPY_MCP_HEADLESS")}
    src = os.path.join(os.path.dirname(os.path.dirname(__file__)), "src")
    env["PYTHONPATH"] = src + os.pathsep + env.get("PYTHONPATH", "")

    return subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, env=env, check=False
    )


def test_qtpy_mcp_inprocess_fixture_is_headless_when_it_makes_the_app() -> None:
    """A fresh interpreter with no QApplication gets one on the offscreen platform."""
    done = _run_click_script()
    assert 0 == done.returncode, done.stderr
    assert "PLATFORM offscreen" in done.stdout
