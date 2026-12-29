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
    "ActionabilityReport",
    "ActivePopupReply",
    "AnimationInfo",
    "AnimationsReply",
    "AnnotatedScreenshotReply",
    "BaselineSaveReply",
    "BatchReply",
    "BatchResult",
    "BuddyPair",
    "ChildRef",
    "ClipboardReply",
    "ContainerReply",
    "DescribeLayoutReply",
    "DialogInfo",
    "DiffReply",
    "DockInfo",
    "DockListing",
    "DockStateReply",
    "DropOutcome",
    "EmitSignalReply",
    "EnvironmentState",
    "ExpandedRow",
    "ExpectReply",
    "FindRelativeReply",
    "FindReply",
    "FindTargetReply",
    "FindWidgetReply",
    "FlickValues",
    "FoundWidget",
    "Geometry",
    "GetTextReply",
    "GraphicsReply",
    "HighlightReply",
    "HighlightStopReply",
    "HostCommandReply",
    "HostInfoReply",
    "HostOpenPanelReply",
    "HostSelectionReply",
    "HostWindowInfo",
    "InputReply",
    "InstanceDescription",
    "InstanceInfoReply",
    "InvokeResult",
    "Issue",
    "IssuesReply",
    "ItemViewReply",
    "LegendEntry",
    "ListWindowsReply",
    "ListedWindow",
    "MenuAction",
    "MenuEntry",
    "MenuItemsReply",
    "MenuLabel",
    "MenuOutcome",
    "MenuPathReply",
    "MessagesReply",
    "MethodInfo",
    "MinSizeReply",
    "NeighborsReply",
    "ObjectTreeReply",
    "OccludingWidget",
    "OcclusionReply",
    "PaintTimeReply",
    "PopupClickReply",
    "PopupInfo",
    "PopupSummary",
    "PropertyInfo",
    "QmlItem",
    "QmlItemsReply",
    "QmlPropertyReply",
    "QmlViewCell",
    "QmlViewCountReply",
    "QmlViewEditReply",
    "QmlViewFindReply",
    "QmlViewMatch",
    "QmlViewReadReply",
    "QmlViewSelectReply",
    "QmlViewSelectedReply",
    "QtMessage",
    "QuitReply",
    "RecordFrame",
    "RecordStartReply",
    "RecordStopReply",
    "RectFields",
    "RelationInfo",
    "RelativeWidget",
    "ResizeSweepReply",
    "RowInfo",
    "SceneItemDetails",
    "SceneItemSummary",
    "SceneSnapshotReply",
    "ScoredWidget",
    "ScreenshotReply",
    "ScrollBarInfo",
    "SetPropertyReply",
    "SetValueExtra",
    "SetValueReply",
    "SettingsIsolateReply",
    "SettingsReadReply",
    "SettingsWriteReply",
    "SignalInfo",
    "SignalsReply",
    "SnapshotReply",
    "SpyReadReply",
    "SpyStartReply",
    "StatsReply",
    "StatusReply",
    "StubCallsReply",
    "StubDialogsReply",
    "StubNetworkReply",
    "SweepPoint",
    "TargetInfo",
    "ThreadCheckReply",
    "ThreadInfo",
    "ThreadWarning",
    "ToolbarInfo",
    "TooltipReply",
    "TraceCaptureReply",
    "TraceEntry",
    "TraceStartReply",
    "TraceStopReply",
    "TreeItemInfo",
    "TriggerActionReply",
    "UnstubReply",
    "ViewCountReply",
    "ViewEditReply",
    "ViewExpandAllReply",
    "ViewExpandReply",
    "ViewFindReply",
    "ViewReadReply",
    "ViewSelectedReply",
    "ViewSortReply",
    "VtkActorInfo",
    "VtkCameraInfo",
    "VtkSceneErrorReply",
    "VtkSceneInfoReply",
    "VtkScreenshotReply",
    "WaitReply",
    "WaitUntilReply",
    "WidgetDetailsReply",
    "WindowClosedReply",
    "WindowInfo",
]


ThreadWarning = TypedDict(
    "ThreadWarning",
    {"class": str, "object_name": str, "thread_name": str},
)
"""A widget that lives on a non-GUI thread (``class`` is a keyword, so the functional syntax)."""


AnimationInfo = TypedDict(
    "AnimationInfo",
    {
        "class": str,
        "object_name": str,
        "state": str,
        "current_ms": int | None,
        "total_ms": int,
        "qml": bool,
    },
    total=False,
)
"""One animation; ``qml`` is true for a QML ``Animation`` (which has no ``current_ms``)."""


_FoundWidgetBase = TypedDict(
    "_FoundWidgetBase",
    {
        "ref": str,
        "class": str,
        "objectName": str,
        "text": str | None,
        "geometry": "Geometry",
        "visible": bool,
        "enabled": bool,
    },
)


_ListedWindowBase = TypedDict(
    "_ListedWindowBase",
    {"class": str, "objectName": str, "size": str, "visible": bool},
)


_PopupSummaryBase = TypedDict(
    "_PopupSummaryBase",
    {"class": str, "objectName": str, "size": str},
)


ChildRef = TypedDict("ChildRef", {"ref": str, "class": str})


_WidgetDetailsBase = TypedDict(
    "_WidgetDetailsBase",
    {"class": str, "objectName": str},
    total=False,
)

_OcclusionBase = TypedDict("_OcclusionBase", {"ref": str, "class": str, "z_index": int})


SignalsReply = TypedDict(
    "SignalsReply",
    {"class": str, "object_name": str, "signals": "list[SignalInfo]"},
)
"""``signals``: every signal of a QObject (``class`` is a keyword, so functional syntax)."""


_SceneItemSummaryBase = TypedDict(
    "_SceneItemSummaryBase",
    {"class": str, "pos": list[float], "bounds": list[float], "z": float, "visible": bool},
)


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


_VtkActorBase = TypedDict(
    "_VtkActorBase",
    {"class": str, "visibility": bool, "bounds": list[float]},
)


# ------------------------------------------------------------------ item views
_TargetRequired = TypedDict("_TargetRequired", {"class": str})
_TargetOptional = TypedDict(
    "_TargetOptional",
    {
        "ref": str,
        "object_name": str,
        "text": str,
        "point": list[float],
        "global": list[int],
    },
    total=False,
)


_QmlViewCountBase = TypedDict(
    "_QmlViewCountBase",
    {"rows": int, "class": str, "qml": bool, "columns": int},
)


_InputOptional = TypedDict(
    "_InputOptional",
    {
        "action": str,
        "kind": str,
        "input_mode": str,
        "method": str,
        "qml": bool,
        "target": "TargetInfo",
        "source": "TargetInfo",
        "received_by": "TargetInfo",
        "focus": "TargetInfo | None",
        "active_window": str | None,
        "focus_confirmed": bool,
        "render_surface": str,
        "host_window": "HostWindowInfo",
        "requested": "TargetInfo",
        "path": "list[TargetInfo]",
        "forced_despite": list[str],
        "chose": list[str],
        "pending": bool,
        "note": str,
        "typed": int,
        "keys": list[str],
        "before": "FlickValues | None",
        "after": "FlickValues | None",
        "scrolled": bool,
        "control": str,
        "value_before": float,
        "value_after": float,
        "count": int,
        "from": list[float],
        "to": list[float],
        "at": list[float],
        "sizes": list[int],
        "items": JsonObject,
        "drag_started": bool | None,
        "dropped": bool,
        "accepted": bool,
        "mime_formats": list[str],
        "removed_source_rows": int,
        "source_deleted": bool,
        "target_deleted": bool,
    },
    total=False,
)


_PopupInfoBase = TypedDict(
    "_PopupInfoBase",
    {
        "kind": str,
        "ref": str,
        "class": str,
        "object_name": str,
        "visible": bool,
        "modal": bool,
        "opened": bool,
        "buttons": list[str],
    },
)


_SetValueOptional = TypedDict(
    "_SetValueOptional",
    {
        "class": str,
        "old": JSON,
        "new": JSON,
        "min": int | float,
        "max": int | float,
        "index": int,
        "checked": bool,
        "text": str,
        "current": int,
        "value": JSON,
        "qml": bool,
    },
    total=False,
)


_ContainerOptional = TypedDict(
    "_ContainerOptional",
    {
        "ok": bool,
        "class": str,
        "tabs": list[str],
        "pages": list[str],
        "current": int,
        "label": str,
        "title": str,
        "checkable": bool,
        "checked": bool,
        "h": "ScrollBarInfo",
        "v": "ScrollBarInfo",
        "x": float,
        "y": float,
        "max_x": float,
        "max_y": float,
        "count": int,
        "qml": bool,
    },
    total=False,
)


_DialogRequired = TypedDict(
    "_DialogRequired",
    {
        "kind": str,
        "ref": str,
        "class": str,
        "title": str,
        "modal": bool,
        "visible": bool,
    },
)


LegendEntry = TypedDict(
    "LegendEntry",
    {"n": int, "ref": str, "class": str, "objectName": str, "text": str},
)
"""One numbered box of an annotated screenshot."""


GraphicsReply = TypedDict(
    "GraphicsReply",
    {"ok": bool, "class": str, "pos": list[float], "selected": bool},
)

_QmlItemBase = TypedDict(
    "_QmlItemBase",
    {
        "ref": str,
        "class": str,
        "objectName": str,
        "id": str | None,
        "x": float,
        "y": float,
        "width": float,
        "height": float,
        "visible": bool,
        "enabled": bool,
    },
)


_QmlPropertyBase = TypedDict("_QmlPropertyBase", {"ref": str, "class": str})


class _ScreenshotReplyRequired(TypedDict):
    image: str
    width: int
    height: int
    format: str


class ScreenshotReply(_ScreenshotReplyRequired, total=False):
    """``screenshot``: a base64 image of a widget, item or window.

    ``capture_method`` is ``"render"`` (Qt painted the widget) or ``"screen"`` (the Qt
    render was entirely black for a visible top-level window, so the on-screen pixels
    were captured instead; they include anything overlapping that window).
    """

    capture_method: str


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


class _ClipboardRequired(TypedDict):
    text: str


class ClipboardReply(_ClipboardRequired, total=False):
    """``clipboard``; ``truncated`` (with the full ``length``) is set when ``text`` was cut."""

    length: int
    truncated: bool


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
    animations: list[AnimationInfo]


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


class _SnapshotReplyRequired(TypedDict):
    tree: str
    widget_count: int
    generation: int


class SnapshotReply(_SnapshotReplyRequired, total=False):
    """``snapshot``: the widget tree as indented text.

    ``truncated`` is ``True`` when the walk hit its time budget on a very large scene; the tree
    then ends with a note line and covers only the part visited before the deadline.
    """

    truncated: bool


class ObjectTreeReply(TypedDict):
    """``object_tree``: the QObject tree as indented text."""

    tree: str
    count: int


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


# --------------------------------------------------------------------- spatial
# Uses, or must run after, a definition above it, so it cannot move up.
RelativeWidget = ScoredWidget  # colint: ignore[STY-004]
# A ``find_relative`` match: a ``ScoredWidget`` with ``relation``, ``gap`` and so on filled in.


# Uses, or must run after, a definition above it, so it cannot move up.
OccludingWidget = ScoredWidget  # colint: ignore[STY-004]
# A widget that covers the one ``occlusion`` was asked about.


class _FindReplyRequired(TypedDict):
    widgets: list[ScoredWidget]
    count: int


class FindReply(_FindReplyRequired, total=False):
    """``find``: ranked matches, best first.

    ``truncated`` is ``True`` when the scan hit its time budget on a very large scene, so the
    list covers only the part of the tree visited before the deadline.
    """

    truncated: bool


class FindTargetReply(TypedDict):
    """``find_target``: the widget to act on (``ref``/``target``), what matched, and the rest."""

    ref: str
    target: ScoredWidget
    matched: ScoredWidget
    note: str
    alternatives: list[ScoredWidget]


class _FindWidgetReplyRequired(TypedDict):
    widgets: list[FoundWidget]
    count: int


class FindWidgetReply(_FindWidgetReplyRequired, total=False):
    """``find_widget``; ``truncated`` is ``True`` when the scan hit its time budget."""

    truncated: bool


class ListedWindow(_ListedWindowBase, total=False):
    """A top-level window; ``title``, ``kind`` and ``ref`` are only set for Quick windows."""

    title: str
    kind: str
    ref: str


class ListWindowsReply(TypedDict):
    """``list_windows``."""

    windows: list[ListedWindow]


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
    actions: list[MenuEntry]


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
    items: list[TreeItemInfo]
    signals: list[str]
    methods: list[str]


class _FindRelativeReplyRequired(TypedDict):
    widgets: list[RelativeWidget]
    count: int
    relation: str
    reference: ScoredWidget


class FindRelativeReply(_FindRelativeReplyRequired, total=False):
    """``find_relative``: widgets related to ``reference``, best match first.

    ``truncated`` is ``True`` when the scan hit its time budget on a very large scene.
    """

    truncated: bool


class _NeighborsReplyRequired(TypedDict):
    reference: ScoredWidget
    above: RelativeWidget | None
    below: RelativeWidget | None
    left_of: RelativeWidget | None
    right_of: RelativeWidget | None


class NeighborsReply(_NeighborsReplyRequired, total=False):
    """``neighbors``: the closest widget in each direction, or ``None``.

    ``truncated`` is ``True`` when the scan hit its time budget on a very large scene.
    """

    truncated: bool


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


class _IssuesReplyRequired(TypedDict):
    issues: list[Issue]
    scanned: int


class IssuesReply(_IssuesReplyRequired, total=False):
    """``audit`` / ``layout_check``: the findings and how many widgets or items were scanned.

    ``truncated`` is ``True`` when the scan stopped early (issue cap or time budget); ``issues``
    then lists only the first findings.
    """

    truncated: bool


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
    truncated: bool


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


class SceneItemSummary(_SceneItemSummaryBase, total=False):
    """A ``QGraphicsItem`` in ``scene_snapshot``; ``text`` and ``data`` only when it has some."""

    text: str
    data: str


class SceneSnapshotReply(TypedDict):
    """``scene_snapshot``."""

    items: list[SceneItemSummary]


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


class TargetInfo(_TargetRequired, _TargetOptional):
    """A widget, QML item or window as an input action saw it.

    ``ref`` and ``object_name`` are missing only when the target is a bare window; ``text`` is the
    (redacted, truncated) text it shows; ``point`` and ``global`` are where the event landed.
    """


class RowInfo(TypedDict):
    """One row of a model view: its path from the root and the text of every cell."""

    path: list[int]
    cells: list[JSON]
    text: JSON


class ViewCountReply(TypedDict):
    """``item_view`` ``count``."""

    rows: int
    total_rows: int
    columns: int


class ViewReadReply(TypedDict):
    """``item_view`` ``read``."""

    headers: list[JSON]
    total_rows: int
    truncated: bool
    rows: list[RowInfo]


class ViewFindReply(TypedDict):
    """``item_view`` ``find``."""

    count: int
    matches: list[RowInfo]


class ViewSelectedReply(TypedDict):
    """``item_view`` ``select`` / ``selected``."""

    count: int
    rows: list[RowInfo]
    current: list[int] | None


class ViewExpandAllReply(TypedDict):
    """``item_view`` ``expand`` / ``collapse`` with ``all=True``."""

    ok: bool
    all: bool


class ExpandedRow(TypedDict):
    """A tree row and whether it is now expanded."""

    path: list[int]
    expanded: bool


class ViewExpandReply(TypedDict):
    """``item_view`` ``expand`` / ``collapse`` on specific rows."""

    ok: bool
    rows: list[ExpandedRow]


class ViewEditReply(TypedDict):
    """``item_view`` ``edit``."""

    ok: bool
    path: list[int]
    column: int
    old: JSON
    new: JSON


class ViewSortReply(TypedDict):
    """``item_view`` ``sort``: the first few values of the sorted column."""

    ok: bool
    column: int
    order: str
    first_values: list[JSON]


class QmlViewCountReply(_QmlViewCountBase):
    """``item_view`` ``count`` on a QML view."""


class _QmlViewReadOptional(TypedDict, total=False):
    note: str


class QmlViewReadReply(_QmlViewReadOptional):
    """``item_view`` ``read`` on a QML view; ``note`` explains an integer model."""

    rows: list[JSON]
    total: int
    qml: bool


class QmlViewMatch(TypedDict):
    """A QML view row whose text matched."""

    row: int
    text: str


class QmlViewCell(TypedDict):
    """One selected cell of a ``TableView``, in its model's row and column."""

    row: int
    column: int


class _QmlViewFindOptional(TypedDict, total=False):
    source: str
    note: str
    searched: int
    truncated: bool


class QmlViewFindReply(_QmlViewFindOptional):
    """``item_view`` ``find`` on a QML view.

    ``truncated`` is set (with ``searched``, the number of rows looked at) when the view has more
    rows than the search covers, so zero matches does not prove the text is absent.
    """

    count: int
    matches: list[QmlViewMatch]
    qml: bool


class _QmlViewSelectedOptional(TypedDict, total=False):
    selected: list[QmlViewCell]


class QmlViewSelectedReply(_QmlViewSelectedOptional):
    """``item_view`` ``selected`` on a QML view.

    ``current_index`` is ``None`` for a ``TableView``; its ``selectionModel`` (when it has one)
    is reported as ``selected``.
    """

    current_index: int | None
    qml: bool


class _QmlViewSelectOptional(TypedDict, total=False):
    selected: bool


class QmlViewSelectReply(_QmlViewSelectOptional):
    """``item_view`` ``select`` on a QML view.

    ``selected`` is whether the cell is in the ``TableView``'s ``selectionModel`` afterwards.
    """

    ok: bool
    qml: bool
    delegate: TargetInfo
    current_index: JSON


class QmlViewEditReply(TypedDict):
    """``item_view`` ``edit`` on a QML view."""

    ok: bool
    qml: bool


# Uses, or must run after, a definition above it, so it cannot move up.
ItemViewReply = (  # colint: ignore[STY-004]
    ViewCountReply
    | ViewReadReply
    | ViewFindReply
    | ViewSelectedReply
    | ViewExpandAllReply
    | ViewExpandReply
    | ViewEditReply
    | ViewSortReply
    | QmlViewCountReply
    | QmlViewReadReply
    | QmlViewFindReply
    | QmlViewSelectedReply
    | QmlViewSelectReply
    | QmlViewEditReply
)
# Uses, or must run after, a definition above it, so it cannot move up.
# Every reply ``item_view`` can give, by action and by widget or QML view.


class ScrollBarInfo(TypedDict):
    """One scroll bar of a scroll area."""

    value: int
    min: int
    max: int


class FlickValues(TypedDict):
    """A scrollable's position and its maximum, in pixels."""

    x: float
    y: float
    max_x: float
    max_y: float


# ----------------------------------------------------------------- input events
class HostWindowInfo(TypedDict):
    """The visible top-level window hosting a ``QQuickWidget``: its title and native handle."""

    title: str
    handle: int


class _InputRequired(TypedDict):
    ok: bool


class InputReply(_InputRequired, _InputOptional):
    """Reply of a mouse, keyboard, scroll, drag, drop or focus action.

    These methods share one vocabulary and each fills in the subset that applies: ``ok`` is
    always there; ``target``/``source``/``received_by`` say what the event reached;
    ``forced_despite`` lists the actionability problems that ``force=True`` skipped.
    """


class _ActionabilityRequired(TypedDict):
    actionable: bool
    problems: list[str]


class ActionabilityReport(_ActionabilityRequired, total=False):
    """Why a click on a QML item would (not) reach it; ``covered_by`` names the item on top."""

    covered_by: TargetInfo


class DropOutcome(TypedDict, total=False):
    """What a synthetic drop between two views did."""

    accepted: bool
    dropped: bool
    removed_source_rows: int
    mime_formats: list[str]


class MenuOutcome(TypedDict, total=False):
    """What a context-menu request produced: still pending, or the entries that were chosen."""

    pending: bool
    note: str
    chose: list[str]


class WaitReply(TypedDict):
    """``wait_for``: the condition held after ``elapsed_ms``."""

    ok: bool
    elapsed_ms: int


class TriggerActionReply(TypedDict):
    """``trigger_action``."""

    ok: bool
    action_text: str


class _TooltipRequired(TypedDict):
    text: str
    tooltip: str
    status_tip: str


class TooltipReply(_TooltipRequired, total=False):
    """``read_hint`` for a tooltip; ``qml`` is true for a QML item."""

    qml: bool


class SetValueExtra(TypedDict, total=False):
    """Widget-specific extras of a ``set_value`` reply."""

    index: int
    min: int | float
    max: int | float


class PopupInfo(_PopupInfoBase, total=False):
    """A QML Popup, Dialog or Menu; ``title`` is set when it has one."""

    title: str


class _PopupClickRequired(TypedDict):
    ok: bool
    kind: str
    visible: bool


class PopupClickReply(_PopupClickRequired, total=False):
    """A dialog or popup was accepted or rejected; ``clicked`` is the button that was pressed."""

    clicked: str | None
    result: int
    selected: list[str]
    color: str
    value: JSON


class _MenuEntryRequired(TypedDict):
    text: str
    enabled: bool
    separator: bool


class MenuEntry(_MenuEntryRequired, total=False):
    """One entry of a menu; ``checked`` only for checkable ones, ``submenu`` only in QML."""

    checked: bool
    submenu: bool


class MenuPathReply(TypedDict, total=False):
    """``menu_path`` (QML): the walked path and either the menu's ``items`` or one entry."""

    ok: bool
    path: list[str]
    items: Sequence[MenuEntry | MenuAction | MenuLabel]
    text: str
    enabled: bool
    separator: bool
    checkable: bool
    checked: bool
    submenu: bool
    shortcut: str


class MenuLabel(TypedDict):
    """A top-level QML menu, listed by title."""

    text: str


class MenuAction(TypedDict):
    """A ``QAction`` of a widget menu as ``menu_path`` reports it."""

    text: str
    enabled: bool
    checkable: bool
    checked: bool
    submenu: bool
    shortcut: str


class StatusReply(TypedDict):
    """``read_hint`` for the status bar."""

    text: str
    widgets: list[str]
    visible: bool


class _SetValueRequired(TypedDict):
    ok: bool


class SetValueReply(_SetValueRequired, _SetValueOptional):
    """``set_value``: what the control held before and after; the rest depends on the control."""


class ContainerReply(_ContainerOptional):
    """``container``: tabs, pages, group boxes and scroll areas.

    ``info`` reports the state, ``select`` and ``toggle`` the new one and ``scroll`` the new
    position; which keys are present depends on the widget and the action.
    """


class _DialogOptional(TypedDict, total=False):
    text: str
    informative_text: str
    detailed_text: str
    buttons: list[str]
    directory: str
    selected: list[str]
    name_filters: list[str]
    color: str
    font_family: str
    font_size: float
    label: str
    value: int | float | str


class DialogInfo(_DialogRequired, _DialogOptional):
    """A widget dialog; the extra keys depend on its kind (message box, file, colour, ...)."""


# ------------------------------------------------- evidence, timing and traces
class _DiffRequired(TypedDict):
    match: bool
    diff_ratio: float
    width: int
    height: int


class DiffReply(_DiffRequired, total=False):
    """``visual_diff`` / pixel diff of two images.

    A size mismatch gives ``error`` and no counts; a first run gives the ``baseline_*`` fields
    and no counts either.
    """

    error: str
    diff_pixel_count: int
    total_pixels: int
    tolerance: float
    pixel_threshold: int
    diff_image: str
    name: str
    baseline_path: str
    baseline_created: bool
    baseline_updated: bool


class BaselineSaveReply(TypedDict):
    """``visual_baseline_save``."""

    name: str
    path: str
    width: int
    height: int


class _TraceEntryRequired(TypedDict):
    seq: int
    label: str
    phase: str
    image: str
    width: int
    height: int
    timestamp: float


class TraceEntry(_TraceEntryRequired, total=False):
    """One capture in a trace; the tree fields exist when the widget tree was saved too."""

    tree: str
    widget_count: int


class TraceCaptureReply(TraceEntry):
    """``trace_capture``: the new entry and the trace it belongs to."""

    trace_id: str


class _AnnotatedScreenshotRequired(ScreenshotReply):
    legend: list[LegendEntry]


class AnnotatedScreenshotReply(_AnnotatedScreenshotRequired, total=False):
    """``screenshot_annotated``: the image plus the legend (number -> ref).

    ``truncated`` is ``True`` when the scan for items to number hit its time budget.
    """

    truncated: bool


class StatsReply(TypedDict):
    """Timing samples in milliseconds and their summary."""

    samples_ms: list[float]
    avg_ms: float
    max_ms: float
    min_ms: float
    iterations: int


class _PaintTimeRequired(TypedDict):
    ref: str
    samples_ms: list[float]


class PaintTimeReply(_PaintTimeRequired, total=False):
    """``paint_time``: ``note`` replaces the statistics when no paint was observed."""

    avg_ms: float
    max_ms: float
    min_ms: float
    iterations: int
    note: str
    qml: bool


class ExpectReply(TypedDict):
    """``expect``: the check held; ``actual`` is the (redacted) value that was read."""

    ok: bool
    ref: str
    kind: str
    actual: JSON


class _WaitUntilRequired(TypedDict):
    ok: bool
    elapsed_ms: int


class WaitUntilReply(_WaitUntilRequired, total=False):
    """``wait_until``; ``ref`` names the window found and ``args`` the arguments of a signal."""

    ref: str
    args: Sequence[JSON]


# ------------------------------------------------------------ QML and graphics
class _PropertyRequired(TypedDict):
    name: str
    type: str
    writable: bool


class PropertyInfo(_PropertyRequired, total=False):
    """A declared property; ``value`` is missing when values were not requested."""

    value: JSON


class MethodInfo(TypedDict):
    """A signal, slot or invokable method of a QObject."""

    name: str
    signature: str
    parameters: list[str]
    return_type: str


class _QmlItemOptional(TypedDict, total=False):
    text: JSON
    source: JSON
    color: JSON
    checked: JSON
    value: JSON
    currentIndex: JSON
    children: list[QmlItem]
    children_hidden: int


class QmlItem(_QmlItemBase, _QmlItemOptional):
    """One node of the QML item tree; ``children`` is cut at the depth or node limit."""


class _QmlItemsRequired(TypedDict):
    available: bool


class QmlItemsReply(_QmlItemsRequired, total=False):
    """``qml_items``; without QtQuick only ``available`` (false) and ``reason`` are set."""

    reason: str
    roots: list[QmlItem]
    truncated: bool


class _QmlPropertyOptional(TypedDict, total=False):
    properties: list[PropertyInfo]
    signals: list[MethodInfo]
    methods: list[MethodInfo]
    name: str
    value: JSON
    result: JSON


class QmlPropertyReply(_QmlPropertyBase, _QmlPropertyOptional):
    """``qml_property``; which keys are present depends on the ``action``."""


class TreeItemInfo(TypedDict):
    """A ``QTreeWidgetItem`` of ``widget_details``."""

    ref: str
    text: str
    depth: int
    expanded: bool
    children: int


# ------------------------------------------------- instances, messages, batches
class InstanceDescription(TypedDict, total=False):
    """A running probe as shown to a model or user (the auth token is left out).

    The registry fields are all present for a registered probe; ``windows`` and
    ``active_window`` come from the live probe, ``error`` when it could not be reached, and
    ``selected`` marks the instance tools use by default.
    """

    id: str
    name: str
    pid: int
    port: int
    host: str
    binding: str
    qt_version: str
    python: str
    exe: str
    started_at: float
    extra: JsonObject
    windows: list[str]
    active_window: str | None
    error: str
    selected: bool


# Uses, or must run after, a definition above it, so it cannot move up.
InstanceInfoReply = InstanceDescription  # colint: ignore[STY-004]
# ``instance_info``: the same description, without ``error`` and ``selected``.


class QtMessage(TypedDict):
    """A message Qt printed (``qWarning`` and friends) as the probe captured it."""

    level: str
    message: str
    timestamp: float


class MessagesReply(TypedDict):
    """``qt_messages``."""

    messages: list[QtMessage]
    count: int


class _BatchResultRequired(TypedDict):
    ok: bool


class BatchResult(_BatchResultRequired, total=False):
    """One step of a batch: its ``result``, or the ``error`` that stopped it."""

    result: JSON
    error: str


class BatchReply(TypedDict):
    """``batch``: the steps that ran and where it stopped (``None`` when all succeeded)."""

    results: list[BatchResult]
    completed: int
    failed_at: int | None


class _SettingsReadOptional(TypedDict, total=False):
    key: str
    exists: bool
    value: JSON
    file: str
    values: JsonObject


# Uses, or must run after, a definition above it, so it cannot move up.
SettingsReadReply = _SettingsReadOptional  # colint: ignore[STY-004]
# ``settings_read``: ``key``/``exists``/``value`` for one key, ``file``/``values`` for all.


class StubDialogsReply(TypedDict):
    """``stub_file_dialogs``."""

    stubbed: list[str]
    canceling: bool


class StubNetworkReply(TypedDict):
    """``stub_network``: how many rules are active."""

    rules: int


class InvokeResult(TypedDict):
    """``invoke_slot``: what the called slot, signal or ``Q_INVOKABLE`` returned."""

    ok: bool
    #: What the method returned, converted to JSON (``None`` for void methods).
    result: JSON
    #: Qt's declared return type (``"void"``, ``"int"``, ``"QString"`` ...).
    result_type: str
    #: True when ``result`` is the ``repr`` of something JSON cannot express.
    lossy: bool
