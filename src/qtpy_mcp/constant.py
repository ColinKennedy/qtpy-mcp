"""Shared constants used by more than one module."""

# RPC parameter keys that carry a ref to a live widget or QQuickItem.
REF_KEY = "ref"
ROOT_REF_KEY = "root_ref"
SOURCE_KEY = "source"
TARGET_KEY = "target"

# Params whose value is a ref string.
REF_PARAM_KEYS = (REF_KEY, ROOT_REF_KEY)

# Drag/drop params whose value is a ref string or a ``{"ref": ...}`` object.
DRAG_TARGET_KEYS = (SOURCE_KEY, TARGET_KEY)
