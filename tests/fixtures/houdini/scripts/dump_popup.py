"""Run inside Houdini: say where the QML demo's popup and its checkbox live.

Writes to the file named by $QTPY_OUT. Used only to explain a failing test.
"""

from PySide2 import QtGui, QtQuick, QtQuickWidgets, QtWidgets

lines = []


app = QtWidgets.QApplication.instance()
hosts = {
    id(w.quickWindow()): w for w in app.allWidgets() if isinstance(w, QtQuickWidgets.QQuickWidget)
}


def _class_name(item):
    """Return the Qt class name of ``item``."""
    return item.metaObject().className()


def tree(item, depth=0):
    """Yield ``item`` and its visual descendants with their depth."""
    yield item, depth

    for child in item.childItems():
        yield from tree(child, depth + 1)


# Uses, or must run after, a definition above it, so it cannot move up.
for window in QtGui.QGuiApplication.allWindows():  # colint: ignore[STY-004]
    if not isinstance(window, QtQuick.QQuickWindow):
        continue

    host = hosts.get(id(window))
    where = f"host {host.objectName()!r} visible={host.isVisible()}" if host else "own window"
    lines.append(f"QQuickWindow {window.objectName()!r} {where} visible={window.isVisible()}")

    for item, depth in tree(window.contentItem()):
        name = item.objectName()

        if name in ("optionsPopup", "verboseCheck", "closeOptions", "optionsButton") or (
            "PopupItem" in _class_name(item)
        ):
            lines.append(f"  {_class_name(item)} {name!r} depth={depth} visible={item.isVisible()}")

            if "PopupItem" in _class_name(item):
                lines.extend(
                    f"      child {_class_name(c)} {c.objectName()!r}" for c in item.childItems()
                )

# Uses, or must run after, a definition above it, so it cannot move up.
with open(  # colint: ignore[STY-004]
    __import__("hou").getenv("QTPY_OUT"), "w", encoding="utf-8"
) as out:
    out.write("\n".join(lines) or "no quick windows")
