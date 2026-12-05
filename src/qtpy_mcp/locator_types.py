"""Locator data shapes shared by the probe, the MCP server and generated tests.

A *locator* describes a widget without using a ref. Refs (``w12``) are per-session and
change every run; a locator is plain JSON that is re-resolved against the live widget tree
each time (``resolve_locator`` probe method, ``qtpy_mcp.client.codegen.locate``).

Format (version 1)::

    {"version": 1, "kind": "widget", "strategy": "object_name", "object_name": "SaveButton"}

``kind`` names the object family the locator addresses. Only ``"widget"`` exists today. QML
items will add ``"quick"`` with strategies ``qml_id``, ``object_name``, ``text`` and
``delegate`` (``row`` + ``text`` inside a view) next to the widget ones. Nothing here has to
change for that apart from new ``strategy`` values and the fields they need, and a reader
must reject a ``kind`` or ``strategy`` it does not know.

This module is import-light (typing only) so the probe, which runs inside the target app,
and the client can both use it.
"""

from __future__ import annotations

from typing import Literal, TypedDict

__all__ = [
    "LOCATOR_VERSION",
    "Locator",
    "LocatorAttempt",
    "LocatorResult",
    "PathStep",
    "ResolveResult",
    "Stability",
    "Strategy",
]

LOCATOR_VERSION = 1

Strategy = Literal["object_name", "accessible", "text", "neighbour", "tree_path"]
Stability = Literal["high", "medium", "low"]


class PathStep(TypedDict):
    """One step of a ``tree_path``: the ``index``-th child with this class and objectName."""

    class_name: str
    object_name: str
    index: int


class Locator(TypedDict, total=False):
    """A ref-free description of one widget. Which fields are used depends on ``strategy``."""

    version: int
    kind: Literal["widget"]
    strategy: Strategy
    class_name: str
    object_name: str
    accessible_name: str
    text: str
    # neighbour: the widget is ``offset`` positions after ``anchor`` among their shared parent's
    # child widgets (negative = before). The anchor is itself a locator.
    anchor: Locator
    offset: int
    # tree_path: steps from a top-level window down to the widget.
    path: list[PathStep]


class LocatorAttempt(TypedDict):
    """How one strategy fared when the locator was generated."""

    strategy: Strategy
    usable: bool
    matches: int
    note: str


class LocatorResult(TypedDict):
    """Result of ``generate_locator``."""

    ref: str
    locator: Locator
    strategy: Strategy
    stability: Stability
    unique: bool
    match_count: int
    explanation: str
    tried: list[LocatorAttempt]


class ResolveResult(TypedDict):
    """Result of ``resolve_locator``: refs of every widget the locator matches right now."""

    count: int
    refs: list[str]
