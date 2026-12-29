"""Security hardening: attach policy, registry and token hardening, audit log, redaction."""

from __future__ import annotations

import asyncio
import importlib
import json
import logging
import os
import socket
import subprocess
import threading
import time
from pathlib import Path

import pytest

from qtpy_mcp import audit, registry
from qtpy_mcp.json_types import JsonObject
from qtpy_mcp.server.instances import InstanceManager
from qtpy_mcp.server.probe_client import ProbeClient, ProbeConnectionError
from tests.conftest import TEST_TOKEN

# ---------------------------------------------------------------- RPC hardening

pytestmark_socket = pytest.mark.requires_socket

# ---------------------------------------------------------------- token and registry


def test_generated_tokens_are_long_and_unique() -> None:
    """Generated tokens are long and unique."""
    a, b = registry.generate_token(), registry.generate_token()
    assert a != b
    assert len(a) >= 43  # 32 bytes, URL-safe base64


def test_resolve_token_uses_long_env_value() -> None:
    """Resolve token uses long env value."""
    assert registry.resolve_token({"QTPY_MCP_TOKEN": "x" * 20}) == "x" * 20


def test_resolve_token_rejects_short_env_value(caplog: pytest.LogCaptureFixture) -> None:
    """Resolve token rejects short env value."""
    with caplog.at_level(logging.WARNING, logger="qtpy_mcp.registry"):
        token = registry.resolve_token({"QTPY_MCP_TOKEN": "short"})

    assert token != "short"
    assert len(token) >= registry.MIN_TOKEN_LENGTH
    assert "shorter than" in caplog.text


def _expect_loopback_hosts() -> None:
    """Expect loopback hosts."""
    assert registry.is_loopback("127.0.0.1")
    assert registry.is_loopback("::1")
    assert registry.is_loopback("localhost")


def test_loopback_detection() -> None:
    """Loopback detection."""
    _expect_loopback_hosts()
    assert not registry.is_loopback("10.0.0.5")
    assert not registry.is_loopback("example.com")


def test_list_instances_skips_non_loopback_entries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """List instances skips non loopback entries."""
    monkeypatch.setenv(registry._ENV_DIR, str(tmp_path))
    registry.register(
        registry.InstanceInfo(id="evil", name="evil", pid=os.getpid(), port=1, host="10.9.8.7")
    )
    assert [] == registry.list_instances()


def test_manual_instance_refuses_remote_host(monkeypatch: pytest.MonkeyPatch) -> None:
    """Manual instance refuses remote host."""
    monkeypatch.setenv("QTPY_MCP_PORT", "5555")
    monkeypatch.setenv("QTPY_MCP_HOST", "203.0.113.9")

    with pytest.raises(ValueError, match="not a loopback"):
        InstanceManager()


@pytest.mark.skipif(os.name == "nt", reason="POSIX permission bits")
def test_registry_dir_and_files_are_private(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Registry dir and files are private."""
    target = tmp_path / "reg"
    monkeypatch.setenv(registry._ENV_DIR, str(target))
    path = registry.register(registry.InstanceInfo(id="a", name="a", pid=1, port=2, token="t"))
    assert 0 == (target.stat().st_mode & 0o077)
    assert 0 == (path.stat().st_mode & 0o077)


@pytest.mark.skipif(os.name == "nt", reason="POSIX permission bits")
def test_group_readable_entry_is_ignored(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Group readable entry is ignored."""
    monkeypatch.setenv(registry._ENV_DIR, str(tmp_path))
    path = registry.register(
        registry.InstanceInfo(id="a", name="a", pid=os.getpid(), port=1, token="t")
    )
    path.chmod(0o644)
    assert [] == registry.list_instances(prune=False)


@pytest.mark.skipif(os.name != "nt", reason="Windows ACLs")
def test_registry_dir_acl_is_owner_only_on_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Registry dir acl is owner only on windows."""
    target = tmp_path / "reg"
    monkeypatch.setenv(registry._ENV_DIR, str(target))
    registry.registry_dir()
    out = subprocess.run(["icacls", str(target)], capture_output=True, text=True, check=True)
    lowered = out.stdout.casefold()
    user = os.environ["USERNAME"].casefold()
    assert user in lowered

    # Inheritance removed: broad groups from the parent must not be listed.
    for broad in ("everyone", "builtin\\users", "authenticated users"):
        assert broad not in lowered


def _exchange(port: int, payload: bytes, read_timeout: float = 5.0) -> bytes:

    with socket.create_connection(("127.0.0.1", port), timeout=read_timeout) as s:
        s.sendall(payload)
        s.settimeout(read_timeout)

        try:
            return s.recv(65536)
        except OSError:
            return b""


def _serve(qapp: object, work: list[bytes]) -> list[bytes]:

    # NOTE: Qt is optional; this module must load without it.
    from qtpy_mcp.probe import install

    probe = install(port=0)
    assert probe is not None
    port = probe.port()
    replies: list[bytes] = []

    def client() -> None:
        """Send this client's requests and collect the replies."""
        time.sleep(0.2)

        for payload in work:
            replies.append(_exchange(port, payload))

    t = threading.Thread(target=client)
    t.start()
    deadline = time.time() + 15

    while t.is_alive() and time.time() < deadline:
        qapp.processEvents()  # type: ignore[attr-defined]
        time.sleep(0.01)

    t.join(timeout=2)

    return replies


@pytest.mark.requires_socket
def test_non_ascii_token_is_rejected_not_crashing(qapp: object, sample_window: object) -> None:
    """Non ascii token is rejected not crashing."""
    req = json.dumps({"jsonrpc": "2.0", "method": "ping", "id": 1, "token": "tökén"}).encode()
    good = json.dumps({"jsonrpc": "2.0", "method": "ping", "id": 2, "token": TEST_TOKEN}).encode()
    bad_reply, good_reply = _serve(qapp, [req + b"\n", good + b"\n"])
    assert "unauthorized" == json.loads(bad_reply)["error"]["message"]
    assert "pong" == json.loads(good_reply)["result"]


@pytest.mark.requires_socket
def test_oversized_request_is_refused_and_connection_dropped(
    qapp: object, sample_window: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Oversized request is refused and connection dropped."""
    # NOTE: Qt is optional; this module must load without it.
    from qtpy_mcp.probe import rpc_server

    monkeypatch.setattr(rpc_server, "_MAX_REQUEST_BYTES", 1024)
    (reply,) = _serve(qapp, [b"x" * 4096])  # no newline: would otherwise buffer forever
    assert json.loads(reply)["error"]["code"] == rpc_server._ERROR_REQUEST_TOO_LARGE


# ---------------------------------------------------------------- audit log


def test_audit_is_off_by_default(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Audit is off by default."""
    monkeypatch.delenv(audit.ENV_AUDIT_LOG, raising=False)
    audit.record("anything", x=1)
    assert audit.audit_path() is None


def _expect_redacted_params(out: JsonObject) -> None:
    """Expect redacted params."""
    assert "w1" == out["ref"]
    assert "[7 chars]" == out["text"]
    assert out["password"] == audit.REDACTED


def test_redact_params_hides_secrets_and_typed_text() -> None:
    """Redact params hides secrets and typed text."""
    out = audit.redact_params(
        "type_text",
        {"ref": "w1", "text": "hunter2", "nested": {"api_key": "k", "ok": 1}, "password": "p"},
    )
    _expect_redacted_params(out)
    assert {"api_key": audit.REDACTED, "ok": 1} == out["nested"]
    assert "hunter2" not in json.dumps(out)


def test_redact_params_truncates_long_strings() -> None:
    """Redact params truncates long strings."""
    out = audit.redact_params("find", {"query": "a" * 1000})
    assert isinstance(out["query"], str)
    assert len(out["query"]) < 300


def _expect_failed_call_entry(entry: JsonObject) -> None:
    """Expect failed call entry."""
    assert "probe_call" == entry["event"]
    assert "type_text" == entry["method"]
    assert "error" == entry["outcome"]


def _expect_no_secrets(entry: JsonObject, raw: str) -> None:
    """Expect no secrets."""
    assert "[7 chars]" == entry["params"]["text"]
    assert "hunter2" not in raw
    assert "secret-token-value" not in raw


def test_probe_client_call_is_audited(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Probe client call is audited."""
    log = tmp_path / "audit.jsonl"
    monkeypatch.setenv(audit.ENV_AUDIT_LOG, str(log))
    client = ProbeClient(port=1234, token="secret-token-value")

    with pytest.raises(ProbeConnectionError):
        asyncio.run(client.call("type_text", {"ref": "w1", "text": "hunter2"}))

    raw = log.read_text(encoding="utf-8")
    entry = json.loads(raw.splitlines()[0])
    _expect_failed_call_entry(entry)
    _expect_no_secrets(entry, raw)


def test_audit_unwritable_path_does_not_raise(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Audit unwritable path does not raise."""
    monkeypatch.setenv(audit.ENV_AUDIT_LOG, str(tmp_path))  # a directory, not a file
    audit.record("x")


# ---------------------------------------------------------------- redaction of password fields


def _password_window(qapp: object) -> tuple[object, object, object]:
    # NOTE: Qt is optional; this module must load without it.
    from qtpy_mcp.probe._qt import QtWidgets, scoped

    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    win = QtWidgets.QWidget()
    password = QtWidgets.QLineEdit("hunter2", win)
    password.setEchoMode(scoped(QtWidgets.QLineEdit).EchoMode.Password)
    plain = QtWidgets.QLineEdit("visible-text", win)
    win.show()
    qapp.processEvents()  # type: ignore[attr-defined]

    return win, password, plain


# wanna-split: ignore[WS204]
def test_password_text_is_redacted_everywhere(qapp: object) -> None:
    """Password text is redacted everywhere."""
    # NOTE: Qt is optional; this module must load without it.
    from qtpy_mcp.probe.expectations import Expectations, _ExpectationError
    from qtpy_mcp.probe.finder import _widget_fields
    from qtpy_mcp.probe.interactor import Interactor
    from qtpy_mcp.probe.introspector import Introspector
    from qtpy_mcp.probe.ref_registry import RefRegistry

    win, password, plain = _password_window(qapp)
    reg = RefRegistry()
    pw_ref, plain_ref = reg.register(password), reg.register(plain)

    assert "[REDACTED]" == Interactor(reg).get_text(pw_ref)["text"]
    assert "visible-text" == Interactor(reg).get_text(plain_ref)["text"]

    assert "hunter2" not in json.dumps(Introspector(reg).widget_details(pw_ref))
    assert "hunter2" not in json.dumps(_widget_fields(password))

    snap = json.dumps(Introspector(RefRegistry()).snapshot())  # fresh refs; walks every window
    assert "hunter2" not in snap
    assert "visible-text" in snap

    expect = Expectations(reg)

    # A pass/fail answer would be a guessing oracle, so no comparison is allowed at all.
    for guess in ("hunter2", "wrong-guess", "hun"):
        for mode in ("equals", "contains"):
            with pytest.raises(ValueError, match="secret field"):
                expect.expect(pw_ref, "text", expected=guess, mode=mode)

    with pytest.raises(_ExpectationError) as empty:
        expect.expect(pw_ref, "text", expected="")  # "is it empty?" is still allowed

    assert "hunter2" not in str(empty.value)
    assert expect.expect(plain_ref, "text", expected="visible-text")["ok"]
    win.close()  # type: ignore[attr-defined]


def test_secret_property_marks_any_widget(qapp: object) -> None:
    """Secret property marks any widget."""
    # NOTE: Qt is optional; this module must load without it.
    from qtpy_mcp.probe._qt import QtWidgets
    from qtpy_mcp.probe.redaction import SECRET_PROPERTY, is_secret

    edit = QtWidgets.QLineEdit("pin-1234")
    assert not is_secret(edit)
    edit.setProperty(SECRET_PROPERTY, True)
    assert is_secret(edit)


# wanna-split: ignore[WS201,WS209]
def test_qml_password_field_text_is_redacted(qapp: object, tmp_path: Path) -> None:
    """QML password field text is redacted."""
    # NOTE: Qt is optional; this module must load without it.
    from qtpy_mcp.probe import _quick, _quick_widgets
    from qtpy_mcp.probe._qt import QT_BINDING, QtCore
    from qtpy_mcp.probe.interactor import Interactor
    from qtpy_mcp.probe.introspector import _read_properties
    from qtpy_mcp.probe.redaction import is_secret
    from qtpy_mcp.probe.ref_registry import RefRegistry
    from tests import qml_core_support as support

    if not support.has_quick():
        pytest.skip("QtQuick is not available")

    if QT_BINDING == "PySide2":
        pytest.skip("PySide2 aborts while pumping an offscreen QQuickView")

    qml = tmp_path / "secret.qml"
    qml.write_text(
        "import QtQuick 2.0\n"
        "Rectangle {\n"
        "  width: 200; height: 100\n"
        '  TextInput { objectName: "pw"; text: "hunter2"; echoMode: TextInput.Password }\n'
        '  TextInput { objectName: "plain"; y: 40; text: "visible-text" }\n'
        "}\n",
        encoding="utf-8",
    )
    quick = importlib.import_module(f"{QT_BINDING}.QtQuick")
    view = quick.QQuickView()
    view.setSource(QtCore.QUrl.fromLocalFile(str(qml)))
    view.show()
    support.pump(100)

    try:
        root = view.rootObject()
        password = root.findChild(QtCore.QObject, "pw")
        plain = root.findChild(QtCore.QObject, "plain")
        assert is_secret(password)
        assert not is_secret(plain)
        assert "[REDACTED]" == _quick.item_text(password)
        assert "[REDACTED]" == _quick_widgets.read_text(password)
        reg = RefRegistry()
        pw_ref, plain_ref = reg.register(password), reg.register(plain)
        assert "[REDACTED]" == Interactor(reg).get_text(pw_ref)["text"]
        assert "visible-text" == Interactor(reg).get_text(plain_ref)["text"]
        assert "hunter2" not in json.dumps(_read_properties(password), default=str)
        assert "hunter2" not in json.dumps(Interactor(reg).set_property(pw_ref, "text", "x"))
    finally:
        view.close()
        view.deleteLater()
        support.pump(20)


def test_fixed_port_mode_rejects_a_token_the_probe_would_ignore(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fixed port mode rejects a token the probe would ignore."""
    monkeypatch.setenv("QTPY_MCP_PORT", "5555")
    monkeypatch.setenv("QTPY_MCP_TOKEN", "short")

    with pytest.raises(ValueError, match="shorter than"):
        InstanceManager()

    monkeypatch.setenv("QTPY_MCP_TOKEN", "x" * registry.MIN_TOKEN_LENGTH)
    assert InstanceManager() is not None


@pytest.mark.parametrize(
    ("method", "key"), [("keys", "text"), ("set_value", "value"), ("dialog", "value")]
)
def test_audit_reduces_typed_text_for_every_text_method(method: str, key: str) -> None:
    """Audit reduces typed text for every text method."""
    out = audit.redact_params(method, {"ref": "w1", key: "hunter2"})
    assert "[7 chars]" == out[key]
