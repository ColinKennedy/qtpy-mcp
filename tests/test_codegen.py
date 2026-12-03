"""qtpy_mcp.client.codegen: Recorder + emit_pytest_file produce a runnable pytest skeleton."""

from __future__ import annotations

import ast
import compileall
from pathlib import Path

from qtpy_mcp.client.codegen import Recorder, emit_pytest_file


def test_recorder_keeps_calls_in_order() -> None:
    rec = Recorder()
    rec.record("find_widget", {"object_name": "Go"}, note="find the button")
    rec.record("click", {"ref": "w1"})
    assert [c.method for c in rec.calls] == ["find_widget", "click"]
    assert rec.calls[1].params == {"ref": "w1"}


def test_clear_empties_the_recording() -> None:
    rec = Recorder()
    rec.record("click", {"ref": "w1"})
    rec.clear()
    assert rec.calls == []


def test_emitted_file_is_valid_python_calling_the_fixture(tmp_path: Path) -> None:
    rec = Recorder()
    rec.record("click", {"ref": "w1"}, note="Save button")
    rec.record("type_text", {"ref": "w2", "text": "hello"})
    out = tmp_path / "test_recorded.py"

    path = emit_pytest_file(rec, out, app_command=["myapp", "--flag"])

    assert path == out
    source = out.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(out))
    func_names = [n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]
    assert "test_recorded" in func_names
    assert "qtpy_mcp_launch" in source
    assert "Save button" in source
    assert "myapp" in source
    assert compileall.compile_file(str(out), quiet=2)


def test_custom_test_name_is_used(tmp_path: Path) -> None:
    rec = Recorder()
    out = tmp_path / "test_custom.py"
    emit_pytest_file(rec, out, app_command="myapp", test_name="test_my_scenario")
    assert "def test_my_scenario(" in out.read_text(encoding="utf-8")
