"""Tiny launcher: run ONE QML file under a QApplication so the probe can attach.

Usage: qml_launcher.py <engine|view> <file.qml> [style] [--initial JSON] [--context N=rel.qml]

It never executes anything but the QML file it is pointed at (third-party QML is treated as
untrusted data). ``--initial`` supplies the initial properties a C++ ``main()`` would pass;
``--context Name=file.qml`` exposes a ``pragma Singleton`` file as a context object, which is
what the app's CMake-generated QML module otherwise provides.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _parse_args(argv: list[str]) -> argparse.Namespace:
    """Read the launcher's command line."""
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["engine", "view"])
    parser.add_argument("qml_file")
    parser.add_argument("style", nargs="?", default="")
    parser.add_argument("--initial", default="{}")
    parser.add_argument("--context", action="append", default=[])

    return parser.parse_args(argv[1:])


def _resolve_context(qml_file: Path, spec: str) -> tuple[str, Path]:
    """Split a ``name=relative.qml`` context spec into its name and file."""
    name, _, rel = spec.partition("=")
    path = qml_file.parent / rel

    return name, path


def main(argv: list[str]) -> int:
    """Load the QML file as an engine or view app and run it."""
    args = _parse_args(argv)
    qml_file = Path(args.qml_file).resolve()

    # NOTE: Qt is optional; importing here lets this module load without a binding.
    from PySide6.QtCore import QCoreApplication, QUrl
    from PySide6.QtQml import QQmlApplicationEngine, QQmlComponent
    from PySide6.QtQuick import QQuickView
    from PySide6.QtQuickControls2 import QQuickStyle
    from PySide6.QtWidgets import QApplication

    QCoreApplication.setOrganizationName("qtpy-mcp-realapps")
    QCoreApplication.setOrganizationDomain("realapps.invalid")
    QCoreApplication.setApplicationName(qml_file.stem)
    app = QApplication([sys.argv[0], "-platform", "offscreen"])

    if args.style:
        QQuickStyle.setStyle(args.style)

    url = QUrl.fromLocalFile(str(qml_file))
    engine = QQmlApplicationEngine()
    engine.warnings.connect(
        lambda warnings: [sys.stderr.write(f"QML: {w.toString()}\n") for w in warnings]
    )

    keep = []

    for spec in args.context:
        name, path = _resolve_context(qml_file, spec)
        text = path.read_text(encoding="utf-8").replace("pragma Singleton", "")
        component = QQmlComponent(engine)
        component.setData(text.encode(), QUrl.fromLocalFile(str(path)))
        obj = component.create()

        if component.isError():
            sys.stderr.write(f"context object {name} failed: {component.errors()}\n")

            return 3

        keep.append((component, obj))
        engine.rootContext().setContextProperty(name, obj)

    initial = json.loads(args.initial)

    if initial:
        engine.setInitialProperties(initial)

    if args.mode == "view":
        view = QQuickView()
        view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
        view.setSource(url)

        if view.status() == QQuickView.Status.Error:
            sys.stderr.write(f"QML load failed: {view.errors()}\n")

            return 3

        view.show()
    else:
        engine.load(url)

        if not engine.rootObjects():
            sys.stderr.write("QML load failed (no root objects)\n")

            return 3

    return app.exec()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
