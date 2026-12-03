# Build plan

Turns [ROADMAP.md](ROADMAP.md) into **9 PRs, one per phase**. Each PR is built as a series of
small commits (listed below) so it can be reviewed commit by commit, ships with tests, and
leaves `main` working.

## Status (as of this writing)

All 10 PRs below (the 9 phases plus docs) are **built, pushed and CI-green**, each as its
own PR against `main`, none merged yet (that is a deliberate call left to the repo owner —
see PR1/#10 through PR9/#15, PR6/#18, PR7/#17, PR8/#16, and the docs PR/#9).

Three things are intentionally short of "complete," for reasons outside this plan's own
scope:

- **PR3 is only its safe subset.** `qt_launch` (start a command with the probe pre-enabled,
  control it by the pid/id it reports) is built and tested. Attaching to an **already
  running, un-instrumented** process — real process injection — was asked for twice
  (a stdlib/ptrace approach, then Frida) and declined both times on safety grounds. This
  is a permanent scope boundary, not a TODO; see SECURITY.md and the README.
- **Houdini was never run for real.** `hython` on the machine this was built on refuses to
  start at all ("No licenses could be found to run this application"). Every PR's claims
  about Houdini rest on `tests/fixtures/dcc_stub.py`, a stand-in process, not a real
  Houdini. Needs a licensed Houdini (or Apprentice) to verify for real.
- **`input_mode="os"` (real OS-level mouse/keyboard, PR2) was only verified against a
  fake backend in the test suite.** A real-desktop check was attempted during this work but
  the machine's session was locked (`GetForegroundWindow()` returned "Windows Default Lock
  Screen") every time it was checked, and sending real keystrokes at a locked screen risks
  mistyping into a password/PIN field — so it was not forced. Needs the session unlocked to
  verify for real.

Blender and a standalone on-screen Qt window **were** verified for real (not just
offscreen unit tests) for spatial queries, drag-and-drop, widget actions and resize
sweeps; two real bugs were found and fixed this way (`QAbstractListModel.columnCount()`
being private in PySide6, and the default `qt_drag` path being able to wedge the whole
probe on a real display) — neither offscreen test caught them.

Every PR: tests against the sample app and fake probes (existing pattern), `ruff` and
`mypy --strict` clean, a CHANGELOG entry, README tool table updated. Probe code goes in
`src/qtpy_mcp/probe/`, MCP tool wrappers in `server/mcp_server.py`.

## Order

```
PR1 Spatial ─┬─► PR4 Windows ──► PR6 Assertions ──► PR7 Evidence ──► PR8 Test runner
             └─► PR5 Widgets
PR2 Input ───┘
PR3 Attach by pid   (independent; can start any time)
PR9 App control     (independent; last)
```

## PR1: Spatial understanding
Answers "the widget above X" without screenshots.
- Window and screen coordinates on every widget (`window_rect`, `screen_rect`).
- `qt_find_widget(relation=above|below|left_of|right_of|inside|contains|overlaps|nearest, to=...)`
  and `qt_neighbors(ref)` with pixel gaps.
- `qt_describe_layout(window)`: rows and columns as text, tab order, label-buddy pairs.
- Numbered-box annotated screenshots; occlusion and z-order ("is it really visible?").

## PR2: Input
- Mouse: double and triple click, press/release, hover, move, scroll wheel, context menu.
- **Drag and drop** (widget to widget or point, real `QDrag`/MIME, reorder lists/tabs/docks,
  rubber-band select), splitter and dock handle drags.
- Keyboard: key down/up, chords, sequences, non-ASCII text, clipboard paste, focus walking.
- `input_mode="os"` option for real cursor and key events (SendInput, XTest, CGEvent).
  Default stays Qt-synthesized.

## PR3: Attach by process ID
`instance=<pid>` works with no `install()` and no environment variable.
- Discover running Qt processes on Windows, Linux, macOS.
- Attach with `sys.remote_exec` (Python 3.14+ targets).
- Fallbacks for older Python: Windows remote thread, Linux gdb/ptrace, macOS lldb; clear
  errors for missing permissions.
- Docs and SECURITY.md updated (attach crosses a privilege boundary; opt-out setting).
- **Not in this PR:** accessibility backend for C++ apps. Add later if wanted.

## PR4: Windows and responsive layout
- resize, move, maximise, minimise, restore, fullscreen, close.
- `qt_resize_sweep(sizes=[...])`: screenshot and layout issues at each size; find the minimum
  size where nothing clips; text overflow detection.
- Float/dock/tab docks, toolbars, saved layouts.
- Simulate DPI, font, light/dark palette, locale, right-to-left.

## PR5: Widget-specific actions
- Combo box, spin box, slider, dial, date/time (`qt_set_value`).
- Item views: find row by text, select, expand, edit cell, sort, read model data.
- Menus by path (`File > Export > PNG`), tool-button menus, status bar, tooltips.
- Standard dialogs (file, colour, font, message); tabs, stacked pages, scroll areas.
- `QGraphicsView` interaction and QML item inspection.

## PR6: Reliability and assertions
- Auto-wait before every action (visible, enabled, stable) with timeouts and a screenshot in
  the error.
- `qt_expect(...)`: text, enabled, checked, visible, focused, count, geometry, property,
  model data, with a readable diff.
- More waits: window/dialog appears, busy cursor ends, animation done, signal emitted.
- Stable locators: role + name, relation to another widget (from PR1).

## PR7: Evidence and diagnostics
- Visual regression: baseline, diff image, tolerance, ignore regions.
- Trace folder: per-action before/after screenshots and widget tree.
- On-screen highlight; accessibility audit; paint and event-loop timing.

## PR8: Test runner (no agent needed)
- `qtpy_mcp.client`: the same tools as plain Python functions.
- pytest plugin: fixtures to launch, attach and close; clean `QSettings`; artifacts on failure.
- Codegen: record actions, emit a pytest file.
- CI recipes: Linux offscreen/Xvfb, Windows, macOS.

## PR9: Application control
- Emit signals, signal spies, read what fired.
- `QSettings`, clipboard, fake time for animations, stub file dialogs and network calls.
- Host helpers for Houdini, Blender, Maya, Nuke (run a command, read selection, open a panel).

## Risks
- **PR3** is OS-specific and the riskiest. It can be built first, in parallel with PR1.
- **PR2** Qt-synthesized and real input behave differently for drag and drop; test both modes.
- **Tool count:** prefer options (`relation=`, `input_mode=`) over many tiny tools so agents
  are not overwhelmed.
- PR3 and PR5 are large; if review is too heavy, split them then, not before.
