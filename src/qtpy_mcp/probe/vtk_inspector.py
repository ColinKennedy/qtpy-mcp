"""VTK/PyVista scene inspection (optional, graceful degradation if VTK unavailable)."""

from __future__ import annotations

import base64
from typing import TYPE_CHECKING

from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._qt import QtWidgets
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.reply_types import (
    VtkActorInfo,
    VtkCameraInfo,
    VtkSceneErrorReply,
    VtkSceneInfoReply,
    VtkScreenshotReply,
)
from qtpy_mcp.untyped import VtkObject

if TYPE_CHECKING:
    from qtpy_mcp.probe._qt import QtCore, QtGui

_QWidget = QtWidgets.QWidget


class VtkInspector:
    """Inspects PyVista/VTK render windows embedded in Qt."""

    def __init__(self, registry: RefRegistry) -> None:
        """Resolve refs through the given registry."""
        self._registry = registry

    def vtk_scene_info(self, ref: str) -> VtkSceneInfoReply | VtkSceneErrorReply:
        """Get VTK scene state from a widget that wraps a VTK render window."""
        widget = self._resolve(ref)
        render_window = self._get_render_window(widget)

        renderer_collection = _invoke(render_window, "GetRenderers")
        renderer = _invoke(renderer_collection, "GetFirstRenderer")

        if renderer is None:
            return {"error": "No renderer found"}

        # Camera
        camera = _invoke(renderer, "GetActiveCamera")
        camera_info: VtkCameraInfo = {}

        if camera:
            camera_info = {
                "position": list(_invoke(camera, "GetPosition") or []),
                "focal_point": list(_invoke(camera, "GetFocalPoint") or []),
                "view_up": list(_invoke(camera, "GetViewUp") or []),
                "clipping_range": list(_invoke(camera, "GetClippingRange") or []),
            }

        # Actors
        actors = _actor_infos(renderer)

        # Background
        bg = list(_invoke(renderer, "GetBackground") or [])

        size = _invoke(render_window, "GetSize") or (0, 0)

        return {
            "camera": camera_info,
            "actors": actors,
            "background": bg,
            "size": list(size),
        }

    def vtk_screenshot(self, ref: str) -> VtkScreenshotReply:
        """Capture VTK render window to base64 PNG."""
        widget = self._resolve(ref)

        # First, try QWidget.grab() which often works
        pixmap = widget.grab()

        if not pixmap.isNull():
            return _pixmap_reply(pixmap)

        # Fallback: use vtkWindowToImageFilter
        render_window = self._get_render_window(widget)
        render_window.Render()

        png_bytes = _render_window_png(render_window)
        b64 = base64.b64encode(png_bytes).decode("ascii")
        size = render_window.GetSize()

        return {"image": b64, "width": size[0], "height": size[1]}

    def _require_ref(self, ref: str) -> object:
        """Resolve a ref, rejecting an unknown one."""
        obj = self._registry.resolve(ref)

        if obj is None:
            raise ValueError(f"Ref not found: {ref}")

        return obj

    def _resolve(self, ref: str) -> _QWidget:
        obj = self._require_ref(ref)

        _quick.reject_quick(obj, ref, "a VTK widget", "Capture Quick items with qt_screenshot.")

        if not isinstance(obj, _QWidget):
            raise ValueError(f"Ref {ref} is not a QWidget")

        return obj

    def _get_render_window(self, widget: _QWidget) -> VtkObject:
        """Extract vtkRenderWindow from a PyVista or VTK Qt widget."""
        # pyvistaqt.QtInteractor
        if hasattr(widget, "GetRenderWindow"):
            window: VtkObject = widget.GetRenderWindow()

            return window

        # Try finding child with render window
        for child in widget.children():
            if hasattr(child, "GetRenderWindow"):
                child_window: VtkObject = child.GetRenderWindow()

                return child_window

        raise ValueError(f"No VTK render window found in {type(widget).__name__}")


def _invoke(obj: VtkObject | None, method_name: str) -> VtkObject | None:
    # Only None means missing; this type's truthiness is not guaranteed.
    if obj is None or not hasattr(obj, method_name):  # colint: ignore[API-006]
        return None

    method = getattr(obj, method_name)

    if not callable(method):
        return None

    result: VtkObject = method()

    return result


def _actor_info(actor: VtkObject) -> VtkActorInfo:
    """Summarize one VTK actor."""
    info: VtkActorInfo = {
        "class": type(actor).__name__,
        "visibility": bool(_invoke(actor, "GetVisibility")),
        "bounds": list(_invoke(actor, "GetBounds") or []),
    }
    mapper = _invoke(actor, "GetMapper")
    dataset = _invoke(mapper, "GetInput")

    if mapper and dataset:
        info["points"] = int(_invoke(dataset, "GetNumberOfPoints") or 0)
        info["cells"] = int(_invoke(dataset, "GetNumberOfCells") or 0)
        info["scalar_range"] = list(_invoke(mapper, "GetScalarRange") or [])

    return info


def _open_png_buffer() -> QtCore.QBuffer:
    """Create a writable Qt buffer."""
    # NOTE: a module-level import would be circular.
    from qtpy_mcp.probe._qt import QtCore as _QtC
    from qtpy_mcp.probe._qt import scoped

    buf = _QtC.QBuffer()
    buf.open(scoped(_QtC.QIODevice).OpenModeFlag.WriteOnly)

    return buf


def _pixmap_reply(pixmap: QtGui.QPixmap) -> VtkScreenshotReply:
    """Encode a pixmap as a PNG screenshot reply."""
    buf = _open_png_buffer()
    pixmap.save(buf, "PNG")
    png_bytes = bytes(buf.data())
    buf.close()
    b64 = base64.b64encode(png_bytes).decode("ascii")

    return {"image": b64, "width": pixmap.width(), "height": pixmap.height()}


def _window_image(render_window: VtkObject) -> VtkObject:
    """Return an updated image filter over the render window."""
    # NOTE: optional dependency, needed only on this path.
    from vtkmodules.vtkRenderingCore import vtkWindowToImageFilter

    w2i: VtkObject = vtkWindowToImageFilter()
    w2i.SetInput(render_window)
    w2i.Update()

    return w2i


def _written_png(image_filter: VtkObject) -> VtkObject:
    """Write the filter's image to an in-memory PNG writer."""
    # NOTE: optional dependency, needed only on this path.
    from vtkmodules.vtkIOImage import vtkPNGWriter

    writer: VtkObject = vtkPNGWriter()
    writer.SetInputConnection(image_filter.GetOutputPort())
    writer.WriteToMemoryOn()
    writer.Write()

    return writer


def _render_window_png(render_window: VtkObject) -> bytes:
    """Capture a VTK render window as PNG bytes."""
    writer = _written_png(_window_image(render_window))

    return bytes(writer.GetResult())


def _actor_infos(renderer: VtkObject) -> list[VtkActorInfo]:
    """Summarize every actor of the renderer."""
    actors: list[VtkActorInfo] = []
    actor_collection = _invoke(renderer, "GetActors")
    _invoke(actor_collection, "InitTraversal")
    actor_count = int(_invoke(actor_collection, "GetNumberOfItems") or 0)

    for _ in range(actor_count):
        actor = _invoke(actor_collection, "GetNextActor")

        if actor is None:
            break

        info = _actor_info(actor)

        actors.append(info)

    return actors
