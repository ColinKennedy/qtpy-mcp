"""Shapes of the replies the probe's RPC methods return.

Each probe method answers with a plain JSON object whose keys are fixed per method. A
``TypedDict`` here documents that shape and lets the type checker verify both the probe (which
builds the dict) and its callers (which read it). Values stay JSON-compatible so the reply can
be sent over the wire as is.

This module is import-light (typing only) so the probe, which runs inside the target app,
and the server can both use it.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TypedDict

from qtpy_mcp.json_types import JSON, JsonObject

__all__ = [
    "ActivePopupReply",
    "AnimationsReply",
    "BuddyPair",
    "ChildRef",
    "ClipboardReply",
    "DescribeLayoutReply",
    "DockInfo",
    "DockListing",
    "DockStateReply",
    "EmitSignalReply",
    "EnvironmentState",
    "FindRelativeReply",
    "FindReply",
    "FindTargetReply",
    "FindWidgetReply",
    "FoundWidget",
    "Geometry",
    "GetTextReply",
    "HighlightReply",
    "HighlightStopReply",
    "HostCommandReply",
    "HostInfoReply",
    "HostOpenPanelReply",
    "HostSelectionReply",
    "Issue",
    "IssuesReply",
    "ListWindowsReply",
    "ListedWindow",
    "MenuItemsReply",
    "MinSizeReply",
    "NeighborsReply",
    "ObjectTreeReply",
    "OccludingWidget",
    "OcclusionReply",
    "PopupSummary",
    "QuitReply",
    "RecordFrame",
    "RecordStartReply",
    "RecordStopReply",
    "RectFields",
    "RelationInfo",
    "RelativeWidget",
    "ResizeSweepReply",
    "SceneItemDetails",
    "SceneItemSummary",
    "SceneSnapshotReply",
    "ScoredWidget",
    "ScreenshotReply",
    "SetPropertyReply",
    "SettingsIsolateReply",
    "SettingsWriteReply",
    "SignalInfo",
    "SignalsReply",
    "SnapshotReply",
    "SpyReadReply",
    "SpyStartReply",
    "StubCallsReply",
    "SweepPoint",
    "ThreadCheckReply",
    "ThreadInfo",
    "ThreadWarning",
    "ToolbarInfo",
    "TraceStartReply",
    "TraceStopReply",
    "UnstubReply",
    "VtkActorInfo",
    "VtkCameraInfo",
    "VtkSceneErrorReply",
    "VtkSceneInfoReply",
    "VtkScreenshotReply",
    "WidgetDetailsReply",
    "WindowClosedReply",
    "WindowInfo",
]


class ScreenshotReply(TypedDict):
    """``screenshot``: a base64 image of a widget, item or window."""

    image: str
    width: int
    height: int
    format: str


class _HighlightReplyRequired(TypedDict):
    highlight_id: str
    ref: str


class HighlightReply(_HighlightReplyRequired, total=False):
    """``highlight``: the overlay's id, plus an annotated image when ``capture`` was true."""

    image: str
    width: int
    height: int


class _HighlightStopReplyRequired(TypedDict):
    ok: bool


class HighlightStopReply(_HighlightStopReplyRequired, total=False):
    """``highlight_stop``: ``ok`` is false (with ``error``) for an unknown overlay id."""

    error: str


class RecordStartReply(TypedDict):
    """``record_start``."""

    recording_id: str
    ref: str
    fps: float
    max_seconds: float


class RecordFrame(TypedDict):
    """One recorded frame: a base64 PNG and its time offset in seconds."""

    png: str
    t: float


class RecordStopReply(TypedDict):
    """``record_stop``: every captured frame plus how the recording ended."""

    frames: list[RecordFrame]
    width: int
    height: int
    fps: float
    truncated: bool
    error: str | None


ThreadWarning = TypedDict(
    "ThreadWarning",
    {"class": str, "object_name": str, "thread_name": str},
)
"""A widget that lives on a non-GUI thread (``class`` is a keyword, so the functional syntax)."""


class ThreadInfo(TypedDict):
    """One thread and how many QObjects / widgets live on it."""

    name: str
    id: int
    object_count: int
    widget_count: int


class ThreadCheckReply(TypedDict):
    """``thread_check``."""

    gui_thread: str | None
    threads: list[ThreadInfo]
    warnings: list[ThreadWarning]
    qthreads: list[dict[str, JSON]]


class TraceStartReply(TypedDict):
    """``trace_start``."""

    trace_id: str
    dir: str


class TraceStopReply(TypedDict):
    """``trace_stop``."""

    trace_id: str
    dir: str
    entries: int


class QuitReply(TypedDict):
    """``app_quit``."""

    quitting: bool
    windows: int


class _EmitSignalReplyRequired(TypedDict):
    emitted: str
    args: JSON


class EmitSignalReply(_EmitSignalReplyRequired, total=False):
    """``emit_signal``; ``qml`` is present (true) only for a QML signal."""

    qml: bool


class _SpyStartReplyRequired(TypedDict):
    spy_id: str
    signal: str


class SpyStartReply(_SpyStartReplyRequired, total=False):
    """``spy_start``; ``qml`` is present (true) only for a QML signal."""

    qml: bool


class SpyReadReply(TypedDict):
    """``spy_read`` / ``spy_stop``."""

    spy_id: str
    signal: str
    count: int
    events: Sequence[JSON]
    dropped: int


class SettingsIsolateReply(TypedDict):
    """``settings_isolate``."""

    directory: str


class SettingsWriteReply(TypedDict):
    """``settings_write``."""

    key: str
    value: JSON
    file: str


class ClipboardReply(TypedDict):
    """``clipboard``."""

    text: str


class UnstubReply(TypedDict):
    """``unstub``."""

    restored: int


class StubCallsReply(TypedDict):
    """``stub_calls``."""

    dialogs: list[JSON]
    network: list[JSON]


class AnimationsReply(TypedDict):
    """``animations``: each entry describes one running animation (Qt or QML)."""

    action: str
    count: int
    animations: list[JsonObject]


# ----------------------------------------------------------------- introspection
class Geometry(TypedDict):
    """A rectangle as ``x``, ``y``, ``width``, ``height`` (parent-relative or window-relative)."""

    x: int
    y: int
    width: int
    height: int


class RectFields(TypedDict, total=False):
    """``window_rect`` / ``screen_rect``; both are missing when the C++ object is gone."""

    window_rect: Geometry
    screen_rect: Geometry


class SnapshotReply(TypedDict):
    """``snapshot``: the widget tree as indented text."""

    tree: str
    widget_count: int
    generation: int


class ObjectTreeReply(TypedDict):
    """``object_tree``: the QObject tree as indented text."""

    tree: str
    count: int


_FoundWidgetBase = TypedDict(
    "_FoundWidgetBase",
    {
        "ref": str,
        "class": str,
        "objectName": str,
        "text": str | None,
        "geometry": Geometry,
        "visible": bool,
        "enabled": bool,
    },
)


class FoundWidget(_FoundWidgetBase, RectFields, total=False):
    """One ``find_widget`` match. ``kind`` (``"item"``) and ``id`` are only set for QML items."""

    kind: str
    id: str | None
    window: str


class RelationInfo(TypedDict, total=False):
    """How a ``find_relative`` match relates to the reference widget."""

    relation: str
    gap: float
    aligned: bool
    overlap_px: int


class ScoredWidget(FoundWidget, RelationInfo, total=False):
    """A ``find`` / ``find_relative`` match: the summary plus how it matched or how it relates."""

    score: float
    matched_field: str
    matched_value: str


class FindReply(TypedDict):
    """``find``: ranked matches, best first."""

    widgets: list[ScoredWidget]
    count: int


class FindTargetReply(TypedDict):
    """``find_target``: the widget to act on (``ref``/``target``), what matched, and the rest."""

    ref: str
    target: ScoredWidget
    matched: ScoredWidget
    note: str
    alternatives: list[ScoredWidget]


class FindWidgetReply(TypedDict):
    """``find_widget``."""

    widgets: list[FoundWidget]
    count: int


_ListedWindowBase = TypedDict(
    "_ListedWindowBase",
    {"class": str, "objectName": str, "size": str, "visible": bool},
)


class ListedWindow(_ListedWindowBase, total=False):
    """A top-level window; ``title``, ``kind`` and ``ref`` are only set for Quick windows."""

    title: str
    kind: str
    ref: str


class ListWindowsReply(TypedDict):
    """``list_windows``."""

    windows: list[ListedWindow]


_PopupSummaryBase = TypedDict(
    "_PopupSummaryBase",
    {"class": str, "objectName": str, "size": str},
)


class PopupSummary(_PopupSummaryBase, total=False):
    """An active popup or modal; ``ref`` and ``modal`` are only set for QML popups."""

    ref: str
    modal: bool


class _ActivePopupRequired(TypedDict):
    popup: PopupSummary | None
    modal: PopupSummary | None


class ActivePopupReply(_ActivePopupRequired, total=False):
    """``active_popup``; ``qml_popups`` is missing when no QApplication is running."""

    qml_popups: list[PopupSummary]


class _MenuItemsRequired(TypedDict):
    actions: list[JsonObject]


class MenuItemsReply(_MenuItemsRequired, total=False):
    """``menu_items``; ``qml`` is true for a QML menu."""

    qml: bool


class _WidgetRef(TypedDict):
    ref: str
    objectName: str
    opened: bool
    modal: bool


class _WindowRef(TypedDict):
    ref: str
    title: str


ChildRef = TypedDict("ChildRef", {"ref": str, "class": str})


_WidgetDetailsBase = TypedDict(
    "_WidgetDetailsBase",
    {"class": str, "objectName": str},
    total=False,
)


class WidgetDetailsReply(_WidgetDetailsBase, RectFields, total=False):
    """``widget_details`` for a widget, a QML item or a QWindow.

    Which keys are present depends on the target: ``size_hint``, ``layout`` and ``margins`` are
    widget-only; ``kind`` through ``children`` are QML-item-only; ``title`` and ``root_item``
    are QWindow-only.
    """

    kind: str
    id: str | None
    class_chain: list[str]
    geometry: Geometry
    visible: bool
    enabled: bool
    opacity: float
    z: float
    clip: bool
    declared_properties: JsonObject
    popup: _WidgetRef
    window: _WindowRef
    quick_widget: str
    children: list[ChildRef]
    title: str
    root_item: str
    size_hint: tuple[int, int]
    min_size_hint: tuple[int, int]
    size_policy: str
    layout: str
    margins: tuple[int, int, int, int]
    properties: JsonObject
    parent_chain: list[str]
    items: list[JsonObject]
    signals: list[str]
    methods: list[str]


# --------------------------------------------------------------------- spatial
RelativeWidget = ScoredWidget
"""A ``find_relative`` match: a ``ScoredWidget`` with ``relation``, ``gap`` and so on filled in."""


class FindRelativeReply(TypedDict):
    """``find_relative``: widgets related to ``reference``, best match first."""

    widgets: list[RelativeWidget]
    count: int
    relation: str
    reference: ScoredWidget


class NeighborsReply(TypedDict):
    reference: ScoredWidget
    above: RelativeWidget | None
    below: RelativeWidget | None
    left_of: RelativeWidget | None
    right_of: RelativeWidget | None


"""``neighbors``: the closest widget in each direction, or ``None``."""


class BuddyPair(TypedDict):
    """A label and the widget it is a buddy of."""

    label: str
    buddy: str


class DescribeLayoutReply(TypedDict):
    """``describe_layout``: a text map of a window plus its tab order and label/buddy pairs."""

    text: str
    rows: int
    widgets: int
    tab_order: list[str]
    buddies: list[BuddyPair]


OccludingWidget = ScoredWidget
"""A widget that covers the one ``occlusion`` was asked about."""

_OcclusionBase = TypedDict("_OcclusionBase", {"ref": str, "class": str, "z_index": int})


class OcclusionReply(_OcclusionBase, total=False):
    """``occlusion``: how much of a widget the user can actually see.

    ``reason`` is only set when the widget is hidden or has no size; the fractions are always
    there otherwise, and ``occluders`` lists up to five widgets covering it.
    """

    visible: bool
    reason: str
    fully_visible: bool
    visible_fraction: float
    covered_fraction: float
    clipped_fraction: float
    occluders: list[ScoredWidget]


# ------------------------------------------------------------ audits and widgets
class _IssueRequired(TypedDict):
    type: str
    ref: str
    widget_class: str
    object_name: str
    severity: str
    detail: str


class Issue(_IssueRequired, total=False):
    """One finding of ``audit`` or ``layout_check``; ``qml`` is true for a QML item."""

    qml: bool


class IssuesReply(TypedDict):
    """``audit`` / ``layout_check``: the findings and how many widgets or items were scanned."""

    issues: list[Issue]
    scanned: int


class SetPropertyReply(TypedDict):
    """``set_property``: whether Qt accepted the value, and the (redacted) old value."""

    ok: bool
    old_value: str


class _GetTextRequired(TypedDict):
    text: str
    length: int
    line_count: int


class GetTextReply(_GetTextRequired, total=False):
    """``get_text``; ``read_only`` is missing for widgets without ``isReadOnly()``."""

    read_only: bool
    qml: bool


# ------------------------------------------------------------------ windows
class WindowInfo(TypedDict):
    """A top-level window's position, size and state (``window`` actions, ``resize_sweep``)."""

    ref: str
    title: str
    x: int
    y: int
    width: int
    height: int
    state: list[str]
    visible: bool
    min_size_hint: list[int]


class WindowClosedReply(TypedDict):
    """``window`` with ``action="close"``."""

    closed: bool
    title: str


class _SweepPointRequired(TypedDict):
    requested: list[int]
    actual: list[int]
    constrained: bool
    issues: list[Issue]
    clipping: int


class SweepPoint(_SweepPointRequired, total=False):
    """One size tried by ``resize_sweep``; ``screenshot`` is present when images were asked for."""

    screenshot: ScreenshotReply


class ResizeSweepReply(TypedDict):
    """``resize_sweep``."""

    window: WindowInfo
    points: list[SweepPoint]


class MinSizeReply(TypedDict):
    """``find_min_size``: the smallest size that adds no clipping."""

    min_width: int
    min_height: int
    verified: bool
    start: list[int]
    preexisting_issues: int


class DockInfo(TypedDict):
    """A ``QDockWidget`` in a ``QMainWindow``."""

    ref: str
    kind: str
    title: str
    object_name: str
    floating: bool
    area: str
    tabbed_with: list[str]
    visible: bool
    width: int
    height: int


class ToolbarInfo(TypedDict):
    """A ``QToolBar`` in a ``QMainWindow``."""

    ref: str
    kind: str
    title: str
    object_name: str
    floating: bool
    area: str
    visible: bool


class DockListing(TypedDict):
    """``dock`` with ``action="list"``."""

    main_window: str
    items: list[DockInfo | ToolbarInfo]


class DockStateReply(TypedDict):
    """``dock`` with ``action="save_state"``: the encoded ``QMainWindow`` layout."""

    name: str
    state: str
    bytes: int


# ----------------------------------------------------- signals, environment, scenes
class SignalInfo(TypedDict):
    """One signal of a QObject and whether anything is connected to it."""

    name: str
    signature: str
    connected: bool | None  # None when the binding cannot tell
    receiver_count: int | None


SignalsReply = TypedDict(
    "SignalsReply",
    {"class": str, "object_name": str, "signals": list[SignalInfo]},
)
"""``signals``: every signal of a QObject (``class`` is a keyword, so functional syntax)."""


class EnvironmentState(TypedDict):
    """``environment`` / ``set_environment``: the application's font, palette and locale."""

    font_family: str
    font_point_size: float
    direction: str
    locale: str
    window_text_lightness: int
    window_lightness: int
    device_pixel_ratio: float
    modified: bool


_SceneItemSummaryBase = TypedDict(
    "_SceneItemSummaryBase",
    {"class": str, "pos": list[float], "bounds": list[float], "z": float, "visible": bool},
)


class SceneItemSummary(_SceneItemSummaryBase, total=False):
    """A ``QGraphicsItem`` in ``scene_snapshot``; ``text`` and ``data`` only when it has some."""

    text: str
    data: str


class SceneSnapshotReply(TypedDict):
    """``scene_snapshot``."""

    items: list[SceneItemSummary]


_SceneItemDetailsBase = TypedDict(
    "_SceneItemDetailsBase",
    {
        "class": str,
        "pos": list[float],
        "bounds": list[float],
        "scene_bounds": list[float],
        "z": float,
        "visible": bool,
        "enabled": bool,
        "flags": int,
        "child_count": int,
    },
)


class SceneItemDetails(_SceneItemDetailsBase, total=False):
    """``scene_item_details``; pen and brush fields depend on the item type."""

    text: str
    pen_color: str | None
    pen_width: float
    brush_color: str | None


# ------------------------------------------------------------------------ VTK
class VtkCameraInfo(TypedDict, total=False):
    """The active VTK camera; empty when the renderer has none."""

    position: list[float]
    focal_point: list[float]
    view_up: list[float]
    clipping_range: list[float]


_VtkActorBase = TypedDict(
    "_VtkActorBase",
    {"class": str, "visibility": bool, "bounds": list[float]},
)


class VtkActorInfo(_VtkActorBase, total=False):
    """A VTK actor; the point, cell and scalar fields exist only when it has a mapped dataset."""

    points: int
    cells: int
    scalar_range: list[float]


class VtkSceneInfoReply(TypedDict):
    """``vtk_scene_info``."""

    camera: VtkCameraInfo
    actors: list[VtkActorInfo]
    background: list[float]
    size: list[int]


class VtkSceneErrorReply(TypedDict):
    """``vtk_scene_info`` when the render window has no renderer."""

    error: str


class VtkScreenshotReply(TypedDict):
    """``vtk_screenshot``: a base64 PNG of the render window."""

    image: str
    width: int
    height: int


# ------------------------------------------------------------- DCC host helpers
class HostInfoReply(TypedDict):
    """``host_info``: which digital content creation app runs the probe, if any."""

    host: str | None


class _HostCommandRequired(TypedDict):
    host: str
    output: str | list[str]


class HostCommandReply(_HostCommandRequired, total=False):
    """``host_run``; ``error`` is only set by Houdini's ``hscript``."""

    error: str


class HostSelectionReply(TypedDict):
    """``host_selection``: names or paths of the selected nodes and objects."""

    host: str
    selection: list[str]


class HostOpenPanelReply(TypedDict):
    """``host_open_panel``."""

    host: str
    opened: str
