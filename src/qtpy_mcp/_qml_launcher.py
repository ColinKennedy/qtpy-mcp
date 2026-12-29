"""Run one ``.qml`` file under a Qt application so the probe can drive it.

Started by ``qt_launch(qml=...)`` and ``qtpy_mcp.client.launcher.launch_qml_and_wait`` as
``python -m qtpy_mcp._qml_launcher <engine|view> <file.qml> [--initial JSON]
[--context Name=file.qml ...]``. It runs nothing but the QML file it is pointed at.

The probe is installed only after the QML loaded, so an app that registers has loaded. A
load error is written to stderr and ends the process with a non-zero code, which the
caller reports together with this output:

* ``EXIT_USAGE`` (2): bad arguments, missing file or invalid ``--initial`` JSON.
* ``EXIT_LOAD`` (3): the QML (or a ``--context`` file) failed to load.
* ``EXIT_NO_QUICK`` (4): QtQuick is not installed for the selected binding.

QtQuick is imported lazily, inside :func:`main`, so importing this module needs no QtQuick.
"""

from __future__ import annotations

import argparse
import importlib
import json
import sys
from pathlib import Path

__all__ = ["EXIT_LOAD", "EXIT_NO_QUICK", "EXIT_USAGE", "main"]

EXIT_USAGE = 2
EXIT_LOAD = 3
EXIT_NO_QUICK = 4


def _err(text: str) -> None:
    sys.stderr.write(text.rstrip("\n") + "\n")
    sys.stderr.flush()


def _enum(owner: object, scope: str, name: str) -> object:
    """``owner.<scope>.<name>`` (Qt6, PyQt6) or the flat ``owner.<name>`` (Qt5 bindings)."""
    scoped = getattr(owner, scope) if hasattr(owner, scope) else None

    if scoped is not None and hasattr(scoped, name):
        return getattr(scoped, name)

    if not hasattr(owner, name):
        raise AttributeError(f"{type(owner).__name__} has no attribute {name!r}")

    return getattr(owner, name)


def _parse_initial(text: str) -> dict[str, object]:
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"--initial is not valid JSON: {exc}") from exc

    if not isinstance(value, dict):
        raise ValueError("--initial must be a JSON object of property names to values")

    return value


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="qtpy_mcp._qml_launcher")
    parser.add_argument("mode", choices=["engine", "view"])
    parser.add_argument("qml_file")
    parser.add_argument("--initial", default="{}")
    parser.add_argument("--context", action="append", default=[])

    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:  # argparse already wrote its usage message to stderr
        return EXIT_USAGE if exc.code else 0

    qml_file = Path(args.qml_file).resolve()

    if not qml_file.is_file():
        _err(f"QML file not found: {qml_file}")

        return EXIT_USAGE

    try:
        initial = _parse_initial(args.initial)
    except ValueError as exc:
        _err(str(exc))

        return EXIT_USAGE

    # NOTE: Qt is optional; importing here lets this module load without a binding.
    import Qt  # Qt.py selects the binding (QT_PREFERRED_BINDING), as the probe does

    binding = str(Qt.__binding__)

    try:
        qml = importlib.import_module(f"{binding}.QtQml")
        quick = importlib.import_module(f"{binding}.QtQuick")
    except ImportError as exc:
        _err(f"QtQuick is not installed for {binding}, cannot run {qml_file.name}: {exc}")

        return EXIT_NO_QUICK

    core = importlib.import_module(f"{binding}.QtCore")
    widgets = importlib.import_module(f"{binding}.QtWidgets")

    core.QCoreApplication.setApplicationName(qml_file.stem)
    app = widgets.QApplication([sys.argv[0]])
    engine = qml.QQmlApplicationEngine()

    def on_warnings(warnings: list[object]) -> None:
        for warning in warnings:
            _err(f"QML: {warning.toString()}")  # type: ignore[attr-defined]

    engine.warnings.connect(on_warnings)
    engine.quit.connect(app.quit)

    # Each Name=file.qml becomes a context property (a "pragma Singleton" line is dropped so
    # the file can be instantiated); the objects are kept alive until the app exits.
    keep = []

    for spec in args.context:
        name, sep, rel = spec.partition("=")

        if not sep or not name or not rel:
            _err(f"--context must look like Name=file.qml, got {spec!r}")

            return EXIT_USAGE

        path = qml_file.parent / rel

        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            _err(f"QML load failed: context file {name}={rel} cannot be read: {exc}")

            return EXIT_LOAD

        component = qml.QQmlComponent(engine)
        component.setData(
            text.replace("pragma Singleton", "").encode(), core.QUrl.fromLocalFile(str(path))
        )
        obj = component.create()

        if component.isError() or obj is None:
            errors = "; ".join(e.toString() for e in component.errors())
            _err(f"QML load failed: context object {name} ({path}): {errors}")

            return EXIT_LOAD

        keep.append((component, obj))
        engine.rootContext().setContextProperty(name, obj)

    url = core.QUrl.fromLocalFile(str(qml_file))
    view = None

    if args.mode == "view":
        view = quick.QQuickView(engine, None)
        view.setResizeMode(_enum(quick.QQuickView, "ResizeMode", "SizeRootObjectToView"))

        if initial:
            if not hasattr(view, "setInitialProperties"):
                _err("mode='view' with initial needs Qt 6.4 or newer; use mode='engine'")

                return EXIT_USAGE

            view.setInitialProperties(initial)

        view.setSource(url)

        if view.errors() or view.rootObject() is None:
            details = "; ".join(e.toString() for e in view.errors()) or "no root object"
            _err(f"QML load failed: {qml_file}: {details}")

            return EXIT_LOAD

        view.show()
    else:
        if initial:
            engine.setInitialProperties(initial)

        engine.load(url)

        if not engine.rootObjects():
            _err(f"QML load failed: {qml_file}: no root object was created (see errors above)")

            return EXIT_LOAD

    # NOTE: Qt is optional; this module must load without it.
    from qtpy_mcp import probe

    if probe.install() is None:
        _err("qtpy-mcp probe could not start, so this app cannot be driven")

        return EXIT_LOAD

    run = app.exec if hasattr(app, "exec") else app.exec_  # PySide2 (Qt5) only has exec_

    return int(run())


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
