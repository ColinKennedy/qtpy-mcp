"""Start a Qt GUI loop and wait for the parent to request a QML engine."""

import os
import sys
from pathlib import Path

from Qt import QtCore, QtGui, QtQml, QtWidgets


def main() -> int:
    """Load QML, then attach the probe once the test asks for it."""
    mode, source, control, ready = sys.argv[1:]
    app = QtWidgets.QApplication([]) if mode == "widgets" else QtGui.QGuiApplication([])
    engines: list[QtQml.QQmlApplicationEngine] = []
    gate = Path(control)

    def _advance() -> None:
        if not gate.exists():
            return

        command = gate.read_text(encoding="utf-8")

        if command == "quit":
            app.quit()
        elif command == "load" and not engines:
            engine = QtQml.QQmlApplicationEngine()
            engine.load(QtCore.QUrl.fromLocalFile(source))
            assert engine.rootObjects(), "late QML engine failed to load"
            engines.append(engine)

    timer = QtCore.QTimer()
    timer.timeout.connect(_advance)
    timer.start(20)
    Path(ready).write_text(str(os.getpid()), encoding="utf-8")

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
