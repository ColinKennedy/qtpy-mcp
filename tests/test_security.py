"""Security hardening: attach policy, registry and token hardening, audit log, redaction."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from qtpy_mcp import attach, audit, registry
from qtpy_mcp.attach_policy import (
    ENV_ALLOW_ATTACH,
    AttachMode,
    ProcessTrust,
    check_attach_allowed,
    inspect_process,
    parse_mode,
)
from qtpy_mcp.server import mcp_server
from qtpy_mcp.server.instances import InstanceManager
from tests.conftest import TEST_TOKEN

# ---------------------------------------------------------------- attach policy


@pytest.mark.parametrize(
    ("value", "mode"),
    [
        (None, AttachMode.USER),
        ("", AttachMode.USER),
        ("1", AttachMode.USER),
        ("user", AttachMode.USER),
        ("ANY", AttachMode.ANY),
        ("off", AttachMode.OFF),
        ("0", AttachMode.OFF),
    ],
)
def test_parse_mode(value: str | None, mode: AttachMode) -> None:
    assert parse_mode(value) is mode


def test_parse_mode_rejects_unknown_word() -> None:
    with pytest.raises(ValueError, match="not recognised"):
        parse_mode("maybe")


def _trust(same_user: bool, elevated: bool) -> object:
    return lambda pid: ProcessTrust(pid=pid, same_user=same_user, elevated=elevated)


def test_default_allows_same_user_unelevated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("qtpy_mcp.attach_policy.inspect_process", _trust(True, False))
    check_attach_allowed(42, {})


def test_default_blocks_other_user(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("qtpy_mcp.attach_policy.inspect_process", _trust(False, False))
    with pytest.raises(PermissionError, match=r"another user.*QTPY_MCP_ALLOW_ATTACH=any"):
        check_attach_allowed(42, {})


def test_default_blocks_elevated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("qtpy_mcp.attach_policy.inspect_process", _trust(True, True))
    with pytest.raises(PermissionError, match="elevated"):
        check_attach_allowed(42, {})


def test_default_blocks_when_owner_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("qtpy_mcp.attach_policy.inspect_process", lambda pid: None)
    with pytest.raises(PermissionError, match="could not read"):
        check_attach_allowed(42, {})


def test_any_allows_other_user_and_elevated(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(pid: int) -> None:
        raise AssertionError("must not inspect when the policy is 'any'")

    monkeypatch.setattr("qtpy_mcp.attach_policy.inspect_process", boom)
    check_attach_allowed(42, {ENV_ALLOW_ATTACH: "any"})


def test_off_blocks_everything() -> None:
    with pytest.raises(PermissionError, match="disabled"):
        check_attach_allowed(42, {ENV_ALLOW_ATTACH: "off"})


def test_invalid_setting_blocks_rather_than_defaulting() -> None:
    with pytest.raises(PermissionError, match="not recognised"):
        check_attach_allowed(42, {ENV_ALLOW_ATTACH: "banana"})


def test_inspect_own_process_is_same_user() -> None:
    trust = inspect_process(os.getpid())
    assert trust is not None
    assert trust.same_user


def test_attach_blocked_never_touches_frida(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    log = tmp_path / "audit.jsonl"
    monkeypatch.setenv(audit.ENV_AUDIT_LOG, str(log))
    monkeypatch.setenv(ENV_ALLOW_ATTACH, "off")
    monkeypatch.setitem(sys.modules, "frida", None)  # an import would raise ImportError
    with pytest.raises(attach.AttachError, match="disabled"):
        attach.attach(os.getpid())
    entry = json.loads(log.read_text(encoding="utf-8").splitlines()[0])
    assert entry["event"] == "attach"
    assert entry["outcome"] == "blocked"


def test_qt_attach_tool_reports_block_message(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV_ALLOW_ATTACH, "off")
    with pytest.raises(Exception, match="QTPY_MCP_ALLOW_ATTACH=off"):
        asyncio.run(mcp_server.qt_attach(os.getpid()))


# ---------------------------------------------------------------- token and registry


def test_generated_tokens_are_long_and_unique() -> None:
    a, b = registry.generate_token(), registry.generate_token()
    assert a != b
    assert len(a) >= 43  # 32 bytes, URL-safe base64


def test_resolve_token_uses_long_env_value() -> None:
    assert registry.resolve_token({"QTPY_MCP_TOKEN": "x" * 20}) == "x" * 20


def test_resolve_token_rejects_short_env_value(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="qtpy_mcp.registry"):
        token = registry.resolve_token({"QTPY_MCP_TOKEN": "short"})
    assert token != "short"
    assert len(token) >= registry.MIN_TOKEN_LENGTH
    assert "shorter than" in caplog.text


def test_loopback_detection() -> None:
    assert registry.is_loopback("127.0.0.1")
    assert registry.is_loopback("::1")
    assert registry.is_loopback("localhost")
    assert not registry.is_loopback("10.0.0.5")
    assert not registry.is_loopback("example.com")


def test_list_instances_skips_non_loopback_entries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(registry.ENV_DIR, str(tmp_path))
    registry.register(
        registry.InstanceInfo(id="evil", name="evil", pid=os.getpid(), port=1, host="10.9.8.7")
    )
    assert registry.list_instances() == []


def test_manual_instance_refuses_remote_host(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QTPY_MCP_PORT", "5555")
    monkeypatch.setenv("QTPY_MCP_HOST", "203.0.113.9")
    with pytest.raises(ValueError, match="not a loopback"):
        InstanceManager()


@pytest.mark.skipif(os.name == "nt", reason="POSIX permission bits")
def test_registry_dir_and_files_are_private(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "reg"
    monkeypatch.setenv(registry.ENV_DIR, str(target))
    path = registry.register(registry.InstanceInfo(id="a", name="a", pid=1, port=2, token="t"))
    assert (target.stat().st_mode & 0o077) == 0
    assert (path.stat().st_mode & 0o077) == 0


@pytest.mark.skipif(os.name == "nt", reason="POSIX permission bits")
def test_group_readable_entry_is_ignored(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(registry.ENV_DIR, str(tmp_path))
    path = registry.register(
        registry.InstanceInfo(id="a", name="a", pid=os.getpid(), port=1, token="t")
    )
    path.chmod(0o644)
    assert registry.list_instances(prune=False) == []


@pytest.mark.skipif(os.name != "nt", reason="Windows ACLs")
def test_registry_dir_acl_is_owner_only_on_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "reg"
    monkeypatch.setenv(registry.ENV_DIR, str(target))
    registry.registry_dir()
    out = subprocess.run(["icacls", str(target)], capture_output=True, text=True, check=True)
    lowered = out.stdout.casefold()
    user = os.environ["USERNAME"].casefold()
    assert user in lowered
    # Inheritance removed: broad groups from the parent must not be listed.
    for broad in ("everyone", "builtin\\users", "authenticated users"):
        assert broad not in lowered


# ---------------------------------------------------------------- RPC hardening

pytestmark_socket = pytest.mark.requires_socket


def _exchange(port: int, payload: bytes, read_timeout: float = 5.0) -> bytes:
    import socket

    with socket.create_connection(("127.0.0.1", port), timeout=read_timeout) as s:
        s.sendall(payload)
        s.settimeout(read_timeout)
        try:
            return s.recv(65536)
        except OSError:
            return b""


def _serve(qapp: object, work: list[bytes]) -> list[bytes]:
    from qtpy_mcp.probe import install

    probe = install(port=0)
    assert probe is not None
    port = probe.port()
    replies: list[bytes] = []

    def client() -> None:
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
    req = json.dumps({"jsonrpc": "2.0", "method": "ping", "id": 1, "token": "tökén"}).encode()
    good = json.dumps({"jsonrpc": "2.0", "method": "ping", "id": 2, "token": TEST_TOKEN}).encode()
    bad_reply, good_reply = _serve(qapp, [req + b"\n", good + b"\n"])
    assert json.loads(bad_reply)["error"]["message"] == "unauthorized"
    assert json.loads(good_reply)["result"] == "pong"


@pytest.mark.requires_socket
def test_oversized_request_is_refused_and_connection_dropped(
    qapp: object, sample_window: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    from qtpy_mcp.probe import rpc_server

    monkeypatch.setattr(rpc_server, "MAX_REQUEST_BYTES", 1024)
    (reply,) = _serve(qapp, [b"x" * 4096])  # no newline: would otherwise buffer forever
    assert json.loads(reply)["error"]["code"] == rpc_server.ERROR_REQUEST_TOO_LARGE


# ---------------------------------------------------------------- audit log


def test_audit_is_off_by_default(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(audit.ENV_AUDIT_LOG, raising=False)
    audit.record("anything", x=1)
    assert audit.audit_path() is None


def test_redact_params_hides_secrets_and_typed_text() -> None:
    out = audit.redact_params(
        "type_text",
        {"ref": "w1", "text": "hunter2", "nested": {"api_key": "k", "ok": 1}, "password": "p"},
    )
    assert out["ref"] == "w1"
    assert out["text"] == "[7 chars]"
    assert out["password"] == audit.REDACTED
    assert out["nested"] == {"api_key": audit.REDACTED, "ok": 1}
    assert "hunter2" not in json.dumps(out)


def test_redact_params_truncates_long_strings() -> None:
    out = audit.redact_params("find", {"query": "a" * 1000})
    assert isinstance(out["query"], str)
    assert len(out["query"]) < 300


def test_probe_client_call_is_audited(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from qtpy_mcp.server.probe_client import ProbeClient, ProbeConnectionError

    log = tmp_path / "audit.jsonl"
    monkeypatch.setenv(audit.ENV_AUDIT_LOG, str(log))
    client = ProbeClient(port=1234, token="secret-token-value")
    with pytest.raises(ProbeConnectionError):
        asyncio.run(client.call("type_text", {"ref": "w1", "text": "hunter2"}))
    raw = log.read_text(encoding="utf-8")
    entry = json.loads(raw.splitlines()[0])
    assert entry["event"] == "probe_call"
    assert entry["method"] == "type_text"
    assert entry["outcome"] == "error"
    assert entry["params"]["text"] == "[7 chars]"
    assert "hunter2" not in raw
    assert "secret-token-value" not in raw


def test_audit_unwritable_path_does_not_raise(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(audit.ENV_AUDIT_LOG, str(tmp_path))  # a directory, not a file
    audit.record("x")


# ---------------------------------------------------------------- redaction of password fields


def _password_window(qapp: object) -> tuple[object, object, object]:
    from qtpy_mcp.probe._qt import QtWidgets, scoped

    win = QtWidgets.QWidget()
    password = QtWidgets.QLineEdit("hunter2", win)
    password.setEchoMode(scoped(QtWidgets.QLineEdit).EchoMode.Password)
    plain = QtWidgets.QLineEdit("visible-text", win)
    win.show()
    qapp.processEvents()  # type: ignore[attr-defined]
    return win, password, plain


def test_password_text_is_redacted_everywhere(qapp: object) -> None:
    from qtpy_mcp.probe.expectations import ExpectationError, Expectations
    from qtpy_mcp.probe.finder import widget_fields
    from qtpy_mcp.probe.interactor import Interactor
    from qtpy_mcp.probe.introspector import Introspector
    from qtpy_mcp.probe.ref_registry import RefRegistry

    win, password, plain = _password_window(qapp)
    reg = RefRegistry()
    pw_ref, plain_ref = reg.register(password), reg.register(plain)

    assert Interactor(reg).get_text(pw_ref)["text"] == "[REDACTED]"
    assert Interactor(reg).get_text(plain_ref)["text"] == "visible-text"

    assert "hunter2" not in json.dumps(Introspector(reg).widget_details(pw_ref))
    assert "hunter2" not in json.dumps(widget_fields(password))

    snap = json.dumps(Introspector(RefRegistry()).snapshot())  # fresh refs; walks every window
    assert "hunter2" not in snap
    assert "visible-text" in snap

    expect = Expectations(reg)
    # A pass/fail answer would be a guessing oracle, so no comparison is allowed at all.
    for guess in ("hunter2", "wrong-guess", "hun"):
        for mode in ("equals", "contains"):
            with pytest.raises(ValueError, match="secret field"):
                expect.expect(pw_ref, "text", expected=guess, mode=mode)
    with pytest.raises(ExpectationError) as empty:
        expect.expect(pw_ref, "text", expected="")  # "is it empty?" is still allowed
    assert "hunter2" not in str(empty.value)
    assert expect.expect(plain_ref, "text", expected="visible-text")["ok"]
    win.close()  # type: ignore[attr-defined]


def test_secret_property_marks_any_widget(qapp: object) -> None:
    from qtpy_mcp.probe._qt import QtWidgets
    from qtpy_mcp.probe.redaction import SECRET_PROPERTY, is_secret

    edit = QtWidgets.QLineEdit("pin-1234")
    assert not is_secret(edit)
    edit.setProperty(SECRET_PROPERTY, True)
    assert is_secret(edit)


def test_qml_password_field_text_is_redacted(qapp: object, tmp_path: Path) -> None:
    import importlib

    from qtpy_mcp.probe import _quick, _quick_widgets
    from qtpy_mcp.probe._qt import QT_BINDING, QtCore
    from qtpy_mcp.probe.interactor import Interactor
    from qtpy_mcp.probe.introspector import _read_properties
    from qtpy_mcp.probe.redaction import is_secret
    from qtpy_mcp.probe.ref_registry import RefRegistry
    from tests import qml_core_support as support

    if not support.has_quick():
        pytest.skip("QtQuick is not available")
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
        assert _quick.item_text(password) == "[REDACTED]"
        assert _quick_widgets.read_text(password) == "[REDACTED]"
        reg = RefRegistry()
        pw_ref, plain_ref = reg.register(password), reg.register(plain)
        assert Interactor(reg).get_text(pw_ref)["text"] == "[REDACTED]"
        assert Interactor(reg).get_text(plain_ref)["text"] == "visible-text"
        assert "hunter2" not in json.dumps(_read_properties(password), default=str)
        assert "hunter2" not in json.dumps(Interactor(reg).set_property(pw_ref, "text", "x"))
    finally:
        view.close()
        view.deleteLater()
        support.pump(20)


def test_fixed_port_mode_rejects_a_token_the_probe_would_ignore(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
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
    out = audit.redact_params(method, {"ref": "w1", key: "hunter2"})
    assert out[key] == "[7 chars]"
