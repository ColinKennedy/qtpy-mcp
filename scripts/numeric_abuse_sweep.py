"""Feed NaN, inf, huge, negative, zero and wrong-type values to every probe method.

Each probe method runs in a fresh subprocess (a widget app, then a QML app), so one crash or
hang cannot hide the next. For every non-ref parameter the child sends each abusive value
through ``Probe._dispatch_guarded`` (the entry point the RPC server uses) and reports the
outcome. The parent flags:

* a child that dies (crash, ``os._exit`` or a fatal signal),
* a case that takes longer than ``--case-timeout`` seconds (hang),
* an error reply that leaks a raw Python or shiboken message instead of an explanation,
* a traceback or fatal-error banner on the child's stderr.

Usage::

    python scripts/numeric_abuse_sweep.py [--method NAME ...] [--kind widget|qml]

Run with ``QT_QPA_PLATFORM=offscreen``. Exit status is 1 when anything is flagged.
"""

from __future__ import annotations

import argparse
import inspect
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
from collections.abc import Iterable
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget

    from qtpy_mcp.probe import Probe
    from qtpy_mcp.untyped import AnyCallable

QML = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "qml" / "numeric_sweep.qml"

#: Messages that mean a raw Python / binding error reached the caller.
LEAK = re.compile(
    r"Traceback|libshiboken|unsupported operand|not supported between|cannot convert|"
    r"Overflow|got an unexpected|object cannot be interpreted|takes \d+ positional|"
    r"missing \d+ required|'NoneType'|is not iterable|not subscriptable|bad operand|"
    r"invalid literal|must be real number|an integer is required|argument \d+|"
    r"object of type|has no attribute|Python int too large|arguments did not match",
)
#: Errors that are reported through the normal "bad argument" channel and read fine.
FATAL_STDERR = re.compile(r"Traceback \(most recent|Fatal Python|access violation|Segmentation")

NAN = float("nan")
INF = float("inf")
VALUES: list[object] = [
    NAN,
    INF,
    -INF,
    1e308,
    -1e308,
    10**30,
    10**9,
    10**6,
    -(10**30),
    2**63,
    2**31,
    -1,
    -(2**31),
    0,
    0.0,
    -0.0,
    0.5,
    1e-300,
    "abc",
    "1e999",
    "",
    None,
    True,
    {},
    [],
    [NAN, NAN],
    [INF, -INF, 1, 1],
    [1, 2, 3, 4, 5],
    [-1, -1, -1, -1],
    [0, 0, 0, 0],
    ["a", "b"],
    [[1], [2]],
    {"x": NAN, "y": INF},
]

REF_NAMES = {
    "ref",
    "source",
    "target",
    "root_ref",
    "from_ref",
    "to_ref",
    "anchor",
    "ref_a",
    "ref_b",
    "parent_ref",
    "container_ref",
    "widget",
    "item",
}
SKIP_METHODS = {"app_quit", "ping", "instance_info", "eval", "host_run", "host_open_panel"}

_DISPATCH_PATTERN = re.compile(r'if method == "(\w+)":\s*return call_with_params\(([\w.]+), params')


def _control_column(QtWidgets: ModuleType) -> QWidget:
    """Build a widget holding one of each numeric-input control."""
    # NOTE: throwaway widget for a measurement script; nobody hovers it.
    central: QWidget = QtWidgets.QWidget()
    layout = QtWidgets.QVBoxLayout(central)
    # NOTE: throwaway widget for a measurement script; nobody hovers it.
    button = QtWidgets.QPushButton("Go")
    button.setObjectName("sweepButton")
    slider = QtWidgets.QSlider()
    slider.setObjectName("sweepSlider")
    slider.setRange(0, 100)
    spin = QtWidgets.QSpinBox()
    spin.setObjectName("sweepSpin")
    spin.setRange(0, 100)
    field = QtWidgets.QLineEdit()
    field.setObjectName("sweepField")
    scroll = QtWidgets.QScrollArea()
    scroll.setObjectName("sweepFlick")
    # NOTE: throwaway widget for a measurement script; nobody hovers it.
    inner = QtWidgets.QWidget()
    inner.resize(900, 900)
    scroll.setWidget(inner)
    # NOTE: throwaway widget for a measurement script; nobody hovers it.
    lst = QtWidgets.QListWidget()
    lst.setObjectName("sweepList")
    lst.addItems([f"row {i}" for i in range(50)])

    for widget in (button, slider, spin, field, scroll, lst):
        layout.addWidget(widget)

    return central


def _show_sweep_window(central: QWidget) -> object:
    """Show a window around the swept controls."""
    # NOTE: Qt is optional; this module must load without it.
    from qtpy_mcp.probe._qt import QtWidgets

    win = QtWidgets.QMainWindow()
    win.setObjectName("SweepWindow")
    win.setCentralWidget(central)
    win.resize(480, 640)
    win.show()

    return win


def build_widget_app() -> dict[str, object]:
    """A QMainWindow holding one of each numeric-ish widget; returns objectName -> widget."""
    # NOTE: Qt is optional; this module must load without it.
    from qtpy_mcp.probe._qt import QtWidgets

    central = _control_column(QtWidgets)

    return {"win": _show_sweep_window(central)}


def _load_engine() -> object:
    """Load the sweep's QML scene."""
    # NOTE: Qt is optional; this module must load without it.
    from qtpy_mcp.probe._qt import QtCore, native

    engine = native("QtQml").QQmlApplicationEngine()
    engine.load(QtCore.QUrl.fromLocalFile(str(QML)))

    return engine


def build_qml_app() -> dict[str, object]:
    """The ``numeric_sweep.qml`` window."""
    engine = _load_engine()

    return {"engine": engine}


def _dispatched_methods(probe: object, probe_type: type[Probe]) -> dict[str, AnyCallable]:
    """Resolve the methods named in the probe's dispatch table."""
    found: dict[str, AnyCallable] = {}

    for name, dotted in _DISPATCH_PATTERN.findall(inspect.getsource(probe_type._dispatch)):
        target: object = probe

        for part in dotted.split(".")[1:]:
            target = getattr(target, part)

        if callable(target):
            found[name] = target

    return found


def _bound_methods(
    probe: object, probe_type: type[Probe], app_control_methods: Iterable[str]
) -> dict[str, AnyCallable]:
    """Resolve each dispatched method name to the function on the probe."""
    found = _dispatched_methods(probe, probe_type)

    found.update(probe._input.methods)  # type: ignore[attr-defined]

    for name in app_control_methods:
        if hasattr(probe._app_control, name):  # type: ignore[attr-defined]
            found[name] = getattr(probe._app_control, name)  # type: ignore[attr-defined]

    return found


def discover(probe: object) -> dict[str, AnyCallable]:
    """Map every RPC method name to the bound function that serves it."""
    # NOTE: Qt is optional; this module must load without it.
    from qtpy_mcp.probe import _APP_CONTROL_METHODS, Probe

    return _bound_methods(probe, Probe, _APP_CONTROL_METHODS)


def pump(app: object, ms: int = 300) -> None:
    """Process Qt events for a while."""
    end = time.monotonic() + ms / 1000

    while time.monotonic() < end:
        app.processEvents()  # type: ignore[attr-defined]
        time.sleep(0.01)


def _find_refs(probe: Probe) -> dict[str, str]:
    """Look up the ref of each swept control."""
    refs: dict[str, str] = {}

    for name in ("sweepButton", "sweepSlider", "sweepFlick", "sweepList", "sweepField"):
        reply = probe._dispatch_guarded("find_widget", {"object_name": name, "visible_only": False})
        widgets = reply.get("widgets") if isinstance(reply, dict) else None
        first = widgets[0] if isinstance(widgets, list) and widgets else None

        if not isinstance(first, dict):
            raise RuntimeError(f"no widget named {name!r}: {reply!r}")

        refs[name] = str(first["ref"])

    return refs


def _application() -> object:
    """Return the running QApplication, creating one if there is none."""
    # NOTE: Qt is optional; this module must load without it.
    from qtpy_mcp.probe._qt import QtWidgets, optional

    return optional(QtWidgets.QApplication.instance()) or QtWidgets.QApplication(sys.argv[:1])


def child_main(kind: str, method: str | None) -> None:
    """Run inside the subprocess: ``--list`` prints method names, else abuse ``method``."""
    # NOTE: Qt is optional; this module must load without it.
    from qtpy_mcp.probe import install

    app = _application()
    keep = build_widget_app() if kind == "widget" else build_qml_app()
    pump(app, 600)
    probe = install(port=0)

    if probe is None:
        raise RuntimeError("expected probe is not None")

    methods = discover(probe)

    # An empty string is a value of its own here, not the same as None.
    if method is None:  # colint: ignore[API-006]
        print(json.dumps(sorted(methods)), flush=True)  # noqa: T201

        return

    func = methods[method]
    refs = _find_refs(probe)

    run_cases(probe, app, method, func, refs)
    del keep


def base_params(func: AnyCallable, ref: str) -> dict[str, object]:
    """Fill the ref and other required parameters of a probe method."""
    params: dict[str, object] = {}

    for name, param in inspect.signature(func).parameters.items():
        if name in REF_NAMES:
            params[name] = ref
        elif param.default is inspect.Parameter.empty:
            params[name] = "x"

    return params


def _control_cases(
    func: AnyCallable, names: list[str], refs: dict[str, str]
) -> list[tuple[str, dict[str, object]]]:
    """Vary each parameter against every control's baseline."""
    cases: list[tuple[str, dict[str, object]]] = []

    for ref_name in ("sweepButton", "sweepSlider", "sweepFlick"):
        base = base_params(func, refs[ref_name])
        cases.append((f"{ref_name} baseline", dict(base)))

        for name in names:
            for value in VALUES:
                cases.append((f"{ref_name}:{name}", {**base, name: value}))

    return cases


def _build_cases(
    func: AnyCallable, method: str, refs: dict[str, str]
) -> list[tuple[str, dict[str, object]]]:
    """Label each parameter set to try for the method."""
    names = [n for n in inspect.signature(func).parameters if n not in REF_NAMES]
    cases = _control_cases(func, names, refs)

    if method == "batch":
        for value in VALUES:
            cases.append(("batch", {"steps": [{"method": "wait", "params": {"ms": value}}]}))
            cases.append(("batch", {"steps": [{"method": "ping", "wait_ms": value}]}))

    return cases


def run_cases(
    probe: object, app: object, method: str, func: AnyCallable, refs: dict[str, str]
) -> None:
    """Send every abusive value for every parameter of ``method``; print one line per case."""
    cases = _build_cases(func, method, refs)

    for label, params in cases:
        text = json.dumps({"label": label, "params": params}, default=repr)
        print("CASE " + text, flush=True)  # noqa: T201

        try:
            reply = probe._dispatch_guarded(method, dict(params))  # type: ignore[attr-defined]
        except Exception as exc:  # the sweep reports every failure to the parent
            print("ERR " + f"{type(exc).__name__}: {exc}"[:400], flush=True)  # noqa: T201
        else:
            print("OK " + repr(reply)[:120], flush=True)  # noqa: T201

        pump(app, 5)
        app.processEvents()  # type: ignore[attr-defined]


def _start_child(kind: str, method: str) -> subprocess.Popen[str]:
    """Start an offscreen child process that sweeps one method."""
    env = dict(
        os.environ, QT_QPA_PLATFORM="offscreen", QTPY_MCP_TOKEN="sweep", PYTHONUNBUFFERED="1"
    )
    env.setdefault("QT_QUICK_BACKEND", "software")

    return subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), "--child", kind, "--method", method],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )


def run_method(kind: str, method: str, case_timeout: float, verbose: bool) -> tuple[list[str], int]:
    """Run one method in a fresh child; returns (problems, case count)."""
    proc = _start_child(kind, method)
    lines: queue.Queue[str | None] = queue.Queue()
    stderr_lines: list[str] = []

    def read_out() -> None:
        if proc.stdout is None:
            raise RuntimeError("expected proc.stdout is not None")

        for line in proc.stdout:
            lines.put(line.rstrip("\n"))

        lines.put(None)

    def read_err() -> None:
        if proc.stderr is None:
            raise RuntimeError("expected proc.stderr is not None")

        stderr_lines.extend(line.rstrip("\n") for line in proc.stderr)

    threads = [threading.Thread(target=read_out, daemon=True)]
    threads.append(threading.Thread(target=read_err, daemon=True))

    for thread in threads:
        thread.start()

    problems: list[str] = []
    current = "<startup>"
    count = 0
    seen: set[str] = set()

    while True:
        try:
            line = lines.get(timeout=case_timeout if current != "<startup>" else 120)
        except queue.Empty:
            problems.append(f"HANG after {case_timeout}s on {current}")
            proc.kill()

            break

        if line is None:
            break

        if line.startswith("CASE "):
            current = line[5:]
            count += 1
        elif line.startswith("ERR ") and LEAK.search(line[4:]):
            key = re.sub(r"\d+", "N", line[4:100]) + current.split('"params"')[0].split(":")[-1]

            if key not in seen:
                seen.add(key)
                problems.append(f"LEAK {line[4:]!r} <- {current[:300]}")
        elif verbose and line.startswith(("OK ", "ERR ")):
            print(f"      {line[:200]}")  # noqa: T201

    code = proc.wait()

    for thread in threads:
        thread.join(timeout=5)

    if code not in (0,) and not any(p.startswith("HANG") for p in problems):
        problems.append(f"CRASH exit={code} during {current[:300]}")

    fatal = [ln for ln in stderr_lines if FATAL_STDERR.search(ln)]

    if fatal:
        problems.append(f"STDERR {fatal[0]!r} (+{len(fatal) - 1} more) near {current[:200]}")

    return problems, count


def list_methods(kind: str) -> list[str]:
    """Ask a child process for the probe's method names."""
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QTPY_MCP_TOKEN="sweep")
    env.setdefault("QT_QUICK_BACKEND", "software")
    out = subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), "--child", kind, "--list"],
        capture_output=True,
        text=True,
        env=env,
        check=True,
        timeout=120,
    )
    names: list[str] = json.loads(out.stdout.strip().splitlines()[-1])

    return names


def _parse_args() -> argparse.Namespace:
    """Read the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--child", choices=("widget", "qml"))
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--method", action="append")
    parser.add_argument("--kind", choices=("widget", "qml"), action="append")
    parser.add_argument("--case-timeout", type=float, default=20.0)
    parser.add_argument("-v", "--verbose", action="store_true")

    return parser.parse_args()


def _sweep(args: argparse.Namespace) -> int:
    """Run every requested method, print each result and count the problems."""
    failed = 0

    for kind in args.kind or ["widget", "qml"]:
        for method in args.method or [m for m in list_methods(kind) if m not in SKIP_METHODS]:
            problems, count = run_method(kind, method, args.case_timeout, args.verbose)
            status = "FAIL" if problems else "ok"
            print(f"[{kind}] {method}: {count} cases {status}", flush=True)  # noqa: T201

            for problem in problems:
                failed += 1
                print(f"    {problem}", flush=True)  # noqa: T201

    return failed


def main() -> int:
    """Sweep the probe's methods with abusive numbers and report failures."""
    args = _parse_args()

    if args.child:
        child_main(args.child, None if args.list else args.method[0])

        return 0

    failed = _sweep(args)

    print(f"{failed} problem(s)")  # noqa: T201

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
