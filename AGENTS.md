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

## QML and Qt Quick are first-class

Complex QML / Qt Quick UIs (`QQuickView`, `QQuickWindow`, `QQuickWidget`,
`QQmlApplicationEngine`, nested `QQuickItem` trees, `Loader`, `Repeater`, `ListView`
delegates, `Popup`, custom components) must work with **every** tool, not just widgets.
Widgets are not the default; any tool that accepts a ref, finds an element, reads or
writes a property, takes a screenshot or GIF, sends input, waits or asserts must handle
`QQuickItem` and `QWindow` targets as well as `QWidget`.

- A new tool or a change to an existing tool is not done until its QML behaviour is
  implemented and tested, or the tool explicitly rejects QML with a clear, documented error.
- Add real `.qml` fixtures under `tests/fixtures/` and cover QML in tests for each tool.
  CI must install QtQuick so these tests run rather than skip.
- Do not special-case QML in a separate tool when a shared code path can resolve both
  widget and item refs.
- Keep QtQuick imports lazy so the probe still works in hosts without QtQuick.

## No `Any`, no `cast`

- Never import or write `typing.Any` (ruff enforces it). Use `object`, a `Protocol`, a
  `TypedDict`, or the JSON aliases and narrowing helpers in `qtpy_mcp.json_types`.
- Objects from third-party libraries with no type information get a named class in
  `qtpy_mcp/untyped.py` (the only module allowed to use `Any`), so a signature says which
  library the value came from.
- Do not use `typing.cast`. Narrow with `isinstance`, or use `# type: ignore[specific-code]`.
- Call `getattr` only after a `hasattr` check on the same attribute.
- Do not add files to the `extend-per-file-ignores` allowlist in `pyproject.toml`; `src/` is
  clean, so only tests and examples are on it.

