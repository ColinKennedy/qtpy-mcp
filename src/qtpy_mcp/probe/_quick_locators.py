"""Locators for Qt Quick items (``kind == "quick"``): generate one from a ref, resolve it back.

Companion of :mod:`qtpy_mcp.probe.locators` (which handles widgets). Strategies, most stable
first: ``object_name``, ``qml_id`` (the ``id`` the item was declared with), ``text`` (visible
text plus QML type, skipped when it contains digits) and ``tree_path`` (QML types, names and
indices from the window's content item; always unique, breaks when the structure changes).

A ``delegate`` strategy (row plus text inside a view) is not implemented: a delegate that has
an ``objectName`` is found by it, and otherwise by its tree path.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Literal

from qtpy_mcp.locator_types import (
    LOCATOR_VERSION,
    Locator,
    LocatorAttempt,
    LocatorResult,
    PathStep,
    Stability,
    Strategy,
)
from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._quick_protocols import QuickItemLike
from qtpy_mcp.probe.ref_registry import RefRegistry

_KIND: Literal["quick"] = "quick"
_STRATEGIES: tuple[Strategy, ...] = ("object_name", "qml_id", "text", "tree_path")
_STABILITY: dict[Strategy, Stability] = {
    "object_name": "high",
    "qml_id": "high",
    "text": "medium",
    "tree_path": "low",
}
_DIGIT = re.compile(r"\d")
_QT_INTERNAL_PREFIX = "qt_"


def _walk(visible_only: bool) -> Iterator[QuickItemLike]:
    # Keep visited wrappers alive so their Python IDs cannot be recycled mid-walk.
    seen: dict[int, QuickItemLike] = {}

    for root in _quick.content_roots():
        for item in _quick.iter_items(root):
            if id(item) in seen:
                continue

            seen[id(item)] = item

            if visible_only and not _quick.effective_visible(item):
                continue

            yield item


def _step_matches(item: QuickItemLike, step: PathStep) -> bool:
    return (
        _quick.item_class_name(item) == step["class_name"]
        and item.objectName() == step["object_name"]
    )


def _follow_path(path: list[PathStep], visible_only: bool) -> list[QuickItemLike]:
    if not path:
        return []

    roots = [r for r in _quick.content_roots() if _step_matches(r, path[0])]
    current = roots[path[0]["index"]] if path[0]["index"] < len(roots) else None

    for step in path[1:]:
        if current is None:
            return []

        same = [c for c in _quick.child_items(current) if _step_matches(c, step)]
        current = same[step["index"]] if step["index"] < len(same) else None

    if current is None or (visible_only and not _quick.effective_visible(current)):
        return []

    return [current]


def matching(locator: Locator, visible_only: bool) -> list[QuickItemLike]:
    """Every Quick item ``locator`` matches right now, in tree order."""
    if locator.get("version", LOCATOR_VERSION) != LOCATOR_VERSION:
        raise ValueError(f"Unsupported locator version {locator.get('version')!r}")

    strategy = locator.get("strategy")

    if strategy == "object_name":
        name = locator.get("object_name", "")

        return [i for i in _walk(visible_only) if name and i.objectName() == name]

    if strategy == "qml_id":
        wanted = locator.get("qml_id", "")

        return [i for i in _walk(visible_only) if wanted and _quick.item_id(i) == wanted]

    if strategy == "text":
        wanted = locator.get("text", "")
        cls = locator.get("class_name", "")

        return [
            i
            for i in _walk(visible_only)
            if wanted
            and _quick.item_text(i) == wanted
            and (not cls or _quick.item_class_name(i) == cls)
        ]

    if strategy == "tree_path":
        return _follow_path(locator.get("path", []), visible_only)

    raise ValueError(f"Unknown locator strategy {strategy!r} for kind 'quick'")


def _path_to(item: QuickItemLike) -> list[PathStep]:
    chain: list[QuickItemLike] = []
    cursor: QuickItemLike | None = item

    while cursor is not None:
        chain.append(cursor)
        cursor = cursor.parentItem()

    chain.reverse()
    steps: list[PathStep] = []

    for depth, node in enumerate(chain):
        siblings = _quick.content_roots() if depth == 0 else _quick.child_items(chain[depth - 1])
        step: PathStep = {
            "class_name": _quick.item_class_name(node),
            "object_name": node.objectName(),
            "index": 0,
        }
        same = [s for s in siblings if _step_matches(s, step)]
        step["index"] = next((i for i, s in enumerate(same) if s is node), 0)
        steps.append(step)

    return steps


def _candidate(item: QuickItemLike, strategy: Strategy) -> tuple[Locator | None, str]:
    base: Locator = {"version": LOCATOR_VERSION, "kind": _KIND, "strategy": strategy}

    if strategy == "object_name":
        name = item.objectName()

        if not name:
            return None, "item has no objectName"

        if name.startswith(_QT_INTERNAL_PREFIX):
            return None, f"objectName {name!r} is generated by Qt itself"

        base["object_name"] = name

        return base, ""

    if strategy == "qml_id":
        qml_id = _quick.item_id(item)

        if not qml_id:
            return None, "item was not declared with an id"

        base["qml_id"] = qml_id

        return base, ""

    if strategy == "text":
        text = _quick.item_text(item)

        if not text:
            return None, "item has no visible text"

        if _DIGIT.search(text):
            return None, f"text {text!r} contains digits, which usually means it changes"

        base["text"] = text
        base["class_name"] = _quick.item_class_name(item)

        return base, ""

    base["class_name"] = _quick.item_class_name(item)
    base["path"] = _path_to(item)

    return base, ""


def _describe(locator: Locator) -> str:
    strategy = locator.get("strategy")

    if strategy == "object_name":
        return f"objectName {locator.get('object_name', '')!r}"

    if strategy == "qml_id":
        return f"id {locator.get('qml_id', '')!r}"

    if strategy == "text":
        return f"{locator.get('class_name', 'item')} with text {locator.get('text', '')!r}"

    return "its position in the item tree"


_WHY: dict[Strategy, str] = {
    "object_name": "objectName is set by the developer and survives layout and text changes.",
    "qml_id": "The QML id is set by the developer and survives layout and text changes.",
    "text": "Visible text survives layout changes but breaks if reworded or translated.",
    "tree_path": "Breaks whenever the item structure changes. Prefer giving the item an "
    "objectName.",
}


def _try_strategies(
    item: QuickItemLike,
) -> tuple[tuple[Strategy, Locator, int] | None, list[LocatorAttempt]]:
    """Try each locator strategy and pick the first that matches only this item."""
    tried: list[LocatorAttempt] = []
    chosen: tuple[Strategy, Locator, int] | None = None

    for strategy in _STRATEGIES:
        candidate, note = _candidate(item, strategy)

        if candidate is None:
            tried.append({"strategy": strategy, "usable": False, "matches": 0, "note": note})

            continue

        found = matching(candidate, visible_only=False)
        is_it = len(found) == 1 and found[0] is item

        if not is_it:
            note = f"matches {len(found)} items, not just this one"

        tried.append({"strategy": strategy, "usable": is_it, "matches": len(found), "note": note})

        if is_it and chosen is None:
            chosen = (strategy, candidate, len(found))

    return chosen, tried


def generate(registry: RefRegistry, ref: str, item: QuickItemLike) -> LocatorResult:
    """The most stable locator for ``item`` that matches only that item right now."""
    chosen, tried = _try_strategies(item)

    if chosen is None:
        raise ValueError(f"Could not build a unique locator for {ref} (item may be gone)")

    strategy, locator, count = chosen
    stability = _STABILITY[strategy]

    return {
        "ref": ref,
        "locator": locator,
        "strategy": strategy,
        "stability": stability,
        "unique": count == 1,
        "match_count": count,
        "explanation": (
            f"Chose {strategy} ({stability} stability): {_describe(locator)}. "
            f"Unique right now ({count} match). {_WHY[strategy]}"
        ),
        "tried": tried,
    }
