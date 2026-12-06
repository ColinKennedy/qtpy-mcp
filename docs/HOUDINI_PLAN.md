# Houdini verification plan

Goal: prove qtpy-mcp on a real Qt/QML host (Houdini Apprentice 20.5.654) by driving Houdini's
own Qt UI and a custom QML app docked inside it, as one seamless thing. Mostly no vision:
every check goes through tool output, properties and values. Screenshots are a small, named
exception (see section 8).

Status legend: `[ ]` todo, `[x]` done. Items marked **BLOCKER** gate everything after them.

## 0. Findings so far (verified on this machine)

- Houdini install: `C:\Program Files\Side Effects Software\Houdini 20.5.654\` (also 20.0.653).
- Binaries in `bin\`: `houdini.exe`, `happrentice.exe`, `hindie.exe`, `hython.exe`.
  Start Menu shortcut: `C:\ProgramData\Microsoft\Windows\Start Menu\Programs\Side Effects Software\Houdini 20.5.654\Houdini Apprentice`.
- Houdini embeds Python 3.11 and PySide2 (Qt 5.15) with QtQml, QtQuick, QtQuickControls2 and
  QtQuickWidgets (`python311\lib\site-packages-forced\PySide2\`). QML modules are in `qt\qml\`.
- All work is built and tested off the latest `origin/main` (`a4abd2e`, includes #39
  codegen across apps), on branch `test/houdini-verification`.
- **Policy (user decision):** `import Qt` (Qt.py) is an acceptable expectation of the host.
  Importing `qtpy_mcp` is NOT: Houdini must work without it on its path or installed.
- **Confirmed (see section 0b):** in headless `hython` with a clean environment,
  `import Qt` returned a namespace package (`Qt.__file__ is None`, no `QtCore`), probably
  because Windows' case-insensitive lookup matches Houdini's `qt\` folder. So
  `probe/_qt.py` failed there. This is hython, not the GUI; Houdini GUI ships Qt.py as
  `hutil\Qt.py` and it may import fine. An earlier hython run reported PySide6 only
  because my user site-packages leaked in. Tests must run with a scrubbed environment.
- `attach.py` injects the *server's* package directory into the target's `sys.path`, so the
  pure-Python `qtpy_mcp` package itself does not need to be installed in Houdini. Its
  dependencies and Python-version compatibility are the open risks (sections 1 and 2).

## 0b. Results (Houdini Apprentice 20.5.654, PySide2, Qt 5.15.2, Python 3.11.7)

Run the suite with `QTPY_MCP_HOUDINI=<install dir> pytest tests/houdini -m houdini`.

Confirmed:

- **Attach works in an untouched Houdini.** qtpy-mcp is not installed there, there is no
  `PYTHONPATH` and no startup script; `qt_attach` injects the probe and it registers.
- **Qt.py in Houdini.** Top-level `import Qt` is an empty namespace package in Houdini, and
  Houdini's real Qt.py is `hutil.Qt` (1.2.3, which lacks some names). The probe now resolves
  `Qt`, then `hutil.Qt`, and falls back to the PySide2 module for names old Qt.py lacks.
- **Houdini's own UI is mostly not Qt widgets** (OpenGL `RE_Window` windows), so native
  Houdini is driven through `qt_host` (hscript); Qt tools reach Python Panels and dialogs.
- **A QML app docked as a Python Panel is fully driveable**: find, details, set/expect
  property, click, type, keys, hover, popups (modal), tab switching, locators, layout tools,
  signal spy, screenshots (4 captures) and a recording. Houdini renames the host
  `QQuickWidget` to `QT_Feel`.
- **Cross-boundary goals, checked by value:** QML slider sets a Houdini parameter and the
  reverse; a QML button creates a Houdini node; Houdini nodes appear in the QML list; a QML
  list row dragged onto a QML `DropArea`; external text dropped on the `DropArea`.
- **`qt_codegen`** records a QML session in Houdini into a script that compiles.

Probe bugs found by this work, each now fixed:

- Qt.py resolution in hosts that shadow `import Qt`.
- `QTimer.singleShot(0, obj, fn)` is rejected by PySide2; attach now queues a slot call.
- Attach failures now carry the target's traceback; re-attach no longer destroys its helper
  from the wrong thread.
- "C++ object already deleted" on QML items (PySide frees temporary wrappers).
- QML items listed several times when a `QQuickWidget` sits under nested top-levels.
- Keys never reached a QML scene in a background host: they are now sent to the item.
- Pointer moves with a button held were sent as hover to a `QQuickWidget` (no drags).
- Popup contents were not found in a hosted scene.

Known limits:

- Fixed (was the open issue): in a full-suite run every popup opened without its content
  (a `CheckBox`, a `Button`), and the two popup tests had to be marked `xfail`. Cause: the
  finder's recursive helper referred to itself through its closure, a reference cycle that held
  every wrapper it had walked until Python's cyclic garbage collector ran. Collected in
  arbitrary order, a parent wrapper could be freed before its children's, and PySide then
  deleted the C++ children: QML's own view showed the popup open, no content children, and a
  null `verboseCheck`. Found by bisecting (the failure needs about 25 tests of wrapper
  traffic), then by running Houdini with `gc.disable()` (all 38 tests passed), then with
  `gc.DEBUG_SAVEALL`, which showed the popup's own items sitting in the collector's garbage.
  The finder now releases its wrappers when it returns. The popup tests pass in the previously
  failing configuration and the `xfail` marks are gone. Tried first and not the cause: wrapper
  ownership, keeping window content wrappers alive, the popup's layout in the fixture.
- Houdini's event loop is never idle (it keeps redrawing), so `event_loop_idle` waits time out;
  wait on values instead.
- Houdini's `RE_Window` panes are OpenGL windows: `qt_screenshot` returns them as one flat
  colour, so only Qt widgets and QML (a Python Panel, the Python shell editor) can be captured.
- `qt_keys` with `method="ime"` works on a QML field. Houdini once died during a manual
  session that used it before the key-delivery fix; I could not reproduce that afterwards.
- Also covered: the `456.py` start-up path (probe registers with no `qt_attach`, qtpy-mcp not
  installed in Houdini), `qt_attach` into `hython` (clean error: no QApplication), a second
  copy of the QML app in a floating window (driven by `root_ref`, captured), mouse-wheel and
  jump-to-bottom scrolling of a QML `ListView`.
- A recorded `qt_codegen` script replays against the running Houdini (a client for the live
  instance stands in for the launcher) and reproduces the slider value and the typed text.
- Dialogs: a modal Qt dialog opened inside Houdini (a `QMessageBox`, as a Python Panel would
  show) is found and answered with `qt_click`. Houdini's own `hou.ui.displayMessage` box is
  drawn by Houdini: it shows up as a new `RE_Window`, the probe keeps answering while it is
  open, but its buttons are not Qt widgets and `close()` is refused. It does take key events:
  `qt_keys` Return answers with the default button and Escape with the close choice. Pressing
  another button would need OS-level input (not tried: it moves the real mouse).

## 1. Production requirement: Houdini does not know qtpy-mcp exists (BLOCKER)

Houdini in production has no `qtpy_mcp`, no Qt.py, no pip access, often a locked
`PYTHONPATH`. Attach and probe must work anyway.

- [ ] 1.1 Write a clean-room harness: launches Houdini/hython with `PYTHONNOUSERSITE=1`,
      no `PYTHONPATH`, no `QTPY_MCP_*`, temp `HOUDINI_USER_PREF_DIR`. All Houdini tests use it.
- [ ] 1.2 Check in the GUI Houdini (not just hython) whether `import Qt` gives a usable
      Qt.py. If yes, the gap is hython-only: document it and move on. If no, write a failing
      test that imports `qtpy_mcp.probe` under the harness.
- [ ] 1.3 Qt.py packaging (user decision): users bring their own Qt.py; we do NOT vendor it.
      - Today `pyproject.toml` lists `Qt.py>=2.0.3` as a hard dependency. Check whether the
        server side (outside the host) needs Qt at all.
      - Add an optional extra (name to confirm, e.g. `qtpy-mcp[qt]`) that pins a known-good
        Qt.py from PyPI, tested in CI and with Houdini's own Qt.py.
      - Decide whether Qt.py leaves the base dependencies (so a host's own copy is never
        overridden by a pip install into its Python). Needs your OK; it changes default installs.
      - If 1.2 shows a real GUI failure, fix `_qt.py` to give a clear error naming the
        extra, not to bundle code.
- [ ] 1.4 Remove every other top-level third-party import from the probe path. Audit result so
      far: only `PIL` (Houdini ships Pillow) and `Qt`. Add a test that fails if a new
      non-stdlib import appears in `probe/` or `attach.py`.
- [ ] 1.5 Python-version compatibility: Houdini is 3.11, the server venv is 3.14. Probe source
      is injected as source text, so it must parse and run on 3.10-3.11. Add a check
      (compile every probe module with the oldest supported version's grammar).
- [ ] 1.6 Make sure injection cannot be shadowed by Houdini modules (name clashes with
      `Qt`, `hutil`, `PIL`). Use isolated import (private module name or `importlib` by path).
- [ ] 1.7 Clear, actionable error messages when attach cannot proceed (no CPython API
      exposed, no `QApplication`, import failure inside the target). Errors must reach the
      caller, not only the target's stderr.
- [ ] 1.8 The probe must work with `.pth`/env-var start (`QTPY_MCP_PROBE=1`) and with
      attach, both with `qtpy_mcp` absent from the target's own path.
- [ ] 1.9 Document the "Houdini knows nothing" flow in the README and `examples/houdini`.

## 2. Attach to a Qt window that already exists (BLOCKER)

- [ ] 2.1 Start Houdini Apprentice normally (no probe, no env vars), wait for the main window.
- [ ] 2.2 `qt_attach(pid=...)` with Frida; confirm the instance appears in `qt_list_instances`.
- [ ] 2.3 Verify attach works from a server whose Python version differs from Houdini's.
- [ ] 2.4 Verify attach when Houdini was started by the Start Menu shortcut (UAC/elevation,
      licence dialog open, splash screen still showing).
- [ ] 2.5 Attach twice (idempotent), attach after detach, attach while a modal dialog is up.
- [ ] 2.6 Attach to `hython` (no `QApplication` expected) and assert a clean, documented error.
- [ ] 2.7 Failure cases: wrong pid, Frida missing, protected process. Each returns a clear error.
- [ ] 2.8 Confirm the probe's thread: tools run on Houdini's UI thread and do not freeze Houdini.
- [ ] 2.9 If Frida cannot attach at all on this machine, record that as the result and design
      the alternative (for example a one-line snippet pasted into Houdini's Python shell or a
      shelf tool) so production users still have a path.

## 3. Launch with the probe (second path)

- [ ] 3.1 Temp `HOUDINI_PATH` with a `456.py` (and `pythonrc.py` variant) that enables the probe.
- [ ] 3.2 Launch Houdini through `qt_launch` and through a plain subprocess; both register.
- [ ] 3.3 Licence/first-run dialogs handled or dismissed by the harness (Apprentice).
- [ ] 3.4 Probe survives Houdini scene loads, new-file, and shelf/desktop changes.
- [ ] 3.5 Clean shutdown via `qt_close` without a "save changes?" hang; force-kill fallback.
- [ ] 3.6 `hython` headless: confirm what works without a GUI (`qt_host` hscript) and what
      is cleanly rejected.

## 4. Test infrastructure

- [ ] 4.1 New folder `tests/houdini/`, opt-in (env var `QTPY_MCP_HOUDINI=<install dir>`),
      skipped in CI and by default. Follow the pattern in `tests/real/`.
- [ ] 4.2 Local pytest is allowed for this suite only (user decision); everything else stays
      ruff/mypy-only locally.
- [ ] 4.3 Session-scoped Houdini fixture: one launch, many tests, teardown always kills it.
- [ ] 4.4 Reset fixture between tests: new empty scene, no stray dialogs, default desktop.
- [ ] 4.5 Real `.qml` fixtures under `tests/fixtures/houdini/` (AGENTS.md rule).
- [ ] 4.6 Logging of every tool call and reply to a file for post-mortems.
- [ ] 4.7 ruff + mypy --strict clean; `try` blocks stay single-statement (AGENTS.md).

## 5. The QML app (non-trivial) docked in Houdini

- [ ] 5.1 Python Panel (`.pypanel`) hosting a `QQuickWidget`, docked into a Houdini pane.
      Installed via the temp `HOUDINI_PATH`, not into the user's real prefs.
- [ ] 5.2 QML UI, built from real components:
      - slider, spinbox, text field, checkbox, combobox, switch, tab bar
      - `ListView` with a `Repeater`-built delegate, draggable items
      - `DropArea` accepting items and external drops
      - `Loader`-ed sub-page, a `Popup`, a `Menu`, a tooltip
      - `Component.onCompleted` state exposed via properties
- [ ] 5.3 Python-side bridge object exposed to QML (`QObject` with properties, signals, slots)
      so tests can read/write app state without pixels.
- [ ] 5.4 QML <-> Houdini link: slider drives a node parameter (`hou.parm`), a Houdini
      parameter change updates a QML property, a list of scene nodes feeds the `ListView`.
- [ ] 5.5 Panel works when the host has PySide2/Qt 5.15 only (no Qt 6 QML syntax).
- [ ] 5.6 Panel survives pane close, re-open, float, and desktop switch.

## 6. Tool-by-tool coverage

Each tool gets at least one test against Houdini's own widgets and one against the QML panel.
The tool list is `src/qtpy_mcp/server/mcp_server.py` (about 73 tools). Group as in the README.

### 6.1 Discovery and instances
- [ ] `qt_list_instances`, `qt_select_instance` (Houdini and a second app at once)
- [ ] `qt_find_anywhere`, `qt_host`
- [ ] Houdini widget and QML item found with the same ref flow; ref survives window changes

### 6.2 Finding and inspecting
- [ ] find by name, class, text, role, fuzzy, locator; `qt_generate_locator`
- [ ] widget tree, QML item tree, properties, accessibility, API inspector
- [ ] layout map, rects, relations, neighbors, occlusion, layout check
- [ ] tools on `QQuickWidget` find QML children and widget parents in one query

### 6.3 Reading and writing state
- [ ] get/set property on Houdini widgets and on QML items
- [ ] `qt_invoke_slot` with args; `qt_eval` (capability-gated) in Houdini and QML
- [ ] `qt_emit_signal`, `qt_signal_spy` on both sides
- [ ] `qt_settings`, `qt_clipboard`, `qt_stub` (file dialog in Houdini), `qt_animations`

### 6.4 Input
- [ ] click, double-click, right-click, hover on Houdini menus and QML items
- [ ] keyboard: type into a Houdini parameter field and a QML `TextField`
- [ ] focus, tab order
- [ ] scroll in the Houdini parameter pane and a QML `ListView`
- [ ] drag (mouse-level) within QML and within Houdini
- [ ] widget-specific actions: combo box, spin box, slider, menu, tab, tree/list

### 6.5 Drag and drop (cross-boundary)
- [ ] QML list item -> Houdini widget that accepts drops
- [ ] Houdini node / parameter -> QML `DropArea`
- [ ] `qt_drop` of external data (file URLs, text) onto both
- [ ] Verify result by values (new node, changed property), not pictures

### 6.6 Windows and layout
- [ ] list/raise/move/resize windows; dock, float and un-float the QML pane
- [ ] responsive layout: resize the pane, assert QML layout reflows
- [x] dialogs: a modal Qt dialog inside Houdini and QML `Popup` (see `test_dialogs.py`)
- [x] dialogs: Houdini's own `hou.ui.displayMessage` box is an `RE_Window`; its buttons are
      not Qt widgets and cannot be clicked, but `qt_keys` answers it: Return picks the default
      button and Escape the close choice (`test_dialogs.py`). Choosing a non-default button
      other than by Escape is not possible (Tab does not move focus in the box)

### 6.7 Reliability and assertions
- [ ] `qt_expect` for text, enabled, checked, visible, focused, count, geometry, property
- [ ] `qt_wait_until` for window, dialog, busy cursor, animation, idle, signal
- [ ] auto-wait timeouts while Houdini cooks or shows a busy cursor

### 6.8 App control and host
- [x] `qt_host` hscript, selection read, and run-command round trips
- [ ] `qt_launch`, `qt_close`, `qt_attach` (already in sections 2 and 3)
- [ ] batch tool, capability groups (`--caps`, `--read-only`), config file, audit log,
      secret redaction: confirm they hold on a real host

### 6.9 Evidence and codegen
- [ ] evidence/diagnostics bundle from a failed assertion in Houdini
- [x] `qt_codegen` records a session across Houdini and QML, then replays (uses #39)
- [ ] pytest plugin and `client` fixtures against Houdini

## 7. End-to-end goal scenarios (the "one thing" experience)

Done in `tests/houdini/test_cross_boundary.py`. Where the plan named a Houdini-side widget, the
test uses what Houdini actually offers: Houdini's own panes are OpenGL, not Qt, so 7.2 changes
the parameter with hscript, 7.3 adds the node with hscript (and also creates one from the QML
button), 7.4 (drag onto a Houdini widget) is not possible, 7.5 drags a QML row onto the QML
`DropArea` and drops external text on it, and 7.6 is covered without the viewport cook count.

Each is a single test that ends in a value check.

- [x] 7.1 Slide the QML slider; assert the Houdini node parameter changed and the viewport
      cook count increased.
- [x] 7.2 Change a Houdini parameter by typing into its field; assert the QML slider and
      label updated.
- [x] 7.3 Create a node via the Houdini network editor menu; assert it appears in the QML list.
- [ ] 7.4 Drag a QML list item onto a Houdini widget; assert the resulting scene change.
- [x] 7.5 Drag a Houdini item onto the QML `DropArea`; assert the QML model.
- [x] 7.6 Open a QML `Popup`, set a value, confirm, and check Houdini state.
- [x] 7.7 One instance, one ref space: a single flow that alternates Houdini and QML calls
      without re-selecting instances.
- [x] 7.8 Run 7.1 through 7.7 after attaching to an unmodified, already-running Houdini
      (no startup script, no installed package).

## 8. Screenshots (limited, deliberate)

Done in `tests/houdini/test_capture.py` and `test_zz_floating_qml.py`. 8.1 is replaced: Houdini's
main window is OpenGL and captures as one flat colour, so the Qt widget window capture uses
Houdini's Python shell editor instead.

Allowed only to prove capture works on whole Qt/QML windows. No pixel-based assertions
elsewhere.

- [ ] 8.1 One screenshot of the Houdini main window (non-empty, plausible size, not black).
- [x] 8.2 One screenshot of the docked QML panel (`QQuickWidget` grab path).
- [x] 8.3 One screenshot of a floating QML window (`QQuickWindow` grab path).
- [x] 8.4 One short recording (GIF) of the QML panel, only checking frame count and size.
- [x] 8.5 Cap: no more than these four captures in the whole suite; failure-evidence
      screenshots are attached only on error.

## 9. Bugs and fixes

- [ ] 9.1 Every defect found gets a failing test first, a narrow fix, and its own commit.
- [ ] 9.2 QML rule (AGENTS.md): any tool change is not done until QML behaviour is tested
      or rejected with a documented error.
- [ ] 9.3 Likely first fixes: section 1 (Qt.py gap), then anything attach reveals.

## 10. Docs and release

- [x] 10.1 Work happens on `test/houdini-verification`, branched from the latest
      `origin/main` (`a4abd2e`, which includes #39). Re-fetch and rebase before each push.
- [ ] 10.2 Update `docs/VERIFIED.md`: Houdini rows go from UNVERIFIED to results
      (version, date, pass/fail per tool).
- [ ] 10.3 Update README stability table (`qt_host`, `qt_attach`) and the Houdini example.
- [ ] 10.4 Update `src/qtpy_mcp/probe/dcc.py` docstring (it still says not verified).
- [ ] 10.5 CHANGELOG entry; version bump per repo convention.
- [ ] 10.6 Final `ruff` and `mypy --strict`; opt-in Houdini suite run locally and result recorded.

## 11. Order of work

1. 10.1 rebase, 4.x infrastructure, 1.1 and 1.2 (reproduce the Qt.py gap).
2. Section 1 fixes, until the probe imports in a clean Houdini.
3. Section 3 (launch path) smoke test, then Section 2 (attach).
4. Section 5 QML panel.
5. Sections 6 and 7, fixing bugs as found (section 9).
6. Section 8 screenshots, then section 10 docs.

## 12. Open questions

- Is Frida installable and permitted for Houdini's process on this machine (Apprentice,
  possible anti-tamper)? Decided by 2.2.
- Resolved: no vendored Qt.py; bring-your-own plus an optional pinned extra (1.3).
- Should the supported target Python floor stay at 3.10, given Houdini 19.5 uses 3.9?
  (Affects 1.5.)
