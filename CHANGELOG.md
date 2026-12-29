# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.24.72] - 2026-12-28

### Fixed

- When the Qt event loop is busy, recording holds the last captured image at the requested
  time limit. A late timer can no longer capture screen changes after the deadline.
- Hosted QML input tests retain their scene and refresh stale PySide wrappers when Qt reuses
  an address between tests.

## [0.24.71] - 2026-12-28

### Changed

- CI compares public call signatures with the base branch using tach-signatures (`tach.toml` lists the public API).

## [0.24.70] - 2026-12-28

### Changed

- The privacy check uses privatable instead of privata.

## [0.24.69] - 2026-12-28

### Changed

- CI checks function splitting with wanna-split.

## [0.24.68] - 2026-12-28

### Changed

- mypy rejects explicit and unimported `Any` (`disallow_any_explicit`, `disallow_any_unimported`).

## [0.24.67] - 2026-12-28

### Changed

- Ruff requires Google-style docstrings (pydocstyle rules). A few MCP tool descriptions are reworded; input schemas are unchanged.

## [0.24.66] - 2026-12-28

### Changed

- CI checks blank-line spacing with make-space.

## [0.24.65] - 2026-12-20

### Fixed

- The scheduled Real QML apps suite starts a SameGame board and opens the To Do List's New project popup before exercising their interactive targets.

## [0.24.64] - 2026-12-14

### Fixed

- Embedded Qt Quick captures use the current window viewport and pixel ratio after a monitor scale change. Item crops keep their correct pixel dimensions when a fractional scale rounds the window buffer.

## [0.24.63] - 2026-12-14

### Fixed

- The ref registry no longer grows its held-wrapper set on every QML click or drag: the actionability check held its throwaway hit list instead of the item wrappers in it, one new entry per call. Held wrappers are now also capped, oldest first.

## [0.24.62] - 2026-12-14

### Fixed

- `neighbors` and `find_relative` no longer take quadratic time on deeply nested QML (a 1000-deep chain took 1.8 s for `neighbors`, now 0.12 s): ancestors are looked up once, and `neighbors` scans the scene once for all four directions instead of four times. Reading order for `screenshot_annotated` and `describe_layout` no longer compares every item with every earlier row (a tall list of 8000 rows took 14 s, now 0.3 s).
- Whole-scene walks stop at an 8 s budget on huge scenes instead of freezing the host: `snapshot`, `find_widget`, `find_relative`, `neighbors` and `screenshot_annotated` return what they found with `truncated: true` (and a note in the text), as semantic search already did. `layout_check` also stops at 500 issues instead of replying with every one (a 70k-item scene made a 15 MB reply), and no longer registers a ref for every item it scans.
- `snapshot`, `object_tree` and `QTreeWidget` item listing walk iteratively, so a call made from a host with a deep Python stack, or on a tree widget nested 1500 levels, no longer fails with a `RecursionError`.

## [0.24.61] - 2026-12-14

### Fixed

- Keep connected probes discoverable during bursts of RPC traffic without opening a new TCP connection for every request.

## [0.24.60] - 2026-12-14

### Fixed

- Abort a Qt Quick drag when its receiver hides or is destroyed, and clear held Qt Quick mouse buttons when the probe shuts down.

## [0.24.59] - 2026-12-14

### Fixed

- `qt_scroll` on a QML `PathView`, `SwipeView`, `Tumbler` or `ScrollBar` (or an item inside one) now moves it: notches step the current index or the bar position, `to=` jumps to an end and `row=` to an index. Before, the wheel event did nothing and the reply said `ok` with no scroll position. The reply carries `control`, `value_before`, `value_after` and `count`, and says when the control was already at that position.

## [0.24.58] - 2026-12-14

### Fixed

- QML row selection applies pending view layout before clicking, follows the matching text through model reordering, and rejects a row that was removed.

## [0.24.57] - 2026-12-14

### Fixed

- A target that a timer destroys while a wait loop is spinning (the auto-wait before an action, `qt_wait_for`, `qt_expect`) now ends with the usual "ref no longer exists" error. It used to surface as a raw `libshiboken: Internal C++ object already deleted` error, or as a full timeout.

## [0.24.56] - 2026-12-14

### Fixed

- `qt_mouse` `double_click` and `triple_click` on a QML item inside a `QQuickWidget` now send press, release, double-click, release like they do for a `QQuickView`. Before, only the double-click event arrived: a Button stayed pressed, its `clicked` never fired and the next click landed on a stuck press.

## [0.24.55] - 2026-12-14

### Fixed

- `qt_accessibility_audit` on PyQt6 no longer leaks about 2 KB per QML control: `Accessible.name` is read from the item's attached object instead of a `QQmlExpression`, which leaks inside Qt.

## [0.24.54] - 2026-12-14

### Fixed

- `qt_drag` with `delta` resolves the drop target inside the source widget's own window. Before, it hit-tested the screen, so a window covering the source received the drop and a minimized source failed with "No widget under the drop point".

## [0.24.53] - 2026-12-14

### Fixed

- Prevent a recording from starting a timer after probe shutdown during its first Qt Quick frame.

## [0.24.52] - 2026-12-14

### Fixed

- A ref to a Qt Quick window no longer goes stale (`C++ object already deleted`) after a find or locator walk on PySide6 6.8 and 6.5: reading an item's window no longer ties the window's wrapper to the item's, and `qml_eval` no longer asks the scope for its parent first, which deleted the menu wrapper on PySide6 6.5. Fixes the `tests/test_qml_parity.py` failures on those versions.

## [0.24.51] - 2026-12-14

### Fixed

- `qt_eval` timeout is no longer lost when the interrupt lands inside a Python slot that Qt called from `processEvents`: Qt swallowed the exception there and the code ran past its limit, indefinitely for an endless loop. The interrupt is now repeated until the code stops.

## [0.24.50] - 2026-12-13

### Fixed

- Probe methods reject NaN, infinite, huge and wrongly typed numeric arguments with a named error instead of crashing, hanging or leaking Python errors (a `find_min_size` access violation and `steps=1e9` hangs included). Wait and delay arguments are rejected, never clamped, outside 0 to 120000 ms. `qt_screenshot` validates `format`, `quality` and sizes, `get_text` and `clipboard` are bounded, and the layout, accessibility, thread and QML walks are iterative.

## [0.24.49] - 2026-12-13

### Fixed

- Semantic search stops after 8 s and replies with `truncated: true` instead of stalling the GUI thread on very large scenes.

## [0.24.48] - 2026-12-13

### Fixed

- `qt_close` reports the visible Qt Quick windows of a QML-only app instead of `windows: 0`.

## [0.24.47] - 2026-12-13

### Fixed

- Refs from `find_widget`, `find_semantic`, `widget_details` and `layout_check` no longer grow the ref registry without bound: dead objects are swept and the oldest refs are evicted past 200k, with a message that says a ref expired or was evicted.

## [0.24.46] - 2026-12-13

### Fixed

- `qt_widget_details` and the redaction check no longer leak about 13 KB per call on QML items: list and enum properties are read through a `QJSValue` instead of `QQmlExpression.evaluate()`, which leaks inside Qt.

## [0.24.45] - 2026-12-13

### Fixed

- `qt_menu` and `qt_trigger_action` handle `Qt.labs.platform` MenuBar/Menu/MenuItem, GridView reports its columns, an empty PathView selects -1, and `qt_item_view find` on a FolderListModel matches file names rather than every role.

## [0.24.44] - 2026-12-13

### Fixed

- `qt_keys` and `qt_focus` on a widget no longer move the OS foreground to a minimized or occluded window, and `qt_window resize`, `qt_resize_sweep` and `qt_find_min_size` resize a minimized window in place instead of restoring it.

## [0.24.43] - 2026-12-13

### Fixed

- `qt_item_view` reads, finds, selects and lists selected rows of a TreeView using the flattened rows of expanded nodes, and notes when a ListView integer model carries no row data.

## [0.24.42] - 2026-12-13

### Fixed

- `qt_set_value` sets a Dial, and a SpinBox with `wrap: true` steps past either end instead of failing with "out of range".

## [0.24.41] - 2026-12-13

### Fixed

- `qt_container scroll` scrolls a ScrollView's inner Flickable and clamps to the content, `qt_item_view find` reports `truncated`/`searched` on long lists, SwipeView pages can be selected by name, and TableView `selected`/`select` use the selection model.

## [0.24.40] - 2026-12-13

### Fixed

- GIF recordings use one shared palette (exact when 256 colours suffice, otherwise fitted across the recording with Floyd-Steinberg dithering; `dither=False` disables it), scale mid-recording resizes into the first frame's canvas instead of padding with black, and compute delays from cumulative timestamps so they no longer drift.

## [0.24.39] - 2026-12-13

### Fixed

- Recordings capture frames on a fixed `t0 + n/fps` schedule (30 fps for 2 s now gives about 62 frames, not 44), never add a frame past `max_seconds`, stop cleanly with a clear message when the recorded item is destroyed, and keep only the first and latest of a run of identical frames.

## [0.24.38] - 2026-12-13

### Fixed

- `qt_set_value` and `qt_type` on Qt Quick Controls: RangeSlider takes `[first, second]`, tristate CheckBox reaches the requested state, RadioButton false and empty ComboBox give clear errors, editable ComboBox accepts free text, and disabled, hidden, read-only or validator-altered fields no longer report `ok` when the input was lost.

## [0.24.37] - 2026-12-13

### Fixed

- Recorded GIF frames wider than `max_width` are downscaled with smooth scaling, as screenshots are, so thin lines and text survive on HiDPI and large windows.

## [0.24.36] - 2026-12-13

### Fixed

- `mouse` on an item destroyed by its own handler replies `ok` with `target_deleted: true` instead of a raw error, and `focus action=set` confirms only when focus is on the item or inside it.

## [0.24.35] - 2026-12-13

### Fixed

- Screenshots, GIFs, annotated captures and highlights of a QML item with `scale` or `rotation` now cover its drawn (transformed) area instead of the unscaled rectangle at its origin.

## [0.24.34] - 2026-12-13

### Fixed

- QML `mouse`, `scroll`, `keys` and `focus` aimed at an item whose window was closed or hidden now fail with a clear error instead of reporting `ok`. Minimized and background windows still work; `force=true` still sends the event.

## [0.24.33] - 2026-12-13

### Fixed

- `qt_item_view` reads cell text from Python item models whose `data()` returns a `QVariant` (PyQt), so `read`, `find` and `select` by text work on views such as Anki's sidebar.
- `qt_keys` and single key presses without a `ref` go to the open popup (menu, combo list) before the focused widget, so `Escape` no longer closes the window behind a context menu.

## [0.24.32] - 2026-12-13

### Fixed

- Release stopped probes and their Qt object references instead of retaining them through Python exit callbacks.

## [0.24.31] - 2026-12-13

### Fixed

- Reject stale Qt references after a probe restart in the same host instead of allowing edits to replacement objects.

## [0.24.30] - 2026-12-13

### Fixed

- Reduce retained PySide6 callable allocations when invoking methods on frequently replaced QML editors.

## [0.24.29] - 2026-12-13

### Fixed

- Disconnect signal spies on probe shutdown so the stopped probe no longer records events from a running QML application.

## [0.24.28] - 2026-12-13

### Fixed

- Close live highlight overlays and cancel their timers when the probe shuts down.

## [0.24.27] - 2026-12-13

### Fixed

- Release disconnected RPC client wrappers and processed request callbacks during long-running PySide hosts.

## [0.24.26] - 2026-12-13

### Fixed

- Avoid visible orphaned highlights after a Qt Quick capture fails or its target is destroyed.

## [0.24.25] - 2026-12-13

### Fixed

- Bound retained event history for shadowed QML signals on PySide6, including after a client clears the spy.

## [0.24.24] - 2026-12-13

### Fixed

- Release invalid Quick traversal wrapper holds so repeated discovery in a churning PySide6 app does not retain destroyed editors.

## [0.24.23] - 2026-12-13

### Fixed

- Retain temporary Qt Quick control click targets until refs expire, preventing PySide6 6.5.3 SpinBox interactions from invalidating the window's wrappers.

## [0.24.22] - 2026-12-13

### Fixed

- Retain Qt Quick popup owners and traversal wrappers until refs expire, preventing invalid-wrapper errors during PySide6 6.5.3 lookup. Repeated holds now retain each wrapper once.

## [0.24.21] - 2026-12-13

### Added

- Standalone Frida regression coverage for QGuiApplication and QApplication hosts that create their QML engine after attachment.

## [0.24.20] - 2026-12-13

### Fixed

- Keep Qt Quick locator wrappers alive throughout traversal so recycled Python identities cannot hide an existing target.

## [0.24.19] - 2026-12-13

### Fixed

- Wait for Qt Quick grab completion before releasing the result, and retain pending results safely across timeouts.

## [0.24.18] - 2026-12-13

### Changed

- Tool descriptions, following Glama's tool-quality (TDQS) feedback: `qt_check_visible`, `qt_dialog`, `qt_drag`, `qt_generate_locator`, `qt_graphics`, `qt_neighbors`, `qt_read_hint`, `qt_scroll`, `qt_select_instance`, `qt_set_value`, `qt_signals` and `qt_thread_check` now say when to use them and which sibling tool to use instead, and whether they change the app.
- `CONTRIBUTING.md` documents the tool naming convention (`qt_<verb>_<noun>` for single actions, `qt_<noun>` for tools that take an `action`).

## [0.24.17] - 2026-12-12

### Changed

- Tool descriptions, following Glama's tool-quality (TDQS) feedback:
  - `qt_wait_for` and `qt_wait_until` say they block and fail with an error on timeout, and point at each other and at `qt_expect`.
  - `qt_item_view` names its actions and says which ones change the view.
  - `qt_widget_details` and `qt_get_text` say what they return and which sibling tool to use instead.
  - A default-group description that names a tool from an opt-in group (`qt_window`, `qt_resize_sweep`, `qt_accessibility_audit`, `qt_emit_signal`) now says which group enables it, so the pointer is not a dead end in a default install.

## [0.24.16] - 2026-12-12

### Changed

- CI runs the `privata` module-privacy checker (`privata .`). Module-level names that no other production module uses are now private (leading underscore), including in tests that import them. Names that are used from outside their module are public and, where the module has an `__all__`, listed in it.
- `qtpy_mcp.server.mcp_server._instances` is now `instance_manager`, and `qtpy_mcp.probe` re-exports `QtWidgets` and `running_app` for the in-process client, so no module imports another package's private names.

## [0.24.15] - 2026-12-12

### Changed

- CI runs the `lapsed` dead-code finder (`deadcode src tests examples`, configured under `[tool.deadcode]` in `pyproject.toml`).

### Removed

- Unused helpers and write-only attributes the finder reported: `json_types.req_str` and `req_int`, `item_center_global`, `is_view`, `os_input.MODIFIER_KEYS`, `ERROR_METHOD_NOT_FOUND`, `untyped.FridaObject` and a few private functions and attributes.

## [0.24.14] - 2026-12-12

### Fixed

- Allow the Nuke exit regression to finish its startup and shutdown deadlines, and avoid a save prompt for its disposable script.

## [0.24.13] - 2026-12-12

### Fixed

- Record worker-thread signal spy events on the probe thread and discard queued events after stop.

## [0.24.12] - 2026-12-12

### Added

- Paired standalone animation and lifecycle capture checks across rendering configurations.

## [0.24.11] - 2026-12-12

### Fixed

- Validate expired and destroyed refs before probe dispatch, including drag sources and destinations.

## [0.24.10] - 2026-12-12

### Added

- Retained native-regression manifests, output and timeout stacks with CI artifacts and required normal-return checks.
- Regression coverage for one hundred QML view creation and destruction cycles.

## [0.24.9] - 2026-12-12

### Fixed

- Property waits report destroyed targets immediately when another RPC client removes a QML object.

## [0.24.8] - 2026-12-12

### Added

- Concurrent TCP client regression coverage for QML property writes and repeated reconnections.

## [0.24.7] - 2026-12-12

### Fixed

- Refuse synchronous property writes and slot invocation across QObject thread affinity.

## [0.24.6] - 2026-12-12

### Added

- Regression coverage for late QML engines, changing delegate identities and pending-grab teardown.

## [0.24.5] - 2026-12-12

### Fixed

- Capture embedded Qt Quick content and preserve solid-colored item captures.

## [0.24.4] - 2026-12-12

### Fixed

- Verify churn operation outcomes and Loader reference lifetime.

## [0.24.3] - 2026-12-12

### Fixed

- Guard focus-chain ownership and image buffers and test destroyed-target waits.

## [0.24.2] - 2026-12-12

### Fixed

- Add subprocess diagnostics for native crash regressions.

## [0.24.1] - 2026-12-09

### Fixed

- Deep QML tree traversal no longer overflows Python's recursion limit; snapshots and object trees cap depth, screenshots reject items with no visible area, and stale QML refs explain how to find a fresh target.

## [0.24.0] - 2026-12-08

### Added

- `os_input` setting (`--os-input`, `QTPY_MCP_OS_INPUT`): `minimal` (default), `on` or `off`. Where `input_mode="os"` is not offered the server removes it from the tool schema, tool descriptions and server instructions, and refuses a call that passes it (also inside `qt_batch`) with an error that points to `input_mode="qt"`. `minimal` keeps it only on `qt_drag` and `qt_keys`.

## [0.23.1] - 2026-12-07

### Fixed

- A QML function named like an inherited `QQuickItem` accessor (for example `scale`) now runs the QML function instead of the Python accessor. It is dispatched by name and declared Qt types (PySide6, PyQt5, PyQt6). PySide2 has no `Q_ARG`, so a typed call is impossible there and the inherited accessor is still called. On PySide6 colliding calls with more than three arguments are refused (QTMCP-009).
- `qt_close` stops at the first window that vetoes the close, and skips windows already closed with their widget, instead of closing again through the QWindow loop and `QApplication.quit()`, which showed repeated save prompts (QTMCP-011). Verified on stock Qt only.
- A reply to a client socket that was deleted without a `disconnected` signal is dropped with a debug log instead of raising (QTMCP-005 hardening; the Houdini read timeouts are not explained by this).
- The OS mouse move reads the cursor position back and retries once if it did not land; Qt Quick traversal checks an item is alive before enumerating its children (QTMCP-001 and QTMCP-010 hardening; neither reproduced).

## [0.23.0] - 2026-12-07

### Added

- `InProcessQtClient` and the `qtpy_mcp_inprocess` pytest fixture drive widgets and QML built in the test process: no subprocess, socket or desktop, `offscreen` by default.
- `qtpy_mcp_launch` starts apps headless (`QT_QPA_PLATFORM=offscreen`) by default; `headless=False` or `QTPY_MCP_HEADLESS=0` opts out, and `QTPY_MCP_HEADLESS=1` makes `qt_launch` headless by default.
- Tools that need a shown window are marked (`needs_window`) and say so in their description; the MCP server `instructions` tell agents to avoid `input_mode="os"` (it takes over the user's real cursor and keyboard and steals focus). New `docs/HEADLESS.md`. Background-window matrices (widgets, QML, VTK) verify every such tool works without taking the foreground.

### Fixed

- Synthetic input (`input_mode="qt"`) no longer asks the OS for the foreground: `qt_keys`, `qt_focus` and the Qt Quick key paths used `activateWindow()` / `requestActivate()`, which stole focus from the person using the machine. The target window is made active inside Qt only, and the previous active window is restored.
- `QtClient.call("keys", method="paste")` raised a duplicate-argument error; the method name is now positional-only.

## [0.22.0] - 2026-12-07

### Changed

- The default capability groups are `core`, `input`, `widgets`, `assert`, `lifecycle` and `attach`: find, read, drive and assert on an app, and start or attach to one. That is 48 tools and about 69 k characters of tool list, down from 69 tools and 103 k. **Behaviour change:** `window`, `evidence`, `app` and `vtk` are now opt-in. To get the previous default, start the server with `--capabilities=+window,+evidence,+app,+vtk` (or `QTPY_MCP_CAPABILITIES=+window,+evidence,+app,+vtk`). `eval` is still off unless asked for.
- `qt_batch` steps that are not in its method table are refused unless every group but `eval` is on, so a default server no longer runs `host_run` and the other methods of groups that are off.

## [0.21.0] - 2026-12-07

### Removed

- `qt_key_press`. Use `qt_keys(keys="Return", ref=...)`, which also takes chords, sequences and text. The `key_press` step of `qt_batch` is unchanged.

### Changed

- `qt_record_gif`, `qt_record_start` and `qt_record_stop` are one tool, `qt_record(action="gif" | "start" | "stop")`, with the same parameters and results. `stop` takes the `recording_id` that `start` returned.
- The descriptions of `qt_click`, `qt_type`, `qt_keys`, `qt_menu_items`, `qt_trigger_action`, `qt_find_anywhere` and the VTK tools say which neighbouring tool to use for what they do not cover.
- Across 0.20.0 to 0.21.0 the tool list goes from 72 to 69 tools and from about 68 k to 103 k characters (`scripts/measure_tools.py`), almost all of it the new parameter and tool descriptions. Use `--capabilities` to expose fewer tools.

## [0.20.1] - 2026-12-07

### Changed

- Rewrote the descriptions of 32 tools whose Glama TDQS grade was C or D, or that overlapped a neighbour (`qt_window`, `qt_environment`, `qt_dock`, `qt_find_min_size`, `qt_resize_sweep`, `qt_host`, `qt_trace`, `qt_visual_diff`, `qt_snapshot`, `qt_object_tree`, `qt_qml`, ...). Each now says what it returns, what it changes (and what it restores), what it needs, and which tool to use instead for a neighbouring job. `tests/test_tool_schema.py` fails when a description names a tool that does not exist.
- The tool list grows from about 91 k to 102 k characters with the longer descriptions.

## [0.20.0] - 2026-12-07

### Changed

- Every tool parameter now has a description in the tool list's input schema (`tools/list`). Descriptions are written once, in each tool's `Args:` docstring block, and moved into the schema; the block is no longer repeated in the tool description. A shared description covers `instance`. `tests/test_tool_schema.py` fails when a parameter has none.
- String parameters with a fixed set of values (`action`, `button`, `input_mode`, `kind`, `mode`, `condition`, `palette`, ...) are now enums in the schema, so a client sees the valid values before it calls. The values match what the probe accepts (`tests/test_tool_enums.py`). `qt_dialog` lists `open` (QML dialogs), which was accepted but undocumented.
- Tools carry MCP annotations (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`), derived from the existing `read_only` flag. `qt_batch` is hinted as not read-only because its steps can click and type, although `--read-only` still keeps it. `qt_close`, `qt_eval`, `qt_host`, `qt_window` and `qt_settings` are hinted destructive.
- The tool list is about a third larger because of the new parameter descriptions (about 68 k to 91 k characters; `scripts/measure_tools.py`).

## [0.19.3] - 2026-12-07

### Fixed

- `qt_keys` with `input_mode="os"` now activates the target window and checks that it is the foreground window before sending keys. It refuses with a clear error instead of reporting success while the keys land in another window.
- `qt_mouse` / `qt_scroll` with `input_mode="os"` hit-test the screen point before injecting: if another window covers the target it is raised first, and if it still is not the topmost window at that point the call refuses with a clear error instead of reporting `ok` after the click landed on the covering window. Covers widgets, `QQuickWindow` items and `QQuickWidget` hosts (QTMCP-001, mouse path).
- The probe shuts down cleanly when the host exits (`aboutToQuit` and an `atexit` backstop): it stops its server, sockets and recording timers, restores Qt's message handler and leaves the registry. A Qt callback that ran into Python after the host had begun finalising crashed Nuke 17.1 with an access violation in `python311.dll`. `install()` now returns a fresh probe, not a shut-down one.
- The probe prefers a Qt binding the host has already loaded (unless `QT_PREFERRED_BINDING` is set); a user-site PySide6 could be loaded into a Qt 5 host such as Houdini 20.5 and crash it.
- `qt_screenshot` of a native top-level window whose render is uniformly one colour (Houdini's main window grabbed as all black) falls back to a screen capture; the reply carries `capture_method` (`render` or `screen`).
- `qt_focus` on a QML item reports the host window, the render surface and whether focus was confirmed, instead of the internal `Offscreen` surface.
- The probe works in applications that use `QGuiApplication` (pure QML apps) instead of assuming `QApplication`.
- Typed QML function calls (`function echo(value: string): string`) no longer fail with `QMetaMethod invocation failed`; arguments and results go through the typed meta-method.
- A reply to a client that disconnected while its request ran no longer raises on a deleted socket; it is dropped and logged at debug level.
- `qt_close` skips top-level widgets the host already deleted (Nuke's menus) instead of raising during shutdown.

## [0.19.2] - 2026-12-07

### Fixed

- Fixed-port mode (`QTPY_MCP_PORT`) with a `QTPY_MCP_TOKEN` shorter than 16 characters failed to
  authenticate, because the probe ignores such a token. The server now stops at start-up with a
  message that says so.
- `qt_expect` on a password / `qtpy_mcp_secret` field could be used to guess its value (a
  `contains` check reveals it character by character). Comparisons against a secret field are
  now refused; `expected=""` still checks that it is empty.
- The audit log reduces typed text to its length for `qt_keys`, `qt_set_value` and `qt_dialog` too.
- `SECURITY.md`: the owner-only audit file is POSIX only; `--secrets` placeholders work for
  `qt_type`/batch typing only, not `qt_keys`.

## [0.19.1] - 2026-12-07

### Fixed
- CI: skip two flaky QML tests (`test_invisible_item_is_not_actionable`,
  `test_auto_wait_times_out_on_invisible_item`) whose first `findChild` intermittently returns
  nothing; documented in `tests/flaky.py`.


## [0.19.0] - 2026-12-07

### Added
- Nuke opt-in suite (`tests/nuke`, `QTPY_MCP_NUKE=<install dir>`): drives an untouched Nuke
  through `qt_attach` only. Covers Nuke's own knobs, menus and dialogs, two QML demos in a
  QQuickWidget and a QQuickView, capture, codegen and the remaining tools.
- `qt_attach` supplies the server's `Qt.py` to a target that has none (Nuke), in memory only.
- Visual diff and highlight work in hosts without Pillow, using Qt's `QImage`.

### Fixed
- `qt_environment` raised on item views (`QHeaderView.update()`).
- `qt_wait_for`, `qt_focus` and `qt_timing` (paint) did not see QML items inside a `QQuickWidget`.
- `qt_set_value` on a QML slider with a step size could end one step off; it now settles exactly.
- `qt_describe_layout` and `qt_drag` failed when QML destroyed an item during the call.
- The probe no longer imports Pillow at start-up.

## [0.18.2] - 2026-12-06

### Changed

- `typing.Any` and `typing.cast` are gone from `src/`. Qt objects, replies and JSON values now have real
  types: `qtpy_mcp.json_types` (the `JSON` aliases and narrowing helpers), structural protocols for the
  lazily imported QtQuick classes (`probe/_quick_protocols.py`), and named classes in
  `qtpy_mcp/untyped.py` for values from libraries without type information (VTK, Frida, Blender, and
  the probe's decoded replies). `getattr` is only used after a `hasattr` check.
- Tests and examples remain on the lint allowlist; converting them is a follow-up. Tests no longer
  type-check the depth of JSON replies (see the mypy override in `pyproject.toml`).

## [0.18.1] - 2026-12-06

### Changed

- Lint now bans `typing.Any` and `typing.cast` (ruff `TID251`, `ANN401`). Existing files are on a
  temporary allowlist in `pyproject.toml`; untyped third-party objects get a named class in
  `qtpy_mcp/untyped.py`, the only module allowed to import `Any`.

## [0.18.0] - 2026-12-06

### Changed

- Qt.py is no longer a base dependency: hosts such as Houdini bring their own. Install
  `qtpy-mcp[qt]` for a known-good pinned Qt.py (it combines with `[frida]`). The probe also
  finds Houdini's `hutil.Qt` and tolerates old Qt.py versions that lack some names.

### Fixed

- `qt_attach` into a Houdini that does not have qtpy-mcp installed: PySide2-safe queueing,
  the target's traceback in the error, and no helper object destroyed from the wrong thread.
- QML in a `QQuickWidget` host (Houdini Python Panels): items listed once, no "C++ object
  already deleted", keys reach items when the host is in the background, popups are found,
  and drags with a button held are delivered as drags.
- `qt_find_widget` no longer leaves Qt wrappers to Python's cyclic garbage collector. A parent
  wrapper freed before its children's made PySide delete the real children: a QML popup in
  Houdini could end up open and empty.
- `qt_screenshot(full_window=True)` captures the largest visible top-level window, not a
  zero-sized helper window some hosts keep around.

### Added

- The `qt` extra (`pip install qtpy-mcp[qt]`) pins a known-good Qt.py.
- Opt-in Houdini suite (`tests/houdini`, set `QTPY_MCP_HOUDINI`) and `docs/HOUDINI_PLAN.md`.

## [0.17.8] - 2026-12-05

### Fixed

- `qt_codegen` now handles one recording that spans several Qt apps. Each step is tagged with
  its app (`app1`, `app2`, ...); the generated test launches every app and sends each step to
  its own client (`qt_app1`, `qt_app2`). Pass the start commands as `app_commands`; `stop`
  says which instance each name was. Steps issued at once to different apps are kept in the
  order they were issued. Single-app recordings generate the same file as before.
- Two tools calling the same app at the same moment no longer open two connections to it.

## [0.17.7] - 2026-12-05

### Added

- Opt-in `tests/realapps` suite that drives the QML tools against real open-source Qt Quick apps; `AGENTS.md` now states that QML is a first-class requirement.

## [0.17.6] - 2026-12-05

### Removed

- The `QTPY_MCP_ALLOW_ATTACH` policy added in 0.16.0. It only duplicated what the OS already
  enforces for Frida. Disable the `attach` capability group to turn `qt_attach` off.

## [0.17.5] - 2026-12-05

### Added

- `qt_drop`: drop files, text, HTML or raw MIME data from outside the app onto a widget (the
  nearest ancestor that accepts drops receives it) or a Qt Quick item (via its window's
  `DropArea`). `qt_drag` needs a source widget inside the app; this does not.

## [0.17.4] - 2026-12-05

### Fixed (QML / Qt Quick)

- `qt_set_value` on a Quick `Slider`, `SpinBox` or `ComboBox` changed the value but then failed
  with a blank error; it now returns the result.

### Added (QML / Qt Quick)

- `qt_menu`, `qt_menu_items` and `qt_trigger_action` work on QML `MenuBar`, `Menu`, `Action`
  and controls with an `action`.
- `qt_read_hint(kind="tooltip")` reads `ToolTip.text` from a Quick item.
- `qt_generate_locator` and `qt_codegen` accept Quick items (`kind: "quick"`; strategies
  `object_name`, `qml_id`, `text`, `tree_path`).

## [0.17.3] - 2026-12-05

### Fixed

- QML: `qt_widget_details` and related tools could raise `QMetaObject already deleted` on PySide
  after other Quick items had been created and destroyed (PySide reused a stale wrapper at the
  same address). Meta-objects are now checked and rebuilt, and the inherited-method count no
  longer uses the cached `QQuickItem.staticMetaObject`.

## [0.17.2] - 2026-12-05

### Fixed

- QML: the first `qt_find_widget` (and other tree walks) right after `qt_launch(qml=...)` found
  nothing or failed with "C++ object already deleted": PySide dropped the window wrapper between
  calls and the content item's wrapper died with it. Window wrappers are now kept alive.

## [0.17.1] - 2026-12-05

### Fixed

- Intermittent segfault in the Linux PySide6 suite: finding `QQuickWidget`s walked
  `QApplication.allWidgets()`, which includes widgets that are being destroyed. It now walks the
  live widget tree (`topLevelWidgets()` plus `findChildren`).
- Segfault in the Linux PySide6 suite during real-mouse drags (`qt_drag` with `mode="mouse"`):
  the drag watcher was an application-wide event filter, so PySide wrapped every object of every
  event and crashed inside shiboken. It is now installed only on the source and destination
  widgets (found with a native `gdb` backtrace on the CI runner).

## [0.17.0] - 2026-12-05

### Added

- QML: `qt_window`, `qt_resize_sweep`, `qt_find_min_size`, `qt_layout_check` and `qt_timing`
  work on Qt Quick windows and items (`clipped_by_window` and `text_truncated` issues).

### Changed

- QML: tools built on widget-only concepts (`qt_dock`, `qt_menu`, `qt_menu_items`,
  `qt_trigger_action`, `qt_read_hint` tooltips, `qt_generate_locator`, `qt_graphics`,
  `qt_scene_snapshot`, `qt_vtk_*`) reject Quick refs with an error naming the tool to use.
- Every tool now has a proven QML row in `tests/test_qml_coverage.py`; `docs/QML_STATUS.md`
  is rewritten around the current state.
- Shorter descriptions for 13 tools (`qt_launch`, `qt_find_widget`, `qt_screenshot`, `qt_codegen`,
  `qt_eval` and others): they say what the tool is for and leave out internals.

## [0.16.0] - 2026-12-04

### Changed (behaviour change)

- `qt_attach` now refuses targets owned by another user or running elevated, and refuses
  targets whose owner it cannot read. Same-user, non-elevated targets work as before. Set
  `QTPY_MCP_ALLOW_ATTACH=any` in the MCP server's environment to restore the old behaviour,
  or `off` to disable attach. The `attach` capability group can also be disabled.
- `QTPY_MCP_HOST` must be a loopback address and registry entries with a non-loopback host
  are ignored. `QTPY_MCP_TOKEN` shorter than 16 characters is ignored with a warning.
- Generated probe tokens are now 256 bits (was 128).

### Added

- Rewritten threat model in `SECURITY.md`.
- Registry hardening: owner-only ACL on Windows, 0700/0600 and ownership checks on POSIX.
- Probe requests are capped at 4 MiB; token comparison no longer raises on non-ASCII input.
- Optional audit log (`QTPY_MCP_AUDIT_LOG`) with redaction.
- Text of password-echo fields (and widgets with `qtpy_mcp_secret=True`) is redacted in
  snapshots, details, `qt_get_text`, search, `qt_expect` and traces, including QML
  `TextInput` / `TextField` items with a non-normal `echoMode`.
- `SECURITY.md` documents `qt_eval`, `qt_launch`, the HTTP transport and capability groups.

## [0.15.1] - 2026-12-04

### Added

- An opt-in real-world verification suite (`pytest -m real`) that drives every tool family
  through the MCP server against a separate widget-app process, including modal dialogs,
  blocked GUI threads, app exits, and optional OS-level input.
- Cross-platform real-world CI, `docs/VERIFIED.md`, a DCC verification checklist, and expanded
  Blender smoke coverage for `qt_host`.

### Fixed

- Default clicks now target the clickable region of stretched check boxes and radio buttons.
- Probe replies are matched by request ID, concurrent calls do not block each other, and
  timeouts identify a potentially blocked GUI thread.
- A test server in `tests/test_probe_client_replies.py` never closed its connections, which
  hangs `Server.wait_closed()` on Python 3.12+ and stalled CI jobs.
- CI jobs have a `timeout-minutes` cap and pytest has a per-test timeout (`pytest-timeout`).

## [0.15.0] - 2026-12-04

### Changed

- CI reports coverage and fails the Linux/PySide6/3.12 job below 60% (currently about 73%).
- README: relative links are now absolute so they work on PyPI, and `pyproject.toml` gains
  `[project.urls]`.

### Added

- README stability table (stable, beta, experimental per tool group), release checklist,
  deprecation policy and written 1.0 criteria in `CONTRIBUTING.md`.

## [0.14.0] - 2026-12-04

### Added

- Server configuration files, HTTP transport, secret placeholders, output management and idle
  instance cleanup.

## [0.13.0] - 2026-12-04

### Added

- `qt_generate_locator`: the most stable ref-free locator for a widget (objectName,
  accessible name, unique text, neighbour, tree path), with an explanation, a stability
  rating and a uniqueness check. The locator format carries `version` and `kind` so QML
  items can be added later.
- `qt_codegen` (`start`, `status`, `stop`): records an agent's tool calls into a runnable
  pytest file built on `qtpy_mcp.client` and the pytest plugin. Widgets are stored as
  locators, never refs.
- `qtpy_mcp.client.codegen.locate` and `emit_pytest_source`; `Recorder` calls can carry
  locators and a text assertion.
- README: documentation of the client library, pytest plugin, locators and codegen.

## [0.12.0] - 2026-12-04

### Added

- QML / Qt Quick implementation and coverage suites built on one shared resolver
  (`probe/_quick.py`). The verified scenarios are listed in `docs/QML_STATUS.md`; unsupported
  or unverified integrations remain explicitly listed there rather than implied to work.

### Fixed

- `qt_widget_details` (and every property read) on a Quick item no longer corrupts the heap on
  PyQt6: `QQmlListProperty` properties are summarised through the QML engine instead of being
  read with `QObject.property()`.

## [0.11.0] - 2026-12-04

### Added

- QML coverage audit (`tests/test_qml_coverage.py`): every MCP tool must declare whether it
  handles Quick refs, rejects them with a documented error, or is not ref-based; adding a tool
  without a declaration fails the test. `docs/QML_STATUS.md` lists the per-tool state and the
  open QML gaps; `tests/test_qml_current_behaviour.py` and a `.qml` fixture pin what existing
  tools do on a Quick window today.

## [0.10.6] - 2026-12-04

### Added

- `qt_invoke_slot` takes `args`: JSON values converted to the slot's declared parameter types
  (integers, `double`, `bool`, `QString`, `QStringList`, `QVariantList`, `QVariantMap`,
  `QVariant`) and returns the slot's result as JSON. Wrong types are errors. Only methods in
  the Qt meta-object can be called. The client's `invoke_slot` takes `args` too.
- `qt_eval` (group `eval`, **off by default**): run Python in the app on the GUI thread with
  `widget`, `app` and the Qt modules in scope; returns the value, printed output or a
  traceback, with a timeout and output-size limits. It is equivalent to code execution and
  needs both `--capabilities +eval` on the server and `QTPY_MCP_ALLOW_EVAL=1` in the app.

### Changed

- `qt_invoke_slot` on a name that is not a slot, signal or invokable now raises an error
  instead of returning `failed`.
- The `eval` capability group is no longer empty: it holds `qt_eval` (still off by default).

## [0.10.5] - 2026-12-04

### Added

- Capability groups (`qtpy_mcp.server.capabilities`): every tool is tagged with one group
  (`core`, `input`, `widgets`, `window`, `evidence`, `assert`, `app`, `lifecycle`, `attach`, `vtk`, and a
  reserved, empty `eval`) through the `@qt_tool(group=..., read_only=...)` decorator.
  `--capabilities` / `QTPY_MCP_CAPABILITIES` choose the groups (default: all but `eval`); `--read-only` /
  `QTPY_MCP_READ_ONLY=1` keep only tools that never change the app. A disabled tool is not
  listed and is rejected if called; `qt_batch` steps obey the same rules.
- `scripts/measure_tools.py` prints the size of the tool list a client receives.

### Changed

- Shorter tool descriptions and no auto-generated `title` keys in tool schemas: the tool
  list went from 71,065 to 58,661 characters (about 17,800 to 14,700 tokens). Tool names
  are unchanged.

## [0.10.4] - 2026-12-04

### Added

- `qt_launch(qml=...)`: start a bare `.qml` file with no Python wrapper, with `mode`
  (`engine` or `view`), `initial` properties, a Quick Controls `style` and `context`
  singleton files. It is mutually exclusive with `command`. Also available to Python callers
  as `qtpy_mcp.client.launcher.launch_qml_and_wait`. A QML load error, or a binding without
  QtQuick, fails the call with the QML messages. Using QML refs in other tools (find, click,
  ...) depends on the separate QML branches; the launcher only needs the probe to register.

## [0.10.3] - 2026-12-04

### Fixed

- Type checking now uses Qt.py's own `Qt-stubs` and `types-PySide6` instead of permissive local
  stubs that hid every Qt type behind `Any`. Removed `stubs/Qt/`, `mypy_path`, stale
  `type: ignore` comments and the tests mypy exemption for `attr-defined` and friends; fixed the
  `mypy --strict` errors this exposed (no behaviour change). Added `probe._qt.running_app()`
  for `QApplication.instance()`, which may be `None`.
- Raised the `Qt.py` lower bound to 2.0.3, the first release whose stubs build on `types-PySide6`.

## [0.10.0] - 2026-12-04

### Added

- `qt_launch` and `qt_close`: start a Qt app with the probe enabled (waits until it registers,
  options `args`, `cwd`, `env`, `startup_timeout`, `binding`, `offscreen`, `keep_alive`),
  and close it again (graceful quit, `force=True` terminates). Launched apps are stopped
  when the server exits. A crashed or never-registering app returns an error with its
  captured output. Supersedes PR #12. The `qml=` option followed in 0.10.1.

## [0.9.0] - 2026-12-03

### Added

- Evidence and diagnostics: visual regression (`qt_visual_diff`), trace folders
  (`qt_trace`), widget highlighting (`qt_highlight`), accessibility audits
  (`qt_accessibility_audit`), and event-loop or paint timing (`qt_timing`).

## [0.8.0] - 2026-12-03

### Added

- `qtpy_mcp.client`: the probe's JSON-RPC methods as plain Python functions, synchronous
  (`QtClient`) or `async` (`AsyncQtClient`) — connects straight to the probe's TCP socket,
  no MCP server or agent needed (PR8).
- A `pytest` plugin (registered via a `pytest11` entry point): `qtpy_mcp_launch` starts a
  command with the probe enabled, waits for it to register, and tears it down
  automatically; `qtpy_mcp_settings_env` gives each test a throwaway `QSettings` location;
  a screenshot of every app still open is saved under `test-artifacts/` when a test fails.
- `qtpy_mcp.client.codegen`: record a sequence of probe calls and emit a runnable pytest
  file skeleton built on the two pieces above.
- `qtpy_mcp.client.launcher.launch_and_wait`: a synchronous, self-contained
  launch-and-wait-for-registration helper (no MCP server, no event loop in the caller).

## [0.7.0] - 2026-12-03

### Added

- Attach the qtpy-mcp probe to already-running CPython applications through Frida.

## [0.6.0] - 2026-12-03

### Added

- Application control: `qt_emit_signal`, `qt_signal_spy`, `qt_settings` (with isolation), `qt_clipboard`, `qt_animations` (best-effort animation fast-forward), `qt_stub` (file dialogs, network) and `qt_host` (Houdini, Blender, Maya, Nuke helpers; untested against real DCCs).

## [0.5.0] - 2026-12-03

### Added

- Reliability and assertions: every input/action tool (`qt_click`, `qt_type`,
  `qt_key_press`, `qt_trigger_action`, `qt_set_property`, `qt_invoke_slot`) now
  auto-waits for its target widget to be visible, enabled and positionally stable before
  acting, with a per-call timeout (`wait_timeout_ms`) and a screenshot embedded in the
  timeout error. `qt_expect(ref, kind=...)` asserts text, enabled, checked, visible,
  focused, count, geometry, property or model-data state, with an optional retry window
  (`timeout_ms`) and a readable diff on mismatch. `qt_wait_until` adds window/dialog
  appears or closes, busy cursor ends, animation finished, event loop idle and signal
  emitted.

## [0.4.0] - 2026-12-03

### Added

- Widget-specific actions: `qt_set_value`, `qt_item_view`, `qt_menu`, `qt_read_hint`, `qt_container`, `qt_dialog`, `qt_graphics` and `qt_qml` (combo/spin/slider/date values, item-view find/select/expand/edit/sort, menus by path, status bar and tooltips, standard dialogs, tabs/pages/scroll areas, QGraphicsView click/drag, QML item tree when QtQuick is installed).

## [0.3.0] - 2026-12-03

### Added

- Windows and responsive layout: `qt_window` (resize, move, maximize, minimize, restore,
  fullscreen, close), `qt_resize_sweep` (layout issues and a screenshot at each size),
  `qt_find_min_size` (smallest size with no new clipping), `qt_dock` (float, dock, tab, move,
  resize, save and restore layouts for docks and toolbars) and `qt_environment` (font,
  light/dark palette, right-to-left, locale; DPI is best-effort via a font scale).
  `qt_layout_check` also reports `text_overflow` and `text_elided`.

## [0.2.0] - 2026-12-03

### Changed

- Every merge to `main` now requires a version bump and changelog entry, then automatically
  builds, publishes to PyPI, tags, and creates a GitHub release.

### Added

- Spatial understanding: `window_rect`/`screen_rect` on widgets; `qt_find_widget(relation=, to=)`; `qt_neighbors` (pixel gaps); `qt_describe_layout` (rows, columns, tab order, label buddies); `qt_screenshot(annotate=true)` numbered boxes; `qt_check_visible` (occlusion, clipping, z-order).
- Input tools: `qt_mouse` (double/triple click, press/release, move, hover, context menu), `qt_scroll`, `qt_drag` (drag and drop with real MIME events, list/tab/dock reordering, rubber band, splitter handles), `qt_keys` (chords, sequences, key down/up, Unicode text, paste, IME commit) and `qt_focus` (get/set/Tab walk). `input_mode="os"` sends real OS input (Windows SendInput, X11 XTest, macOS CGEvent); the default stays Qt-synthesized.

## [0.1.0] - 2026-10-22

First release of `qtpy-mcp`, a fork of [0xCarbon/qt-mcp](https://github.com/0xCarbon/qt-mcp)
(MIT OR Apache-2.0) rebuilt for Qt.py and for live DCC sessions.

### Added

- Qt.py everywhere: PySide6, PyQt6, PySide2 and PyQt5 all work; inside a DCC the host's
  binding is used. Select one with `QT_PREFERRED_BINDING`.
- Many applications at once: each probe registers itself (pid, name, port, token) in a
  per-user registry; one MCP connection addresses any of them with the `instance` argument,
  matched by window title, process id (`1252151`, `pid:1252151`, `houdini-1252151`), name or
  id. Ambiguous references return an error listing the candidates. New tools
  `qt_list_instances`, `qt_select_instance`, `qt_find_anywhere`.
- Semantic widget search by text, window title, class, objectName, placeholder, tooltip,
  whatsThis, statusTip, accessible name/description, tab text, dynamic properties and
  style sheet (`qt_find_widget`, `qt_screenshot` with `describe=`), with fuzzy ranking.
- GIF recording that works on Windows, Linux and macOS: `qt_record_gif`,
  `qt_record_start`, `qt_record_stop`.
- Probe authentication with a per-process token; ephemeral ports.
- Examples for Blender and Houdini; `mypy --strict`, ruff and a Qt-binding test matrix in CI;
  tag-triggered PyPI releases via trusted publishing.

### Changed

- Package and module renamed to `qtpy_mcp`; Python 3.10+ (upstream required 3.12).
- Errors raised by tools are now visible to the model (`ToolError`), on `mcp` 2.x.

### Credits

- Tool set, probe and test suite originate from `qt-mcp` by the 0xCarbon contributors.
