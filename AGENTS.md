# Repository guidance

## Exception handling

Do not use blanket exception handling or silent recovery. Each `try` block must cover one
operation that can genuinely fail, catch only the expected exception types, and log the
failure with enough context to diagnose it. Never use an empty `except` body (`pass`, or a
bare fallback return/continue); either propagate the failure or make an explicitly logged,
documented recovery decision. Do not catch `Exception` unless the boundary is deliberately
handling every application failure and it logs with `exc_info=True`.

## Coding standards

- **Keep `try` blocks to a single statement.** Wrap only the one call that can fail, not a
  loop body or a run of checks. If a function needs several guarded calls, give each its own
  small helper (for example `_safe_window_rect`) and call the helpers from plain code. A big
  `try`/`except` that covers many lines is not acceptable: it hides which line failed and
  swallows unrelated bugs.
- **Never swallow an exception silently.** Every `except` block must at least log (use the
  module's `logger`, at `debug` level or higher) with enough context to identify the object or
  operation, and then either return an explicit fallback or re-raise.
- **Catch the narrowest exception type** the operation can raise.
