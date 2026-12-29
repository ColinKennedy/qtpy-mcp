"""Named stand-ins for objects from third-party libraries that ship no type information.

This is the only module allowed to import ``typing.Any``. Each class below *is* ``Any`` to the
type checker (attribute access and calls are unchecked) but has its own name, so a signature says
which untyped library a value came from, and an arbitrary ``object`` cannot be passed in by
mistake. Add a class here per library; never use bare ``Any`` elsewhere.

At run time they are plain classes: ``typing.Any`` cannot be subclassed before Python 3.11.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any, TypeAlias, TypeVar

_R = TypeVar("_R")

#: A callable of any signature. ``...`` is an explicit ``Any`` to mypy, so it is spelled once here.
AnyCallable: TypeAlias = Callable[..., object]  # type: ignore[explicit-any]
#: Like :data:`AnyCallable`, keeping the result type (for example a ``TypedDict`` class).
Factory: TypeAlias = Callable[..., _R]  # type: ignore[explicit-any]

if TYPE_CHECKING:

    class VtkObject(Any):  # type: ignore[misc, explicit-any]
        """Any object from ``vtk`` / ``vtkmodules`` / ``pyvista`` / ``pyvistaqt``."""

    class BlenderObject(Any):  # type: ignore[misc, explicit-any]
        """Any object from Blender's ``bpy`` (no type stubs)."""

    class ProbeResult(Any):  # type: ignore[misc, explicit-any]
        """A decoded JSON reply from a probe RPC method.

        The reply comes from another process and each method has its own shape, so the type
        checker cannot know it. Callers that need a checked shape validate it first.
        """

else:

    class VtkObject:
        """See the ``TYPE_CHECKING`` branch."""

    class BlenderObject:
        """See the ``TYPE_CHECKING`` branch."""

    class ProbeResult:
        """See the ``TYPE_CHECKING`` branch."""
