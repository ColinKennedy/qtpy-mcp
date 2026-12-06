"""Named stand-ins for objects from third-party libraries that ship no type information.

This is the only module allowed to import ``typing.Any``. Each class below *is* ``Any`` to the
type checker (attribute access and calls are unchecked) but has its own name, so a signature says
which untyped library a value came from, and an arbitrary ``object`` cannot be passed in by
mistake. Add a class here per library; never use bare ``Any`` elsewhere.
"""

from __future__ import annotations

from typing import Any


class VtkObject(Any):  # type: ignore[misc]
    """Any object from ``vtk`` / ``vtkmodules`` / ``pyvista`` / ``pyvistaqt`` (no type stubs)."""


class BlenderObject(Any):  # type: ignore[misc]
    """Any object from Blender's ``bpy`` (no type stubs)."""


class FridaObject(Any):  # type: ignore[misc]
    """Any object from ``frida`` (no type stubs in the supported range)."""


class ProbeResult(Any):  # type: ignore[misc]
    """A decoded JSON reply from a probe RPC method.

    The reply comes from another process and each method has its own shape, so the type checker
    cannot know it. Callers that need a checked shape validate it first (``isinstance`` on a
    ``dict`` / ``list``); the many tool functions that only read a few keys use it as is.
    """
