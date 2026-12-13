"""Shared constants used by more than one module."""

# RPC parameter keys that carry a ref to a live widget or QQuickItem.
REF_KEY = "ref"
_ROOT_REF_KEY = "root_ref"
_SOURCE_KEY = "source"
_TARGET_KEY = "target"

# Params whose value is a ref string.
REF_PARAM_KEYS = (REF_KEY, _ROOT_REF_KEY)

# Drag/drop params whose value is a ref string or a ``{"ref": ...}`` object.
DRAG_TARGET_KEYS = (_SOURCE_KEY, _TARGET_KEY)
