# Repository guidance

## Exception handling

Do not use blanket exception handling or silent recovery. Each `try` block must cover one
operation that can genuinely fail, catch only the expected exception types, and log the
failure with enough context to diagnose it. Never use an empty `except` body (`pass`, or a
bare fallback return/continue); either propagate the failure or make an explicitly logged,
documented recovery decision. Do not catch `Exception` unless the boundary is deliberately
handling every application failure and it logs with `exc_info=True`.
