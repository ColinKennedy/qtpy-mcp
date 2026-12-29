"""qtpy_mcp.client.codegen: Recorder + emit_pytest_file produce a runnable pytest skeleton."""

from __future__ import annotations

import ast
import compileall
from pathlib import Path

from qtpy_mcp.client.codegen import Recorder, emit_pytest_file, emit_pytest_source
from qtpy_mcp.locator_types import Locator


def test_recorder_keeps_calls_in_order() -> None:
    """Recorder keeps calls in order."""
    rec = Recorder()
    rec.record("find_widget", {"object_name": "Go"}, note="find the button")
    rec.record("click", {"ref": "w1"})
    assert ["find_widget", "click"] == [c.method for c in rec.calls]
    assert {"ref": "w1"} == rec.calls[1].params


def test_clear_empties_the_recording() -> None:
    """Clear empties the recording."""
    rec = Recorder()
    rec.record("click", {"ref": "w1"})
    rec.clear()
    assert [] == rec.calls


# wanna-split: ignore[WS204]
def test_emitted_file_is_valid_python_calling_the_fixture(tmp_path: Path) -> None:
    """Emitted file is valid python calling the fixture."""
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
    """Custom test name is used."""
    rec = Recorder()
    out = tmp_path / "test_custom.py"
    emit_pytest_file(rec, out, app_command="myapp", test_name="test_my_scenario")
    assert "def test_my_scenario(" in out.read_text(encoding="utf-8")


# wanna-split: ignore[WS201, WS204]
def test_locators_replace_refs_in_generated_code() -> None:
    """Locators replace refs in generated code."""
    rec = Recorder()
    button: Locator = {
        "version": 1,
        "kind": "widget",
        "strategy": "object_name",
        "object_name": "Go",
    }
    rec.record("click", {"ref": "w7"}, locators={"ref": button})
    rec.record("click", {"ref": "w7"}, locators={"ref": button})
    rec.record("get_text", {"ref": "w9"}, locators={"ref": button}, expect_text="hi")

    source = emit_pytest_source(rec, app_command=["app"])

    ast.parse(source)
    assert "w7" not in source
    assert 1 == source.count("GO: Locator")  # one constant shared by every use
    assert "qt.call('click', ref=locate(qt, GO))" in source
    assert "assert qt.call('get_text', ref=locate(qt, GO))[\"text\"] == 'hi'" in source


# wanna-split: ignore[WS201, WS204]
def test_calls_for_several_apps_launch_each_and_go_to_their_own_client() -> None:
    """Calls for several apps launch each and go to their own client."""
    rec = Recorder()
    rec.record("click", {"ref": "w1"}, app="app1")
    rec.record("click", {"ref": "w1"}, app="app2")
    rec.record("click", {"ref": "w2"}, app="app1")

    source = emit_pytest_source(
        rec,
        app_commands={"app1": ["a", "one"], "app2": "b"},
        test_name="test_two_apps",
    )

    ast.parse(source)
    assert "qt_app1 = qtpy_mcp_launch(['a', 'one'])" in source
    assert "qt_app2 = qtpy_mcp_launch('b')" in source
    assert source.index("qt_app1 = ") < source.index("qt_app2 = ")
    assert 2 == source.count("qt_app1.call('click'")
    assert 1 == source.count("qt_app2.call('click'")


# wanna-split: ignore[WS201]
def test_an_app_without_a_command_gets_a_placeholder() -> None:
    """An app without a command gets a placeholder."""
    rec = Recorder()
    rec.record("click", {"ref": "w1"}, app="app1")
    rec.record("click", {"ref": "w1"}, app="app2")

    source = emit_pytest_source(rec, app_commands={"app1": "a"})

    assert "qt_app2 = qtpy_mcp_launch(['REPLACE-WITH" in source


def test_one_named_app_still_emits_the_single_client_form() -> None:
    """One named app still emits the single client form."""
    rec = Recorder()
    rec.record("click", {"ref": "w1"}, app="app1")

    source = emit_pytest_source(rec, app_command="a")

    assert "qt = qtpy_mcp_launch('a')" in source
    assert "qt_app1" not in source
