"""Pillow is optional inside the target application.

A host such as Nuke ships no Pillow, and the probe must start there without it. The tools that
edit or compare images (visual diffs, annotated highlights) use Pillow when it is there and fall
back to Qt's own ``QImage`` (see :mod:`qtpy_mcp.probe._qt_image`) when it is not.
"""

from __future__ import annotations

import importlib
import logging

logger = logging.getLogger(__name__)


def pillow_available() -> bool:
    """Whether this application's Python can import Pillow."""
    try:
        importlib.import_module("PIL.Image")
    except ImportError as exc:
        logger.debug("Pillow is not importable: '%s'", exc)

        return False

    return True
