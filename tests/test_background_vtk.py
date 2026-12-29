"""``qt_vtk_screenshot`` and ``qt_vtk_scene_info`` work while their window is in the background.

Skipped when VTK is not installed.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from qtpy_mcp.client import InProcessQtClient
from qtpy_mcp.probe._qt import QtWidgets

pytest.importorskip("vtkmodules.vtkRenderingCore")
qvtk = pytest.importorskip("vtkmodules.qt.QVTKRenderWindowInteractor")


class _Spied(QtWidgets.QWidget):
    def __init__(self, title: str) -> None:
        super().__init__()
        self.setWindowTitle(title)
        self.os_requests = 0

    def activateWindow(self) -> None:
        self.os_requests += 1
        super().activateWindow()

    def raise_(self) -> None:
        self.os_requests += 1
        super().raise_()


@pytest.fixture
def scene(qapp: QtWidgets.QApplication) -> Iterator[tuple[_Spied, _Spied, QtWidgets.QWidget]]:
    """Show two VTK views and a widget that holds the focus."""
    # NOTE: optional dependency, needed only on this path.
    from vtkmodules.vtkFiltersSources import vtkSphereSource
    from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper, vtkRenderer

    target, holder = _Spied("vtk target"), _Spied("holder")
    layout = QtWidgets.QVBoxLayout(target)
    view = qvtk.QVTKRenderWindowInteractor(target)
    view.setObjectName("vtk_view")
    layout.addWidget(view)
    renderer = vtkRenderer()
    sphere = vtkSphereSource()
    mapper = vtkPolyDataMapper()
    mapper.SetInputConnection(sphere.GetOutputPort())
    actor = vtkActor()
    actor.SetMapper(mapper)
    renderer.AddActor(actor)
    view.GetRenderWindow().AddRenderer(renderer)
    target.resize(300, 300)
    target.show()

    for _ in range(30):
        qapp.processEvents()

    holder.show()
    holder.activateWindow()

    for _ in range(60):
        qapp.processEvents()

    assert holder.isActiveWindow()
    target.os_requests = holder.os_requests = 0

    yield target, holder, view
    holder.close()
    target.close()


def test_vtk_tools_work_in_the_background(scene: tuple[_Spied, _Spied, QtWidgets.QWidget]) -> None:
    """VTK tools work in the background."""
    target, holder, _view = scene

    with InProcessQtClient.create() as qt:
        ref = qt.find_widget(object_name="vtk_view")["widgets"][0]["ref"]

        shot = qt.call("vtk_screenshot", ref=ref)
        info = qt.call("vtk_scene_info", ref=ref)

    assert isinstance(shot, dict) and shot["width"] > 0
    assert isinstance(info, dict) and "error" not in info
    assert 0 == target.os_requests
    assert QtWidgets.QApplication.activeWindow() is holder
