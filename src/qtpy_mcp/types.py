"""Shared type aliases and payload shapes.

``JSON`` is the recursive type of everything that crosses the probe's JSON-RPC wire.
``JsonObject`` is an *open* mapping (genuinely dynamic keys); anything with a known set of
keys gets a ``TypedDict`` instead, so mypy checks the key names and value types.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, TypeAlias, TypedDict

from typing_extensions import NotRequired

# Do not use ``JSON`` / ``JsonObject`` in the parameters of an ``@qt_tool`` function. FastMCP turns
# those annotations into the tool's published input schema, and a recursive alias becomes
# recursive ``$ref``/``$defs`` that some MCP clients and model front-ends cannot read (a plain
# string alias does not even import: pydantic cannot resolve it). Tool parameters that carry
# arbitrary JSON stay ``Any``; everything behind them is typed.
Scalar: TypeAlias = "str | int | float | bool | None"
"""A JSON leaf value."""
JSON: TypeAlias = "str | int | float | bool | Sequence[JSON] | Mapping[str, JSON] | None"
JsonObject: TypeAlias = "dict[str, JSON]"

# The only ``Any`` outside the Qt shim: the *result* a probe returned to the MCP server and
# client. The
# probe-side TypedDicts describe each method's result, but the server/client forward them by
# method name over the wire and the formatters index them dynamically, so there is no static
# link from method name to shape. Callers that know the shape annotate the variable.
ProbeResult: TypeAlias = "Any"


class RectDict(TypedDict):
    """A rectangle in the units the producing tool documents (usually screen pixels)."""

    x: int
    y: int
    width: int
    height: int


class WidgetIssue(TypedDict):
    """One finding from the layout checker or the accessibility auditor."""

    type: str
    ref: str
    widget_class: str
    object_name: str
    severity: str
    detail: str


class IssueReport(TypedDict):
    """Issues found across the visible windows and how many widgets were scanned."""

    issues: list[WidgetIssue]
    scanned: int


class OkResult(TypedDict):
    """Minimal acknowledgement returned by actions with nothing else to report."""

    ok: bool
    error: NotRequired[str]


class ScreenshotResult(TypedDict):
    """A captured image: base64 data plus its pixel size and format."""

    image: str
    width: int
    height: int
    format: str


class RectFields(TypedDict, total=False):
    """A widget's rectangle in its window and on screen (absent if the widget was deleted)."""

    window_rect: RectDict
    screen_rect: RectDict


# ``class`` is a keyword, so the functional TypedDict form is required.
FoundWidget = TypedDict(
    "FoundWidget",
    {
        "ref": str,
        "class": str,
        "objectName": str,
        "text": str | None,
        "geometry": RectDict,
        "visible": bool,
        "enabled": bool,
        "window_rect": NotRequired[RectDict],
        "screen_rect": NotRequired[RectDict],
        # QML items only
        "kind": NotRequired[str],
        "id": NotRequired[str],
        "window": NotRequired[str],
        # added by the search that found the widget
        "score": NotRequired[float],
        "matched_field": NotRequired[str],
        "matched_value": NotRequired[str],
        # added by relation queries
        "relation": NotRequired[str],
        "gap": NotRequired[int],
        "aligned": NotRequired[bool],
        "overlap_px": NotRequired[int],
    },
)
"""A widget summary as returned by semantic and spatial searches."""


class FindResult(TypedDict):
    """Matching widgets, best first."""

    widgets: list[FoundWidget]
    count: int


def json_int(value: JSON) -> int:
    """``value`` as an int; numbers and numeric strings are accepted, anything else raises."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError(f"Expected a number, got {value!r}")
    return int(value)


def json_float(value: JSON) -> float:
    """``value`` as a float; numbers and numeric strings are accepted, anything else raises."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError(f"Expected a number, got {value!r}")
    return float(value)


def as_int(value: object, default: int = 0) -> int:
    """``value`` as an int for a Qt property read as ``object``; anything else is ``default``."""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return int(value)
    return default


def to_float(value: object) -> float:
    """``value`` (a Qt property read as ``object``) as a float; non-numbers raise ``TypeError``."""
    if isinstance(value, (int, float, str)):
        return float(value)
    raise TypeError(f"Expected a number, got {type(value).__name__}: {value!r}")


def to_int(value: object) -> int:
    """``value`` (a Qt property read as ``object``) as an int; non-numbers raise ``TypeError``."""
    if isinstance(value, (int, float)):
        return int(value)
    raise TypeError(f"Expected a number, got {type(value).__name__}: {value!r}")


def json_value(value: object) -> JSON:
    """``value`` if it is already JSON-shaped, otherwise its ``str`` (Qt values such as QColor)."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (list, tuple)):
        return [json_value(v) for v in value]
    if isinstance(value, dict):
        return {str(k): json_value(v) for k, v in value.items()}
    return str(value)


class SnapshotResult(TypedDict):
    """The widget/item tree as indented text, with how many nodes it holds."""

    tree: str
    widget_count: int
    generation: int


class ObjectTreeResult(TypedDict):
    """The full QObject tree as indented text."""

    tree: str
    count: int


class TreeItemInfo(TypedDict):
    """One row of a QTreeWidget, as listed in a snapshot."""

    ref: str
    text: str
    depth: int
    expanded: bool
    children: int


def json_object(value: Mapping[str, object]) -> JsonObject:
    """``value`` (e.g. a ``TypedDict``) as a plain JSON object."""
    return {str(k): json_value(v) for k, v in value.items()}


class RelationInfo(TypedDict, total=False):
    """How a candidate relates to the reference widget (added to its summary)."""

    relation: str
    gap: int
    aligned: bool
    overlap_px: int


class TextResult(TypedDict):
    """What ``get_text`` reads from a text-bearing widget or QML item."""

    text: str
    length: int
    line_count: int
    read_only: NotRequired[bool]
    qml: NotRequired[bool]


class QuitResult(TypedDict):
    """``qt_app_quit``: the app was asked to exit."""

    quitting: bool
    windows: int


class EmitResult(TypedDict):
    """``qt_emit_signal``: the signal that was emitted and the arguments it carried."""

    emitted: str
    args: JSON
    qml: NotRequired[bool]


class SpyStarted(TypedDict):
    """``qt_signal_spy`` start: the id to read events with."""

    spy_id: str
    signal: str
    qml: NotRequired[bool]


class SpyReport(TypedDict):
    """Events a signal spy recorded since it started (or was last cleared)."""

    spy_id: str
    signal: str
    count: int
    events: list[JsonObject]
    dropped: int


class ClipboardResult(TypedDict):
    """What the clipboard holds."""

    text: str


class SettingsDirectory(TypedDict):
    """The scratch directory the default ``QSettings`` now write into."""

    directory: str


class SettingWritten(TypedDict):
    """A setting after it was written, read back from ``QSettings``."""

    key: str
    value: JSON
    file: str


# ``class`` is a keyword, so the functional TypedDict form is required.
GraphicsResult = TypedDict(
    "GraphicsResult",
    {
        "ok": bool,
        "class": str,
        "pos": list[float],
        "selected": bool,
    },
)
"""``qt_graphics`` result: the scene item that was clicked or dragged, and where it ended up."""
