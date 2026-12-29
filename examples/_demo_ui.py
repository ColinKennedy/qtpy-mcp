"""The widgets used by the Blender and Houdini examples (plain Qt.py, no host imports)."""

from __future__ import annotations

from Qt import QtCore, QtWidgets


def _name_form(body: QtWidgets.QWidget) -> QtWidgets.QFormLayout:
    """Give the body a form with the asset name field."""
    form = QtWidgets.QFormLayout(body)
    # NOTE: demo widget for the tools to inspect; a tooltip would add noise to replies.
    label = QtWidgets.QLabel("Name goes here:")
    field = QtWidgets.QLineEdit()
    field.setObjectName("assetNameField")
    field.setPlaceholderText("e.g. hero_rig")
    label.setBuddy(field)
    form.addRow(label, field)

    return form


def _publish_form() -> QtWidgets.QWidget:
    """Build the asset name field and publish button."""
    # NOTE: demo widget for the tools to inspect; a tooltip would add noise to replies.
    body = QtWidgets.QWidget()
    form = _name_form(body)

    publish = QtWidgets.QPushButton("Publish")
    publish.setObjectName("publishButton")
    publish.setToolTip("Publish the selected asset to the shared library")
    publish.setStatusTip("Push to production")
    form.addRow(publish)

    return body


def build_window(title: str) -> QtWidgets.QMainWindow:
    """A main window with a form and a docked 'Render Queue' panel."""
    window = QtWidgets.QMainWindow()
    window.setWindowTitle(title)
    window.resize(560, 360)

    body = _publish_form()
    window.setCentralWidget(body)

    # NOTE: demo widget for the tools to inspect; a tooltip would add noise to replies.
    dock = QtWidgets.QDockWidget("Render Queue", window)
    dock.setObjectName("renderQueueDock")
    # NOTE: demo widget for the tools to inspect; a tooltip would add noise to replies.
    queue = QtWidgets.QListWidget()
    queue.addItems(["shot_010 - waiting", "shot_020 - rendering", "shot_030 - done"])
    dock.setWidget(queue)
    right = (
        getattr(QtCore.Qt, "RightDockWidgetArea", None)
        or QtCore.Qt.DockWidgetArea.RightDockWidgetArea
    )
    window.addDockWidget(right, dock)

    return window
