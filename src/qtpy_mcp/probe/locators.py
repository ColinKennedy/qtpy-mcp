"""Stable locators for widgets: generate one from a ref, resolve one back to refs.

Refs (``w12``) only live for one session. A locator (see :mod:`qtpy_mcp.locator_types`) is
plain JSON that names a widget by something that survives a restart, a re-layout or a
moved widget. Strategies, most stable first:

1. ``object_name``: the widget's ``objectName`` (skipped for Qt's own ``qt_*`` names).
2. ``accessible``: ``accessibleName`` plus class.
3. ``text``: the text of a button, label or group box, plus class (skipped when it contains
   digits, which usually means a value that changes).
4. ``neighbour``: a position next to a sibling that has one of the strategies above.
5. ``tree_path``: classes, names and indices from the top-level window. Always unique, but
   breaks when the structure changes.

The first strategy that matches exactly one widget right now wins. ``tried`` in the result
shows what the others did.

Runs inside the target app: standard library + Qt.py only.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

from qtpy_mcp.locator_types import (
    LOCATOR_VERSION,
    Locator,
    LocatorAttempt,
    LocatorResult,
    PathStep,
    ResolveResult,
    Stability,
    Strategy,
)
from qtpy_mcp.probe import _quick, _quick_locators
from qtpy_mcp.probe._qt import QtWidgets, running_app, top_level_widgets
from qtpy_mcp.probe.ref_registry import RefRegistry

_QWidget = QtWidgets.QWidget
_QLabel = QtWidgets.QLabel
_QAbstractButton = QtWidgets.QAbstractButton
_QGroupBox = QtWidgets.QGroupBox

_STABILITY: dict[Strategy, Stability] = {
    "object_name": "high",
    "accessible": "high",
    "text": "medium",
    "neighbour": "medium",
    "tree_path": "low",
}
_STRATEGIES: tuple[Strategy, ...] = (
    "object_name",
    "accessible",
    "text",
    "neighbour",
    "tree_path",
)
_SIMPLE: tuple[Strategy, ...] = ("object_name", "accessible", "text")
_DIGIT = re.compile(r"\d")
_QT_INTERNAL_PREFIX = "qt_"
_MAX_NEIGHBOUR_DISTANCE = 3


_WHY: dict[Strategy, str] = {
    "object_name": "objectName is set by the developer and survives layout and text changes.",
    "accessible": "accessibleName is set by the developer and survives layout changes.",
    "text": "Visible text survives layout changes but breaks if the label is reworded or "
    "translated.",
    "neighbour": "Breaks if widgets are inserted or removed between the two, or the "
    "neighbour is renamed.",
    "tree_path": "Breaks whenever the widget structure changes. Prefer giving the widget an "
    "objectName.",
}


class LocatorService:
    """``generate_locator`` and ``resolve_locator`` probe methods."""

    def __init__(self, registry: RefRegistry) -> None:
        """Resolve and register refs in the given registry."""
        self._registry = registry

    def _widget(self, ref: str) -> _QWidget:
        obj = self._registry.resolve_or_raise(ref)

        if not isinstance(obj, _QWidget):
            raise ValueError(f"Ref {ref} is a {type(obj).__name__}, not a QWidget or Quick item.")

        return obj

    def _try_strategies(
        self, ref: str
    ) -> tuple[tuple[Strategy, Locator, int] | None, list[LocatorAttempt]]:
        """Try each locator strategy and pick the first that matches only this widget."""
        widget = self._widget(ref)
        chosen, tried = _pick_strategy(widget)

        return chosen, tried

    def generate_locator(self, ref: str) -> LocatorResult:
        """The most stable locator for ``ref`` that matches only that widget right now."""
        obj = self._registry.resolve_or_raise(ref)

        if _quick.is_item(obj):
            return _quick_locators.generate(self._registry, ref, obj)

        chosen, tried = self._try_strategies(ref)

        if chosen is None:
            raise ValueError(f"Could not build a unique locator for {ref} (widget may be gone)")

        strategy, locator, count = chosen
        stability = _STABILITY[strategy]
        explanation = (
            f"Chose {strategy} ({stability} stability): {_describe(locator)}. "
            f"Unique right now ({count} match). {_WHY[strategy]}"
        )

        return {
            "ref": ref,
            "locator": locator,
            "strategy": strategy,
            "stability": stability,
            "unique": count == 1,
            "match_count": count,
            "explanation": explanation,
            "tried": tried,
        }

    def resolve_locator(self, locator: Locator, visible_only: bool = True) -> ResolveResult:
        """Refs of every widget ``locator`` matches now (registered for use with other tools)."""
        if not isinstance(locator, dict):
            raise ValueError(f"locator must be an object from generate_locator, got {locator!r}")

        if locator.get("kind") == "quick":
            items = _quick_locators.matching(locator, visible_only)
            quick_refs = [self._registry.register(i, prefix="q") for i in items]

            return {"count": len(quick_refs), "refs": quick_refs}

        refs = [self._registry.register(w, prefix="w") for w in _matching(locator, visible_only)]

        return {"count": len(refs), "refs": refs}


def _class_of(widget: _QWidget) -> str:
    return type(widget).__name__


def _static_text(widget: _QWidget) -> str:
    """Text a developer set on a button, label or group box (not user-editable content)."""
    if isinstance(widget, _QAbstractButton | _QLabel):
        value = widget.text()
    elif isinstance(widget, _QGroupBox):
        value = widget.title()
    else:
        return ""  # colint: ignore[API-004]

    return value


def _top_levels() -> list[_QWidget]:
    app = running_app()

    if app is None:
        return []

    return [w for w in top_level_widgets(app) if w.parent() is None]


def _child_widgets(widget: _QWidget) -> list[_QWidget]:
    return [c for c in widget.children() if isinstance(c, _QWidget)]


def _walk(visible_only: bool) -> Iterator[_QWidget]:
    # A stack, not recursive generators: a deep tree would hit the recursion limit.
    pending = list(reversed(_top_levels()))

    while pending:
        widget = pending.pop()

        if visible_only and not widget.isVisible():
            continue

        yield widget
        pending.extend(reversed(_child_widgets(widget)))


def _step_matches(widget: _QWidget, step: PathStep) -> bool:
    return _class_of(widget) == step["class_name"] and widget.objectName() == step["object_name"]


def _follow_path(path: list[PathStep], visible_only: bool) -> list[_QWidget]:
    if not path:
        return []

    level = [w for w in _top_levels() if _step_matches(w, path[0])]
    current = level[path[0]["index"]] if path[0]["index"] < len(level) else None

    for step in path[1:]:
        if current is None:
            return []

        same = [c for c in _child_widgets(current) if _step_matches(c, step)]
        current = same[step["index"]] if step["index"] < len(same) else None

    if current is None or (visible_only and not current.isVisible()):
        return []

    return [current]


def _check_locator_kind(locator: Locator) -> None:
    """Reject a locator of an unsupported version or kind."""
    if locator.get("version", LOCATOR_VERSION) != LOCATOR_VERSION:
        raise ValueError(f"Unsupported locator version {locator.get('version')!r}")

    kind = locator.get("kind", "widget")

    if kind != "widget":
        raise ValueError(f"Unsupported locator kind {kind!r}; only 'widget' is implemented")


def _require_anchor(locator: Locator) -> Locator:
    """Return the anchor of a neighbour locator."""
    anchor = locator.get("anchor")

    if anchor is None:
        raise ValueError("neighbour locator needs an anchor")

    return anchor


def _matching(locator: Locator, visible_only: bool) -> list[_QWidget]:
    """Every widget ``locator`` matches right now, in tree order."""
    _check_locator_kind(locator)

    strategy = locator.get("strategy")

    if strategy == "object_name":
        name = locator.get("object_name", "")

        return [w for w in _walk(visible_only) if w.objectName() == name] if name else []

    if strategy in ("accessible", "text"):
        cls = locator.get("class_name", "")

        if strategy == "accessible":
            wanted = locator.get("accessible_name", "")

            return [
                w
                for w in _walk(visible_only)
                if wanted and w.accessibleName() == wanted and (not cls or _class_of(w) == cls)
            ]

        wanted = locator.get("text", "")

        return [
            w
            for w in _walk(visible_only)
            if wanted and _static_text(w) == wanted and (not cls or _class_of(w) == cls)
        ]

    if strategy == "neighbour":
        anchor = _require_anchor(locator)

        anchors = _matching(anchor, visible_only=False)

        if len(anchors) != 1:
            return []

        parent = anchors[0].parent()

        if not isinstance(parent, _QWidget):
            return []

        siblings = _child_widgets(parent)
        index = _index_of(siblings, anchors[0]) + locator.get("offset", 0)

        if not 0 <= index < len(siblings):
            return []

        found = siblings[index]
        cls = locator.get("class_name", "")

        if (cls and _class_of(found) != cls) or (visible_only and not found.isVisible()):
            return []

        return [found]

    if strategy == "tree_path":
        return _follow_path(locator.get("path", []), visible_only)

    raise ValueError(f"Unknown locator strategy {strategy!r}")


def _index_of(widgets: list[_QWidget], target: _QWidget) -> int:
    for i, w in enumerate(widgets):
        if w is target:
            return i

    return -1


def _path_step(chain: list[QtWidgets.QWidget], depth: int, node: QtWidgets.QWidget) -> PathStep:
    """Describe one widget's step, with its index among matching siblings."""
    siblings = _top_levels() if depth == 0 else _child_widgets(chain[depth - 1])
    step: PathStep = {
        "class_name": _class_of(node),
        "object_name": node.objectName(),
        "index": 0,
    }
    same = [s for s in siblings if _step_matches(s, step)]
    step["index"] = max(_index_of(same, node), 0)

    return step


def _path_steps(chain: list[QtWidgets.QWidget]) -> list[PathStep]:
    """Describe each widget of the chain."""
    steps: list[PathStep] = []

    for depth, node in enumerate(chain):
        step = _path_step(chain, depth, node)
        steps.append(step)

    return steps


def _ancestor_chain(widget: QtWidgets.QWidget) -> list[QtWidgets.QWidget]:
    """Return the widget and its ancestors, outermost first."""
    chain: list[_QWidget] = []
    node: _QWidget | None = widget

    while node is not None:
        chain.append(node)
        parent = node.parent()
        node = parent if isinstance(parent, _QWidget) else None

    return chain


def _path_to(widget: _QWidget) -> list[PathStep]:
    chain = _ancestor_chain(widget)

    chain.reverse()

    return _path_steps(chain)


def _name_candidate(base: Locator, widget: QtWidgets.QWidget) -> tuple[Locator | None, str]:
    """Fill the locator with the widget's object name, or say why not."""
    name = widget.objectName()

    if not name:
        return None, "widget has no objectName"

    if name.startswith(_QT_INTERNAL_PREFIX):
        return None, f"objectName {name!r} is generated by Qt itself"

    base["object_name"] = name

    return base, ""


def _accessible_name_candidate(
    base: Locator, widget: QtWidgets.QWidget
) -> tuple[Locator | None, str]:
    """Fill the locator with the accessible name, or say why not."""
    accessible = widget.accessibleName()

    if not accessible:
        return None, "widget has no accessibleName"

    base["accessible_name"] = accessible
    base["class_name"] = _class_of(widget)

    return base, ""


def _text_candidate(base: Locator, widget: QtWidgets.QWidget) -> tuple[Locator | None, str]:
    """Fill the locator with the widget's static text, or say why not."""
    text = _static_text(widget)

    if not text:
        return None, "widget has no static text (buttons, labels and group boxes only)"

    if _DIGIT.search(text):
        return None, f"text {text!r} contains digits, which usually means it changes"

    base["text"] = text
    base["class_name"] = _class_of(widget)

    return base, ""


def _simple_candidate(widget: _QWidget, strategy: Strategy) -> tuple[Locator | None, str]:
    """A locator for ``widget`` by one of the simple strategies, or why it is not possible."""
    base: Locator = {"version": LOCATOR_VERSION, "kind": "widget", "strategy": strategy}

    if strategy == "object_name":
        return _name_candidate(base, widget)

    if strategy == "accessible":
        return _accessible_name_candidate(base, widget)

    return _text_candidate(base, widget)


def _unique_simple(widget: _QWidget) -> Locator | None:
    for strategy in _SIMPLE:
        locator, _ = _simple_candidate(widget, strategy)

        if locator is not None and len(_matching(locator, visible_only=False)) == 1:
            return locator

    return None


def _neighbour_candidate(widget: _QWidget) -> tuple[Locator | None, str]:
    parent = widget.parent()

    if not isinstance(parent, _QWidget):
        return None, "top-level widget has no siblings"

    siblings = _child_widgets(parent)
    mine = _index_of(siblings, widget)

    for distance in range(1, _MAX_NEIGHBOUR_DISTANCE + 1):
        for index in (mine - distance, mine + distance):
            if not 0 <= index < len(siblings):
                continue

            anchor = _unique_simple(siblings[index])

            if anchor is not None:
                locator: Locator = {
                    "version": LOCATOR_VERSION,
                    "kind": "widget",
                    "strategy": "neighbour",
                    "class_name": _class_of(widget),
                    "anchor": anchor,
                    # widget index = anchor index + offset
                    "offset": mine - index,
                }

                return locator, ""

    return None, f"no sibling within {_MAX_NEIGHBOUR_DISTANCE} places has a unique name or text"


def _describe(locator: Locator) -> str:
    strategy = locator.get("strategy")

    if strategy == "object_name":
        return f"objectName {locator.get('object_name', '')!r}"

    if strategy == "accessible":
        return f"accessibleName {locator.get('accessible_name', '')!r}"

    if strategy == "text":
        return f"{locator.get('class_name', 'widget')} with text {locator.get('text', '')!r}"

    if strategy == "neighbour":
        anchor = locator.get("anchor", {})

        return (
            f"the {locator.get('class_name', 'widget')} {locator.get('offset', 0):+d} places from "
            f"the widget with {_describe(anchor)} among the same parent's children"
        )

    return "its position in the widget tree"


def _pick_strategy(
    widget: QtWidgets.QWidget,
) -> tuple[tuple[Strategy, Locator, int] | None, list[LocatorAttempt]]:
    """Record every attempt and choose the first usable strategy."""
    tried: list[LocatorAttempt] = []
    chosen: tuple[Strategy, Locator, int] | None = None

    for strategy in _STRATEGIES:
        if strategy in _SIMPLE:
            candidate, note = _simple_candidate(widget, strategy)
        elif strategy == "neighbour":
            candidate, note = _neighbour_candidate(widget)
        else:
            candidate = {
                "version": LOCATOR_VERSION,
                "kind": "widget",
                "strategy": "tree_path",
                "class_name": _class_of(widget),
                "path": _path_to(widget),
            }
            note = ""

        if candidate is None:
            tried.append({"strategy": strategy, "usable": False, "matches": 0, "note": note})

            continue

        found = _matching(candidate, visible_only=False)
        is_it = len(found) == 1 and found[0] is widget

        if not note and not is_it:
            note = f"matches {len(found)} widgets, not just this one"

        tried.append({"strategy": strategy, "usable": is_it, "matches": len(found), "note": note})

        if is_it and not chosen:
            chosen = (strategy, candidate, len(found))

    return chosen, tried
