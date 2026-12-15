# What has actually been run

This page lists what was run against a real application, where, and when. Anything not
listed as **PASS** has not been verified. "Verified" here means an automated or scripted
check ran for real against a separate Qt process, not a fake or a stub. Fake-backend unit
tests (for example `tests/test_dcc.py`, `tests/test_input.py`) prove wiring, not behaviour,
and are not counted.

Results: **PASS**, **FAIL** (known bug), **UNVERIFIED** (never run, or only run against a fake),
**CI** (the check exists and runs in the named workflow; results are in its run history, not
copied here until someone has seen them green and recorded the date).

## How to reproduce

```
uv sync --group dev --extra pyside6
uv run pytest -m real tests/real          # real tests; skipped in a normal `pytest` run
```

The tests start `tests/real/widget_app.py` as its own process (its own `QApplication` and
probe) and call tools through the MCP server exactly as an agent would. They run on the
`offscreen` Qt platform by default. Real operating-system input is never sent unless
`QTPY_MCP_REAL_OS_INPUT=1` and a real platform (`QTPY_MCP_REAL_PLATFORM=xcb|windows|cocoa`)
are both set; only CI sets them, on a virtual display.

## Tools against a real widget app

Environment: Windows 10, Python 3.14, PySide6 6.12.1, `offscreen` platform, separate process,
through the in-process MCP client. Run by the author of this page on 2026-12-04
(`tests/real/test_tool_families.py`, 27 tests pass, 3 OS-input tests skipped).

| Tool family | Tools | Result |
|---|---|---|
| Instances | `qt_list_instances`, `qt_select_instance` | PASS |
| Launch and close | `qt_launch` (command list, env), `qt_close(force=True)`; the instance is gone from `qt_list_instances` afterwards (`tests/real/test_launch_close.py`; the `qml=` option is not covered) | PASS |
| Inspection | `qt_snapshot`, `qt_find_widget` (plain, semantic, relation), `qt_find_anywhere`, `qt_widget_details`, `qt_object_tree`, `qt_list_windows`, `qt_neighbors`, `qt_describe_layout`, `qt_check_visible`, `qt_layout_check`, `qt_thread_check`, `qt_signals`, `qt_messages` | PASS |
| Images | `qt_screenshot` (widget, window, annotated), `qt_record` (`gif`, `start`, `stop`) | PASS |
| Input (Qt events) | `qt_click`, `qt_type`, `qt_keys`, `qt_mouse` (click, tab, hover), `qt_scroll`, `qt_drag` (slider handle), `qt_focus` | PASS |
| Properties and actions | `qt_set_property`, `qt_invoke_slot`, `qt_get_text`, `qt_trigger_action` (toolbar), `qt_menu`, `qt_menu_items`, `qt_batch` | PASS |
| Waiting and asserting | `qt_expect`, `qt_wait_for`, `qt_wait_until` | PASS |
| Semantic widgets | `qt_set_value`, `qt_item_view`, `qt_container`, `qt_read_hint`, `qt_active_popup`, `qt_graphics`, `qt_scene_snapshot`, `qt_dialog` (message box) | PASS |
| Windows | `qt_window`, `qt_resize_sweep`, `qt_find_min_size`, `qt_environment` (font), `qt_dock` | PASS |
| Evidence | `qt_visual_diff`, `qt_trace`, `qt_highlight`, `qt_accessibility_audit`, `qt_timing` | PASS |
| App control | `qt_emit_signal`, `qt_signal_spy`, `qt_settings`, `qt_clipboard`, `qt_animations` (list only), `qt_stub` (file dialogs) | PASS |
| Host | `qt_host` on an app that is not a DCC (reports no host, refuses `run`) | PASS |
| `qt_qml` | on a widget app (no QML roots) | PASS (QML itself is covered by the `qml-realapps` branch, not here) |

Not exercised against a real process, so **UNVERIFIED** in this environment:

- `qt_attach` (Frida): has its own opt-in tests (`tests/test_attach.py`, needs Frida and an
  explicit interpreter); not run for this page.
- `qt_vtk_scene_info`, `qt_vtk_screenshot`: need PyVista and a VTK widget.
- `qt_dialog` for file, colour and font dialogs; `qt_stub` network rules; `qt_drag` for real
  drag and drop between widgets; `qt_animations` advance/finish.
- Bindings other than PySide6 6.12.1 (PyQt5/6, PySide2) for the real-app suite. The ordinary
  suite already runs on those in CI; the real-app suite does not yet.
- macOS beyond the CI result above.

## Hard cases (real process)

Same environment and date. `tests/real/test_hard_cases.py`.

| Case | What is checked | Result |
|---|---|---|
| Modal dialog open during a tool call | a click that opens `QMessageBox.exec()` keeps its call pending; `qt_dialog` detects, accepts or rejects it meanwhile; the click then returns and the app sees the answer | PASS (after two fixes, see changelog 0.10.1) |
| Blocked GUI thread | a call made while a handler sleeps on the GUI thread fails with a readable "did not answer ... GUI thread is probably blocked" error; the late replies do not corrupt the next call | PASS (after a fix) |
| App exit mid-call | the call fails (no hang), the exit code is seen, later calls fail clearly, the instance disappears from `qt_list_instances` | PASS |
| Multi-monitor | not tested | UNVERIFIED |
| High DPI | `qt_environment(scale=...)` is best effort (it scales the font); a real `QT_SCALE_FACTOR` or OS scaling run was not done | UNVERIFIED |

## CI results seen on the draft PR (2026-12-04, GitHub-hosted runners, PySide6, Python 3.12)

From `real.yml` run 47377293139 on PR 28. Each runner is a throwaway machine.

| Environment | Result |
|---|---|
| Linux, Xvfb, xcb platform, real XTest input: all of `tests/real` incl. `input_mode="os"` mouse click, keyboard typing, wheel | PASS (28 passed, 1 skipped) |
| Linux, offscreen | PASS |
| Windows runner desktop, SendInput: all of `tests/real` incl. `input_mode="os"` | PASS (28 passed, 1 skipped) |
| macOS runner, cocoa platform (os input not enabled: needs an Accessibility grant) | see the note below; first run FAILED on the two modal-dialog tests |

Known limit found on macOS: Qt shows `QMessageBox.exec()` as a native alert there, which is
not a Qt widget, so `qt_dialog` reports "No dialog is open" and the call stays pending. The
real-app test app therefore sets `DontUseNativeDialog`; real macOS apps that use native
dialogs cannot be driven by `qt_dialog` (they can be stubbed with `qt_stub` for file
dialogs). Whether the modal tests pass on macOS with that option is recorded once CI has run.

## `input_mode="os"` (real cursor and keys)

Not run on the author's own desktop (it would drive the real pointer). On Windows 10 with the
offscreen platform the request is refused with "needs a real desktop" (PASS,
`test_os_input_is_refused_on_the_offscreen_platform`). Real runs are the CI rows above.
macOS CGEvent input: **UNVERIFIED**.

## DCC hosts

| Tool | Host | Date | Result |
|---|---|---|---|
| probe + `qt_find_widget`/screenshot | Blender (snap, headless, Xvfb) | - | CI (`ci.yml`, job "Blender smoke test"); the probe part existed before this page |
| `qt_host` info / run / selection | Blender | - | CI, same job, extended in this change. UNVERIFIED until the job is seen green |
| `qt_attach` into an untouched Houdini (no qtpy-mcp installed there) | Houdini Apprentice 20.5.654, PySide2 / Qt 5.15.2, Python 3.11.7 | 2026-12-05 | PASS, opt-in suite `tests/houdini` (`QTPY_MCP_HOUDINI=<install dir>`); not run in CI |
| `qt_host` (hscript run, info, selection, open_panel) | Houdini Apprentice 20.5.654 | 2026-12-05 | PASS, same suite |
| Tool families on a QML app docked as a Python Panel (find, details, property, click, type, keys, hover, popup, locator, layout, signal spy, drag, drop) | Houdini Apprentice 20.5.654 | 2026-12-06 | PASS, same suite (55 tests, none expected to fail; a QQuickWidget panel paints blank on screen, so the visible demo is a QQuickView panel); see docs/HOUDINI_PLAN.md section 0b and docs/HOUDINI_QML_NOTES.md |
| QML slider / button / list / DropArea against Houdini parameters and nodes | Houdini Apprentice 20.5.654 | 2026-12-05 | PASS, checked by value, same suite |
| `qt_screenshot`, `qt_record(action='gif')` on the docked QML panel and a Houdini Qt window | Houdini Apprentice 20.5.654 | 2026-12-05 | PASS (size and colour checks, 4 captures), same suite |
| `qt_codegen` over a QML session in Houdini | Houdini Apprentice 20.5.654 | 2026-12-05 | PASS: the recorded script compiles and replays against the live Houdini |
| `456.py` start-up path with qtpy-mcp not installed in Houdini | Houdini Apprentice 20.5.654 | 2026-12-05 | PASS, same suite |
| `qt_attach` into `hython` (no QApplication) | Houdini 20.5.654 | 2026-12-05 | PASS: returns an error |
| QML app in a floating window; `qt_scroll` (wheel, to bottom) and `qt_keys` `method="ime"` on QML | Houdini Apprentice 20.5.654 | 2026-12-05 | PASS, same suite |
| Modal Qt dialog opened inside Houdini (`QMessageBox`), answered with `qt_click` | Houdini Apprentice 20.5.654 | 2026-12-06 | PASS, same suite |
| Houdini's own `hou.ui.displayMessage` box | Houdini Apprentice 20.5.654 | 2026-12-06 | PASS for answering by key: `qt_keys` Return takes the default button, Escape the close choice. Its buttons are not Qt widgets, so they cannot be clicked |
| Attach into an untouched Maya (scrubbed environment, nothing of qtpy-mcp installed), `qt_host` (MEL info / run / selection / open_panel), `qt_eval` gating, `qt_close` | Maya 2027.3 trial (PySide6 6.8.3) | 2026-12-14 | PASS: `tests/maya` (opt-in, `QTPY_MCP_MAYA=<install dir>`, `-m maya`); see docs/MAYA_NOTES.md. Some tests need the fixes from the Maya bug-fix PRs |
| Widget, menu, dialog, item-view, graphics-view, window and input tools against Maya's own Qt UI and `maya.cmds` windows, effects checked through `maya.cmds` | Maya 2027.3 | 2026-12-14 | PASS in the same suite. Maya's Outliner and Channel Box are custom-painted, so `qt_item_view` refuses them clearly |
| QML (Controls and plain QtQuick demos) as a QQuickWidget in a `workspaceControl`, in a floating window, and as a QQuickView: every QML tool family, cross-boundary links to `maya.cmds`, screenshot, GIF, visual diff, codegen replay | Maya 2027.3 | 2026-12-14 | PASS in the same suite; Maya ships no `QtTest`, so QML input needs the no-QtTest path. Maya ships its own QML modules (no import path needed) |
| `qt_screenshot` (widgets, dialogs, menus, 3D viewport), `qt_record`, `qt_visual_diff`, `qt_highlight`, `qt_codegen` replay | Maya 2027.3 | 2026-12-14 | PASS in the same suite; the viewport needs the screen fallback for an OpenGL child |
| `input_mode="os"` (real OS input) | Maya 2027.3 | - | **PARTLY VERIFIED**: click, double click, drag and scroll passed once with the Autodesk licensing window closed; the rest is unverified |
| Maya 2024 and earlier (PySide2) | Maya | - | **UNVERIFIED**: not run |
| Attach into an untouched Nuke (`--nc`, nothing of qtpy-mcp in its environment, no start-up script), `qt_host` | Nuke 17.1v3 (non-commercial) | 2026-12-06 | PASS: `tests/nuke` (opt-in, `QTPY_MCP_NUKE=<install dir>`, `-m nuke`) |
| Nuke's own Properties-panel knobs (checkbox, float fields, name field, tabs) read and written through the widget tools and checked against `nuke` knob values, both directions | Nuke 17.1v3 | 2026-12-06 | PASS, same suite |
| Nuke menu bar (`qt_menu` list and trigger: Select All, Disable/Enable, Delete) and dialogs (`nuke.message`, `nuke.ask`, `nuke.getInput` answered through the tools) | Nuke 17.1v3 | 2026-12-06 | PASS, same suite. `getInput` is a plain `QDialog`, driven with widget tools |
| Two QML demos (plain QtQuick, QtQuick.Controls) as a QQuickWidget and as a QQuickView window in Nuke: every QML tool family, cross-boundary links (slider and knob, node creation, drag and drop), screenshot, GIF, visual diff, codegen replay, on-screen paint check | Nuke 17.1v3 (PySide6 6.5.3) | 2026-12-06 | PASS, same suite. Both hostings paint on screen. Nuke ships no QML modules: the tests fetch the matching PySide wheel's `qml` folder |
| Image diff and highlight in a host without Pillow (Nuke) | Nuke 17.1v3 | 2026-12-06 | PASS: Qt's `QImage` is used when Pillow is missing |
| Nuke 15 / PySide2 | Nuke 15 | - | **UNVERIFIED**: not run; nothing in the code is tied to PySide6 or Nuke 17 |
| `qt_scene_snapshot`, `qt_graphics` on a `QGraphicsView` built inside Nuke; `qt_close` on an attached Nuke (script cleared first) | Nuke 17.1v3 | 2026-12-06 | PASS, same suite (`test_inventory_graphics.py`, `test_zz_close.py`) |
| `qt_launch`, `qt_vtk_scene_info` | Nuke 17.1v3 | 2026-12-07 | `qt_launch`: NOT APPLICABLE (Nuke is attached, not launched with the probe; same as Houdini). `qt_vtk_scene_info` refuses a non-VTK widget with a clear error (no pyvista in Nuke), tested |
| `qt_vtk_screenshot` | Nuke 17.1v3 | 2026-12-07 | PASS: grabs any widget with `QWidget.grab()` first, so it works without VTK (`test_vtk_screenshot_grabs_any_widget_without_vtk`) |

To verify a licensed host, run the checklist inside it and paste the row it prints (only if
every step passed) into the table above, with the host version:

```
__file__ = r"/path/to/qtpy-mcp/examples/verify/dcc_checklist.py"
exec(open(__file__).read())
```

See the docstring of `examples/verify/dcc_checklist.py` for details. Report any FAIL step as a
bug instead of recording the row.

## Real widget apps from other projects

Only the in-repo `tests/real/widget_app.py` has been run. A pinned open-source PySide/PyQt
application has not been added: **UNVERIFIED**. QML real apps are the job of the
`qml-realapps` branch.

## Bugs found by this work

Each was fixed in its own commit with a regression test.

1. A default click on a stretched check box or radio button hit empty space and did nothing.
2. A click that opened a modal dialog left every other request on the same connection
   unanswered until the dialog closed.
3. A tool call to an app that did not answer within 30 seconds raised a bare `TimeoutError` (no
   message for the model) and left the late reply on the socket, to be read as the answer to the
   next call.
