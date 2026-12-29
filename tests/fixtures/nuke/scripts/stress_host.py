"""Run inside Nuke (``qt_host`` -> Tcl ``python -exec``): open the animated stress QML scene.

The test sets ``QML_FILE``, ``QML_IMPORTS``, ``HOSTING`` and ``TAG`` first. ``HOSTING`` is one of:

* ``"widget"``: a ``QQuickWidget`` window.
* ``"view"``: a ``QQuickView`` window.
* ``"panel"``: a ``QQuickWidget`` registered as a Nuke panel and shown floating.
* ``"container"``: a ``QQuickView`` in ``QWidget.createWindowContainer`` inside a dialog that also
  holds ordinary widgets.
* ``"engine"``: a ``QQmlApplicationEngine`` loading an ``ApplicationWindow``.
* ``"multi"``: three views, two quick widgets and an engine at once.

Everything stays referenced on ``__main__.stress_hosts[TAG]`` so teardown is up to the caller.
"""

import __main__

try:
    from PySide6 import QtCore, QtQml, QtQuick, QtQuickWidgets, QtWidgets
except ImportError:
    from PySide2 import QtCore, QtQml, QtQuick, QtQuickWidgets, QtWidgets


def _widget(qml_file, imports):
    # NOTE: test fixture widget; a tooltip would change what the tools under test see.
    widget = QtQuickWidgets.QQuickWidget()
    widget.engine().addImportPath(imports)
    widget.setResizeMode(QtQuickWidgets.QQuickWidget.ResizeMode.SizeRootObjectToView)
    widget.setSource(QtCore.QUrl.fromLocalFile(qml_file))
    widget.resize(820, 660)

    return widget


def _view(qml_file, imports):
    view = QtQuick.QQuickView()
    view.engine().addImportPath(imports)
    view.setResizeMode(QtQuick.QQuickView.ResizeMode.SizeRootObjectToView)
    view.setSource(QtCore.QUrl.fromLocalFile(qml_file))
    view.resize(820, 660)

    return view


def _engine(qml_file, imports):
    engine = QtQml.QQmlApplicationEngine()
    engine.addImportPath(imports)
    wrapper = qml_file.replace("stress_animated.qml", "stress_engine.qml")
    engine.load(QtCore.QUrl.fromLocalFile(wrapper))

    return engine


def _panel(qml_file, imports, tag):
    # NOTE: this module only exists inside the host application.
    from nukescripts import panels

    class StressPanel(QtWidgets.QWidget):
        def __init__(self):
            super().__init__()
            layout = QtWidgets.QVBoxLayout(self)
            layout.addWidget(QtWidgets.QLabel("stress panel " + tag))
            self.quick = _widget(qml_file, imports)
            layout.addWidget(self.quick, 1)
            layout.addWidget(QtWidgets.QPushButton("a plain button"))

    StressPanel.__module__ = "__main__"
    __main__.StressPanel = StressPanel
    holder = panels.registerWidgetAsPanel(
        "__main__.StressPanel", "Stress " + tag, "qtpymcp.stress." + tag, True
    )
    # A floating panel: docking a QQuickWidget panel into a pane with ``addToPane`` (after the
    # probe is attached through qt_host) crashed Nuke inside ``pane.add`` in this harness.
    holder.show()

    return holder


def _container(qml_file, imports):
    dialog = QtWidgets.QDialog()
    layout = QtWidgets.QVBoxLayout(dialog)
    layout.addWidget(QtWidgets.QLabel("container"))
    layout.addWidget(QtWidgets.QLineEdit("side field"))
    view = _view(qml_file, imports)
    container = QtWidgets.QWidget.createWindowContainer(view, dialog)
    container.setMinimumSize(820, 660)
    layout.addWidget(container, 1)
    layout.addWidget(QtWidgets.QPushButton("another plain button"))
    dialog.resize(860, 760)
    dialog.show()

    return [dialog, view, container]


def open_stress(qml_file, imports, hosting, tag):
    """Host the stress scene and keep it alive under ``tag``."""
    kept = getattr(__main__, "stress_hosts", {})
    __main__.stress_hosts = kept

    if hosting == "widget":
        window = _widget(qml_file, imports)
        window.show()
        kept[tag] = [window]
    elif hosting == "view":
        window = _view(qml_file, imports)
        window.show()
        kept[tag] = [window]
    elif hosting == "panel":
        kept[tag] = [_panel(qml_file, imports, tag)]
    elif hosting == "container":
        kept[tag] = _container(qml_file, imports)
    elif hosting == "engine":
        kept[tag] = [_engine(qml_file, imports)]
    elif hosting == "multi":
        items = []

        for _ in range(3):
            view = _view(qml_file, imports)
            view.show()
            items.append(view)

        for _ in range(2):
            widget = _widget(qml_file, imports)
            widget.show()
            items.append(widget)

        items.append(_engine(qml_file, imports))
        kept[tag] = items
    else:
        raise ValueError(hosting)


# Uses, or must run after, a definition above it, so it cannot move up.
open_stress(QML_FILE, QML_IMPORTS, HOSTING, TAG)  # noqa: F821  (set by the caller)  # colint: ignore[STY-004]
