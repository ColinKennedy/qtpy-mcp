"""``qt_eval`` (gated code execution) and ``qt_invoke_slot`` with typed arguments.

* Probe level: :class:`Evaluator` and :func:`invoke` called directly on the GUI thread.
* Wire level: a real probe answering JSON-RPC while the main thread pumps Qt events.
* End to end: a real, separate Qt process driven through the MCP server, with and without
  each of the two switches (server ``eval`` group, probe ``QTPY_MCP_ALLOW_EVAL=1``).
"""

from __future__ import annotations

import json
import socket
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from mcp.shared.exceptions import MCPError

from qtpy_mcp import registry
from qtpy_mcp.client import QtClient
from qtpy_mcp.client.launcher import launch_and_wait, terminate
from qtpy_mcp.probe import install
from qtpy_mcp.probe._json import ArgumentError, JsonValue, coerce_arg, to_json
from qtpy_mcp.probe._qt import QT_BINDING, QtCore, QtWidgets
from qtpy_mcp.probe.evaluator import (
    _ENV_ALLOW_EVAL,
    EvalResult,
    Evaluator,
    _EvalDisabledError,
)
from qtpy_mcp.probe.interactor import Interactor
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.probe.slots import invoke
from qtpy_mcp.server import capabilities, mcp_server
from qtpy_mcp.server.instances import InstanceManager
from tests.fakes import call, run

ROOT = Path(__file__).resolve().parent.parent
CLIENT_APP = ROOT / "tests" / "fixtures" / "client_app.py"
TEST_TOKEN = "qtpy-mcp-test-token"


class Sink(QtCore.QObject):
    """A QObject with typed slots that return what they were given."""

    def __init__(self) -> None:
        """Set up the object."""
        super().__init__()
        self.last: object = None
        self.void_calls = 0

    @QtCore.Slot(int, result=int)
    def echo_int(self, value: int) -> int:
        """Record and return an int."""
        self.last = value

        return value

    @QtCore.Slot(str, result=str)
    def echo_str(self, value: str) -> str:
        """Record and return a string."""
        self.last = value

        return value

    @QtCore.Slot(bool, result=bool)
    def echo_bool(self, value: bool) -> bool:
        """Record and return a bool."""
        self.last = value

        return value

    @QtCore.Slot(float, result=float)
    def echo_float(self, value: float) -> float:
        """Record and return a float."""
        self.last = value

        return value

    @QtCore.Slot(list, result=list)
    def echo_list(self, value: list[JsonValue]) -> list[JsonValue]:
        """Record and return a list."""
        self.last = value

        return value

    @QtCore.Slot(int, int, result=int)
    def add(self, a: int, b: int) -> int:
        """Return the sum of two ints."""
        return a + b

    @QtCore.Slot()
    def bump(self) -> None:
        """Count a call that returns nothing."""
        self.void_calls += 1

    @QtCore.Slot(result=QtCore.QObject)
    def make_object(self) -> QtCore.QObject:
        """Return a QObject, which JSON cannot hold."""
        return self


@pytest.fixture
def sink(qapp: QtWidgets.QApplication) -> Sink:
    """Provide a slot target."""
    return Sink()


@pytest.fixture
def refs(sink: Sink) -> tuple[RefRegistry, str]:
    """Register the slot target and return the registry and its ref."""
    registry_ = RefRegistry()

    return registry_, registry_.register(sink)


@pytest.fixture
def allow_eval(monkeypatch: pytest.MonkeyPatch) -> None:
    """Set the environment switch that allows eval."""
    monkeypatch.setenv(_ENV_ALLOW_EVAL, "1")


# --------------------------------------------------------------- invoke_slot arguments


@pytest.mark.parametrize(
    ("method", "value"),
    [
        ("echo_int", 42),
        ("echo_int", -7),
        ("echo_str", "héllo wörld"),
        ("echo_str", ""),
        ("echo_bool", True),
        ("echo_bool", False),
        ("echo_float", 2.5),
        ("echo_float", -0.125),
        ("echo_list", [1, "two", 3.5, True, None]),
        ("echo_list", []),
        ("echo_list", [[1, 2], {"a": 1}]),
    ],
)
# wanna-split: ignore[WS204]
def test_args_round_trip(sink: Sink, method: str, value: JsonValue) -> None:
    """Args round trip."""
    result = invoke(sink, method, [value])
    assert result["ok"]
    assert result["result"] == value
    assert type(result["result"]) is type(value)
    assert sink.last == value
    assert not result["lossy"]


def test_round_trip_survives_json_encoding(sink: Sink) -> None:
    """Round trip survives JSON encoding."""
    wire = json.loads(json.dumps({"args": [1.0, 7]}))
    assert 1.0 == invoke(sink, "echo_float", [wire["args"][0]])["result"]
    assert 8 == invoke(sink, "add", wire["args"])["result"]


def test_int_param_accepts_whole_float_but_not_fraction_string_or_bool(sink: Sink) -> None:
    """Int param accepts whole float but not fraction string or bool."""
    assert 3 == invoke(sink, "echo_int", [3.0])["result"]

    for bad in (3.5, "3", True, None):
        with pytest.raises(ValueError, match="expected int"):
            invoke(sink, "echo_int", [bad])


def test_float_param_accepts_int_but_not_bool_or_string(sink: Sink) -> None:
    """Float param accepts int but not bool or string."""
    assert 2.0 == invoke(sink, "echo_float", [2])["result"]

    for bad in (True, "2.0"):
        with pytest.raises(ValueError, match="expected double"):
            invoke(sink, "echo_float", [bad])


def test_void_slot_returns_none(sink: Sink) -> None:
    """Void slot returns none."""
    result = invoke(sink, "bump")
    assert {"ok": True, "result": None, "result_type": "void", "lossy": False} == result
    assert 1 == sink.void_calls


# wanna-split: ignore[WS204]
def test_unjsonable_result_is_a_flagged_repr(sink: Sink) -> None:
    """Unjsonable result is a flagged repr."""
    result = invoke(sink, "make_object")
    assert result["lossy"]
    assert isinstance(result["result"], str)
    assert "Sink" in result["result"]


def test_unknown_method_and_wrong_arity_are_errors(sink: Sink) -> None:
    """Unknown method and wrong arity are errors."""
    with pytest.raises(ValueError, match="no slot, signal or invokable 'nope'"):
        invoke(sink, "nope")

    with pytest.raises(ValueError, match=r"takes \[2\] argument"):
        invoke(sink, "add", [1])


def test_only_meta_methods_are_callable(sink: Sink) -> None:
    """Only meta methods are callable."""
    # A real Python attribute that is not a Qt slot must not be reachable.
    with pytest.raises(ValueError, match="no slot, signal or invokable"):
        invoke(sink, "__class__")

    with pytest.raises(ValueError, match="no slot, signal or invokable"):
        invoke(sink, "make_object_not_a_slot")


def test_builtin_qt_slot_with_args(qapp: QtWidgets.QApplication) -> None:
    """Builtin Qt slot with args."""
    edit = QtWidgets.QLineEdit()
    assert invoke(edit, "setText", ["from json"])["ok"]
    assert "from json" == edit.text()
    spin = QtWidgets.QSpinBox()
    invoke(spin, "setValue", [12])
    assert 12 == spin.value()


def test_interactor_invoke_slot_resolves_refs(sink: Sink, refs: tuple[RefRegistry, str]) -> None:
    """Interactor invoke slot resolves refs."""
    registry_, ref = refs
    result = Interactor(registry_).invoke_slot(ref, "add", [2, 3])
    assert 5 == result["result"]

    with pytest.raises(ValueError, match="not found"):
        Interactor(registry_).invoke_slot("w999", "add", [2, 3])


def test_coerce_rejects_unsupported_parameter_types() -> None:
    """Coerce rejects unsupported parameter types."""
    with pytest.raises(ArgumentError, match="cannot be given as JSON"):
        coerce_arg(1, "QWidget*")

    assert ["a", "b"] == coerce_arg(["a", "b"], "QStringList")

    with pytest.raises(ArgumentError):
        coerce_arg(["a", 1], "QStringList")


def test_to_json_marks_lossy_values() -> None:
    """To JSON marks lossy values."""
    assert ({"a": [1, [2, 3]]}, True) == to_json({"a": [1, (2, 3)]})
    value, exact = to_json(float("nan"))
    assert "nan" == value
    assert not exact


# ------------------------------------------------------------------------ eval gating


def test_eval_rejected_without_env_switch(
    qapp: QtWidgets.QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Eval rejected without env switch."""
    evaluator = Evaluator(RefRegistry())
    monkeypatch.delenv(_ENV_ALLOW_EVAL, raising=False)

    with pytest.raises(_EvalDisabledError, match=_ENV_ALLOW_EVAL):
        evaluator.run("1 + 1")

    for not_one in ("0", "true", "yes", ""):
        monkeypatch.setenv(_ENV_ALLOW_EVAL, not_one)

        with pytest.raises(_EvalDisabledError):
            evaluator.run("1 + 1")


# wanna-split: ignore[WS204]
def test_eval_runs_expression_with_env_switch(
    qapp: QtWidgets.QApplication, allow_eval: None
) -> None:
    """Eval runs expression with env switch."""
    result = Evaluator(RefRegistry()).run("1 + 1")
    assert result["ok"]
    assert 2 == result["value"]
    assert "2" == result["value_repr"]
    assert result["error"] is None


def test_eval_statements_return_result_variable_and_output(
    qapp: QtWidgets.QApplication, allow_eval: None
) -> None:
    """Eval statements return result variable and output."""
    result = Evaluator(RefRegistry()).run("print('hi')\nresult = [1, 2, 3]")
    assert [1, 2, 3] == result["value"]
    assert "hi\n" == result["output"]


# wanna-split: ignore[WS204]
def test_eval_scope_has_widget_app_and_qt(
    qapp: QtWidgets.QApplication, allow_eval: None, sink: Sink, refs: tuple[RefRegistry, str]
) -> None:
    """Eval scope has widget app and Qt."""
    registry_, ref = refs
    evaluator = Evaluator(registry_)
    assert "Sink" == evaluator.run("type(widget).__name__", ref=ref)["value"]
    assert evaluator.run("app is not None")["value"] is True
    assert evaluator.run("widget", ref=None)["value"] is None
    assert evaluator.run("Qt.__binding__")["value"] == QT_BINDING
    assert "QObject" == evaluator.run("QtCore.QObject.__name__")["value"]
    assert evaluator.run("QtWidgets.QApplication.instance() is app")["value"] is True

    with pytest.raises(ValueError, match="not found"):
        evaluator.run("1", ref="w404")


# wanna-split: ignore[WS201]
def test_eval_can_call_methods_with_arguments(
    qapp: QtWidgets.QApplication, allow_eval: None, sink: Sink, refs: tuple[RefRegistry, str]
) -> None:
    """Eval can call methods with arguments."""
    registry_, ref = refs
    result = Evaluator(registry_).run("widget.add(20, 22)", ref=ref)
    assert 42 == result["value"]


def test_eval_runs_on_the_gui_thread(qapp: QtWidgets.QApplication, allow_eval: None) -> None:
    """Eval runs on the GUI thread."""
    result = Evaluator(RefRegistry()).run(
        "__import__('threading').get_ident(), QtCore.QThread.currentThread() == app.thread()"
    )
    assert [threading.get_ident(), True] == result["value"]


def test_eval_reports_a_traceback_instead_of_raising(
    qapp: QtWidgets.QApplication, allow_eval: None, caplog: pytest.LogCaptureFixture
) -> None:
    """Eval reports a traceback instead of raising."""
    with caplog.at_level("WARNING"):
        result = Evaluator(RefRegistry()).run("1 / 0")

    assert not result["ok"]
    assert result["value"] is None
    assert result["error"] is not None
    assert "ZeroDivisionError" in result["error"]
    assert "Traceback" in result["error"]
    assert any("raised" in record.message for record in caplog.records)  # logged, not silent


# wanna-split: ignore[WS204]
def test_eval_syntax_error_is_reported(qapp: QtWidgets.QApplication, allow_eval: None) -> None:
    """Eval syntax error is reported."""
    result = Evaluator(RefRegistry()).run("def (")
    assert not result["ok"]
    assert result["error"] is not None
    assert "SyntaxError" in result["error"]


# wanna-split: ignore[WS204]
def test_eval_timeout_interrupts_and_leaves_no_stray_exception(
    qapp: QtWidgets.QApplication, allow_eval: None
) -> None:
    """Eval timeout interrupts and leaves no stray exception."""
    evaluator = Evaluator(RefRegistry())
    started = time.monotonic()
    result = evaluator.run("while True:\n    pass", timeout_ms=150)
    assert time.monotonic() - started < 5
    assert not result["ok"]
    assert result["error"] is not None
    assert "TimeoutError" in result["error"]
    # A fast call right after must not inherit a pending interrupt.
    time.sleep(0.3)
    assert 45 == evaluator.run("sum(range(10))")["value"]


def test_eval_timeout_cannot_be_swallowed_by_except_exception(
    qapp: QtWidgets.QApplication, allow_eval: None
) -> None:
    """Eval timeout cannot be swallowed by except exception."""
    code = "while True:\n    try:\n        while True: pass\n    except Exception:\n        pass"
    result = Evaluator(RefRegistry()).run(code, timeout_ms=150)
    assert result["error"] is not None
    assert "TimeoutError" in result["error"]


# wanna-split: ignore[WS204]
def test_eval_timeout_is_not_lost_inside_a_qt_called_slot(
    qapp: QtWidgets.QApplication, allow_eval: None
) -> None:
    """The interrupt can land in a slot Qt calls from ``processEvents``; Qt swallows it there."""
    code = """
import time
def slot():
    start = time.time()
    while time.time() - start < 0.004:
        pass
timer = QtCore.QTimer()
timer.setInterval(0)
timer.timeout.connect(slot)
timer.start()
begin = time.time()
try:
    while time.time() - begin < 6:
        QtCore.QCoreApplication.processEvents()
        time.sleep(0.001)
finally:
    timer.stop()
"""
    started = time.monotonic()
    result = Evaluator(RefRegistry()).run(code, timeout_ms=300)
    assert time.monotonic() - started < 4
    assert result["error"] is not None
    assert "TimeoutError" in result["error"]


@pytest.mark.parametrize("exit_exc", ["SystemExit(3)", "KeyboardInterrupt()", "GeneratorExit()"])
# wanna-split: ignore[WS204]
def test_eval_process_exit_exceptions_are_reported_not_raised(
    qapp: QtWidgets.QApplication, allow_eval: None, exit_exc: str
) -> None:
    """``raise SystemExit`` in a snippet must not escape the RPC boundary and end the host."""
    result = Evaluator(RefRegistry()).run(f"raise {exit_exc}")
    assert not result["ok"]
    assert result["error"] is not None
    assert exit_exc.split("(", maxsplit=1)[0] in result["error"]


# wanna-split: ignore[WS204]
def test_eval_result_with_a_failing_repr_is_reported(
    qapp: QtWidgets.QApplication, allow_eval: None
) -> None:
    """Eval result with a failing repr is reported."""
    code = (
        "class Hostile:\n    def __repr__(self):\n        raise SystemExit(1)\nresult = Hostile()"
    )
    result = Evaluator(RefRegistry()).run(code)
    assert result["ok"]
    assert "Hostile" in result["value_repr"]
    assert "SystemExit" in result["value_repr"]


# wanna-split: ignore[WS204]
def test_eval_output_is_capped(qapp: QtWidgets.QApplication, allow_eval: None) -> None:
    """Eval output is capped."""
    evaluator = Evaluator(RefRegistry())
    printed = evaluator.run("print('x' * 100000)", max_output_chars=100)
    assert 100 == len(printed["output"])
    assert printed["truncated"]

    big = evaluator.run("'y' * 100000", max_output_chars=100)
    assert big["truncated"]
    assert big["value"] is None
    assert len(big["value_repr"]) < 200

    small = evaluator.run("'ok'", max_output_chars=100)
    assert not small["truncated"]


def test_eval_oversized_code_is_refused(qapp: QtWidgets.QApplication, allow_eval: None) -> None:
    """Eval oversized code is refused."""
    with pytest.raises(ValueError, match="limit"):
        Evaluator(RefRegistry()).run("1" + " " * 200_000)


# ---------------------------------------------------------- over the probe's JSON-RPC


def _rpc(port: int, method: str, params: dict[str, object]) -> dict[str, object]:
    with socket.create_connection(("localhost", port), timeout=5) as sock:
        request = {"jsonrpc": "2.0", "method": method, "params": params, "id": 1}
        request["token"] = TEST_TOKEN
        sock.sendall(json.dumps(request).encode() + b"\n")
        data = b""

        while not data.endswith(b"\n"):
            chunk = sock.recv(65536)

            if not chunk:
                break

            data += chunk

        parsed: dict[str, object] = json.loads(data)

        return parsed


def _serve_while(
    qapp: QtWidgets.QApplication, work: Callable[[int], dict[str, object]]
) -> dict[str, object]:
    """Run ``work(port)`` on a client thread while this (GUI) thread pumps Qt events."""
    probe = install(port=0)
    assert probe is not None
    out: dict[str, object] = {}

    def client() -> None:
        time.sleep(0.2)

        try:
            out.update(work(probe.port()))
        except OSError as exc:
            out["transport_error"] = str(exc)

    thread = threading.Thread(target=client)
    thread.start()
    deadline = time.monotonic() + 15

    while thread.is_alive() and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.01)

    thread.join(3)
    assert "transport_error" not in out, out.get("transport_error")

    return out


@pytest.mark.requires_socket
def test_rpc_eval_runs_on_gui_thread_not_the_connection_thread(
    qapp: QtWidgets.QApplication, allow_eval: None
) -> None:
    """RPC eval runs on GUI thread not the connection thread."""
    code = "__import__('threading').get_ident()"
    reply = _serve_while(qapp, lambda port: _rpc(port, "eval", {"code": code}))
    result = reply["result"]
    assert isinstance(result, dict)
    assert result["value"] == threading.get_ident()  # this test's thread runs the Qt loop


@pytest.mark.requires_socket
def test_rpc_eval_rejected_without_probe_switch(
    qapp: QtWidgets.QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """RPC eval rejected without probe switch."""
    monkeypatch.delenv(_ENV_ALLOW_EVAL, raising=False)
    reply = _serve_while(qapp, lambda port: _rpc(port, "eval", {"code": "1"}))
    error = reply["error"]
    assert isinstance(error, dict)
    assert _ENV_ALLOW_EVAL in str(error["message"])


@pytest.mark.requires_socket
@pytest.mark.skipif(
    QT_BINDING == "PySide2",
    reason="PySide2 aborts while invoking a Qt slot through the threaded probe",
)
def test_rpc_invoke_slot_args_over_json(qapp: QtWidgets.QApplication) -> None:
    """RPC invoke slot args over JSON."""
    edit = QtWidgets.QLineEdit()
    edit.setObjectName("rpc_edit_for_invoke")
    edit.show()

    def work(port: int) -> dict[str, object]:
        _rpc(port, "snapshot", {})
        found = _rpc(port, "find_widget", {"object_name": "rpc_edit_for_invoke"})
        result = found["result"]
        assert isinstance(result, dict)
        widgets = result["widgets"]
        assert isinstance(widgets, list)
        ref = widgets[0]["ref"]

        return _rpc(port, "invoke_slot", {"ref": ref, "method_name": "setText", "args": ["hi"]})

    reply = _serve_while(qapp, work)
    result = reply["result"]
    assert isinstance(result, dict)
    assert result["ok"] is True
    assert "hi" == edit.text()
    edit.close()


# ------------------------------------------------- end to end through the MCP server


@pytest.fixture(scope="module")
def _registry_dir(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    path = tmp_path_factory.mktemp("reg")

    with pytest.MonkeyPatch.context() as patch:
        patch.setenv(registry._ENV_DIR, str(path))
        patch.delenv("QTPY_MCP_PORT", raising=False)

        yield path


def _launch(name: str, env: dict[str, str]) -> Iterator[tuple[str, QtClient]]:
    result = launch_and_wait([sys.executable, str(CLIENT_APP)], name=name, env=env, timeout=40)
    client = QtClient.connect(result.instance.id)

    try:
        yield result.instance.id, client
    finally:
        client.close()
        terminate(result.process)


@pytest.fixture(scope="module")
def app_with_eval(_registry_dir: Path) -> Iterator[tuple[str, QtClient]]:
    """Launch an app that allows eval."""
    yield from _launch("eval-on", {_ENV_ALLOW_EVAL: "1"})


@pytest.fixture(scope="module")
def app_without_eval(_registry_dir: Path) -> Iterator[tuple[str, QtClient]]:
    """Launch an app that does not allow eval."""
    yield from _launch("eval-off", {_ENV_ALLOW_EVAL: ""})


@pytest.fixture
def default_capabilities(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Restore the default capabilities around a test."""
    # Other tests leave connections bound to closed event loops in the shared manager.
    monkeypatch.setattr(mcp_server, "instance_manager", InstanceManager())
    capabilities.apply(capabilities.CapabilitiesConfig())

    yield
    capabilities.apply(capabilities.CapabilitiesConfig())


async def _tool(name: str, args: dict[str, object]) -> tuple[str, bool]:
    try:
        return await call(name, args)
    finally:
        await mcp_server.instance_manager.aclose()


def _call(name: str, args: dict[str, object]) -> tuple[str, bool]:
    return run(lambda: _tool(name, args))


@pytest.mark.requires_socket
@pytest.mark.qt
def test_e2e_eval_hidden_and_refused_when_group_is_off(
    app_with_eval: tuple[str, QtClient], default_capabilities: None
) -> None:
    """E2e eval hidden and refused when group is off."""
    instance, _ = app_with_eval

    async def attempt() -> str:
        try:
            text, _is_error = await _tool("qt_eval", {"code": "1", "instance": instance})
        except MCPError as exc:
            return str(exc)

        return text

    assert "Unknown tool" in run(attempt)  # probe switch on, server group off: still refused


@pytest.mark.requires_socket
@pytest.mark.qt
def test_e2e_eval_refused_by_probe_when_env_switch_is_off(
    app_without_eval: tuple[str, QtClient], default_capabilities: None
) -> None:
    """E2e eval refused by probe when env switch is off."""
    instance, _ = app_without_eval
    capabilities.apply(
        capabilities.CapabilitiesConfig(groups=capabilities.parse_capabilities("+eval"))
    )
    text, is_error = _call("qt_eval", {"code": "1 + 1", "instance": instance})
    assert is_error
    assert _ENV_ALLOW_EVAL in text


@pytest.mark.requires_socket
@pytest.mark.qt
# wanna-split: ignore[WS204]
def test_e2e_eval_works_with_both_switches(
    app_with_eval: tuple[str, QtClient], default_capabilities: None
) -> None:
    """E2e eval works with both switches."""
    instance, client = app_with_eval
    capabilities.apply(
        capabilities.CapabilitiesConfig(groups=capabilities.parse_capabilities("+eval"))
    )
    label = client.find_widget(object_name="CounterLabel")["widgets"][0]["ref"]

    text, is_error = _call("qt_eval", {"code": "1 + 1", "instance": instance})
    assert not is_error
    assert "Value: 2" == text

    text, is_error = _call(
        "qt_eval",
        {
            "code": "widget.text(), QtCore.QThread.currentThread() == app.thread()",
            "ref": label,
            "instance": instance,
        },
    )
    assert not is_error
    assert "'Count: 0'" in text
    assert "True" in text  # runs on the GUI thread of the app process

    text, is_error = _call("qt_eval", {"code": "print('hey')\n1/0", "instance": instance})
    assert is_error
    assert "ZeroDivisionError" in text
    assert "hey" in text


@pytest.mark.requires_socket
@pytest.mark.qt
def test_e2e_invoke_slot_with_args_through_mcp(
    app_with_eval: tuple[str, QtClient], default_capabilities: None
) -> None:
    """E2e invoke slot with args through MCP."""
    instance, client = app_with_eval
    edit = client.find_widget(object_name="NameEdit")["widgets"][0]["ref"]
    text, is_error = _call(
        "qt_invoke_slot",
        {"ref": edit, "method_name": "setText", "args": ["typed via slot"], "instance": instance},
    )
    assert not is_error, text
    assert "typed via slot" == client.get_text(edit)["text"]

    text, is_error = _call(
        "qt_invoke_slot",
        {"ref": edit, "method_name": "setText", "args": [5], "instance": instance},
    )
    assert is_error
    assert "expected QString" in text


# wanna-split: ignore[WS204]
def test_eval_tool_is_in_the_eval_group_only(default_capabilities: None) -> None:
    """Eval tool is in the eval group only."""
    assert "eval" == capabilities._tool_group("qt_eval")
    assert "input" == capabilities._tool_group("qt_invoke_slot")
    config = capabilities.current_config()
    assert not config.allows("eval", read_only=False)
    assert config.allows("input", read_only=False)
    assert capabilities.batch_step_error("eval") is not None


def test_eval_result_type_documents_its_fields() -> None:
    """Eval result type documents its fields."""
    assert (
        {
            "ok",
            "value",
            "value_repr",
            "output",
            "error",
            "truncated",
            "elapsed_ms",
        }
    ) == set(EvalResult.__annotations__)
