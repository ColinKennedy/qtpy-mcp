# Roadmap: Playwright-grade end-to-end testing for Qt

Goal: an agent (or a test script) can control any Qt app on Windows, Linux or macOS by
**process id**, understand the UI **spatially**, and perform the same granular actions a
human tester would. Items marked ✅ exist today; the rest are planned.

## 0. Connect without touching the app (highest priority)

Today the app must run `install()` or have `QTPY_MCP_PROBE=1` set. Target: `instance=<pid>`
just works, like Playwright attaching to a tab.

Options, not mutually exclusive:

| Approach | Works for | Notes |
|---|---|---|
| **`sys.remote_exec(pid, script)`** (Python 3.14, PEP 768) | Python-based Qt apps (PySide/PyQt) on all three OSes | Official, no ptrace hacks. Target needs Python 3.14+. Loads the probe into the running process. |
| **OS injection fallback** | Python apps on older Python | Windows: remote thread running `PyRun_SimpleString`. Linux: `gdb`/ptrace. macOS: `lldb` (needs permissions). |
| **OS accessibility APIs** (UI Automation, AT-SPI, NSAccessibility) | Any Qt app, including C++ | Qt exposes widgets to these. No code in the target at all. Less detail than the probe (no slots, properties). |

Also: ✅ list running Qt processes; auto-detect which ones are Qt apps; a clear message
when attach is not permitted (admin rights, macOS privacy prompts).

## 1. Spatial understanding ("the widget above this one")

- Every widget reports **window-relative and screen coordinates**, not just parent-relative.
- `qt_find_widget(... relation="above"|"below"|"left_of"|"right_of"|"inside"|"contains"|"overlaps"|"nearest", to=<ref or description>)`.
- `qt_neighbors(ref)`: closest widget in each direction, with the gap in pixels.
- Layout-aware answers: same row/column, grid cell, sibling order, tab order, label ↔ buddy.
- `qt_describe_layout(window)`: a text map (rows and columns) an agent can read without a screenshot.
- Screenshot **annotation**: numbered boxes drawn over widgets so image and tree line up.
- Z-order and occlusion: "is this widget actually visible and not covered?" (✅ partial: visible flag).
- Alignment and spacing assertions: equal margins, aligned edges, not clipped, not overlapping.

## 2. Mouse

- ✅ click (left/right/middle, modifiers, position).
- double click, triple click, press and release separately, hover, move to a point.
- **Drag and drop**: widget → widget, widget → point, with real `QDrag` / MIME data, and
  intermediate move steps so drop targets highlight.
- Drag to **reorder** (lists, tabs, docks), drag to **select** (rubber band, text selection).
- **Splitters**: drag a handle by N pixels.
- Scroll wheel (vertical/horizontal), scroll into view, scroll to end.
- Context menu (right click) and choosing an entry.
- Cursor shape check (resize arrow over a border, etc.).
- Option for **real OS-level input** (moves the actual cursor) vs Qt-synthesized events.

## 3. Keyboard

- ✅ type, ✅ key press. Also: key down/up, shortcuts and chords (`Ctrl+Shift+P`), key
  sequences, IME / non-ASCII text, clear a field, select all, paste from clipboard.
- Tab / Shift+Tab focus walking; assert which widget has focus.
- Mnemonics (`Alt+F`), global application shortcuts.

## 4. Window and responsive layout

- **Resize** a window or dock to width × height (and by drag from an edge).
- **Resize sweep**: step through a list of sizes and capture each (responsive testing).
- Minimum / maximum size checks; "what is the smallest size where nothing clips?"
- Move, maximise, minimise, restore, fullscreen, close.
- Float / dock / tab a `QDockWidget`; move toolbars; restore saved layouts.
- Multi-monitor and **DPI / scale factor** simulation; font size and style changes.
- Light / dark palette, locale and language switching, right-to-left layouts.
- Text overflow and elision detection.

## 5. Widget-specific actions

- Buttons, check boxes, radio buttons, toggle; combo box select by text or index.
- Spin boxes, sliders, dials (set value, step up/down, drag handle); date/time pickers.
- Line edit, text edit, rich text; read, replace, validate.
- **Item views** (list, table, tree): find a row by text, select, multi-select, expand/collapse,
  edit a cell, sort by column, drag rows, read model data, count rows.
- Tab bars, stacked pages, toolbox, group boxes (collapse), splitters, scroll areas.
- Menus and sub-menus by path (`File > Export > PNG`), menu bar, tool buttons with menus,
  status bar text, tooltips (hover and read).
- File, colour, font and message dialogs: detect, fill, accept, reject.
- `QGraphicsView` items (✅ read) and click/drag on them; QML (`QQuickView`) items; OpenGL
  and VTK viewports (✅ screenshot).

## 6. Waiting, assertions and reliability (what makes tests stable)

- ✅ `qt_wait_for`. Add auto-waiting on every action (visible, enabled, stable position).
- Assertions: text equals/contains, enabled, checked, visible, focused, count, geometry,
  property value, model data, style; each returns a clear diff on failure.
- Wait for: window appears/closes, dialog opens, busy cursor ends, animation finished,
  event loop idle, signal emitted.
- Locators that survive refactors: by `objectName`, by role + name (accessibility), by
  text, by relation to another widget; stable refs across calls.
- Retry with timeout, per-step timeouts, helpful error with a screenshot attached.

## 7. Evidence and debugging

- ✅ screenshots, ✅ GIF recording, ✅ Qt log messages, ✅ thread check, ✅ layout check.
- **Visual regression**: baseline vs current image, diff image, tolerance, ignore regions.
- Video-style trace: every action, before/after screenshot, widget tree at failure.
- Record user actions and **generate a test script** (like `playwright codegen`).
- Highlight a widget on screen while the agent reasons about it.
- Performance: paint time, event-loop latency, slow slots.
- Accessibility audit: missing names, bad tab order, low contrast.

## 8. Running tests

- Export a session as a `pytest` file using a Python client library (so tests do not need
  an LLM).
- Parallel apps (✅ routing), launch and close an app from a command line, per-test clean
  state, fixtures for temp settings (`QSettings`) and files.
- CI recipe: headless Linux (`QT_QPA_PLATFORM=offscreen` / Xvfb), Windows and macOS runners.

## 9. Application-level control

- ✅ call slots, ✅ set properties, ✅ read signals. Also: emit a signal, connect a spy
  and read what fired, read/write `QSettings`, read the clipboard, fake time (animations),
  stub file dialogs and network calls.
- DCC extras (Houdini, Blender, Maya, Nuke): run a command in the host, read the scene
  selection, open a node editor panel by name.

## Suggested order

1. Screen/window coordinates + spatial queries (small, unlocks the "above X" question).
2. Attach by pid (`sys.remote_exec` first, accessibility second).
3. Real mouse: drag and drop, hover, scroll, splitter, double click.
4. Window resize and responsive sweep.
5. Item views, combo boxes, sliders, dialogs.
6. Assertions and auto-wait, then visual regression and codegen.
