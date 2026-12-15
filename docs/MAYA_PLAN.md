# Maya verification plan

Goal: show that every qtpy-mcp tool works on a real Maya 2027 (PySide6 6.8.3, Qt 6.8, Python 3.11),
on Maya's own Qt UI and on QML run inside Maya. Each tool must either work, or refuse with a
clear, documented reason. Interactive input (clicks, drags, keys, wheel, hover) and image
output (screenshots, GIFs, visual diff, highlight) are checked by their effect on Maya:
scene state read back through `maya.cmds`, widget values, or pixel colours. A call that
merely returns without an error does not count as a pass.

Status legend: `[ ]` todo, `[x]` done, `[!]` bug found (linked to its fix).

Branch: `test/maya-verification` (worktree `.wt-maya`, based on `a9dbe38`).
Suite: `tests/maya` (opt-in: `QTPY_MCP_MAYA=<install dir>`, `-m maya`). CI skips it.

## 0. What past DCC work found (risk list to check on Maya first)

Taken from `docs/HOUDINI_PLAN.md`, `docs/NUKE_NOTES.md`, `docs/open-stress-issues.md`,
`docs/unreproduced-issues.md` and the git log (#47, #52, #54, #63-#66 and the later QML
lifetime fixes):

- [ ] **Qt.py lookup**: the host may lack Qt.py, or ship an odd copy (Houdini's `hutil.Qt`,
  a namespace package shadowing `Qt`). Check what Maya 2027 ships and that attach copes.
- [ ] **No Pillow in the host**: image diff and highlight must fall back to `QImage`.
- [ ] **Attach timing**: attaching before the main window exists crashed Frida on Nuke.
- [ ] **Start-up modals** block attach and swallow clicks (Nuke's non-commercial box).
  Maya may show licence, "What's New", Customer Involvement or safe-mode dialogs.
- [ ] **Stale / unretained PySide wrappers**: QTMCP-002 (Maya 2025.3: `scene.addText()`
  wrapper came back as a plain `QGraphicsItem`, so text lookup failed). Reproduce in the
  Maya GUI session; fix with a cast/`wrapInstance` fallback if it recurs.
- [ ] **Recycled wrapper ids** hiding QML locator matches; popups collected between finds
  (garbage collector deleting real QML items through a cycle in the finder).
- [ ] **Shutdown crashes**: Nuke crashed on exit with the probe in (fixed in #54); PySide2
  `describe_layout` crashed at interpreter exit. Check `qt_close` and plain exit of Maya.
- [ ] **Item deleted mid-call** (`qt_describe_layout`, `qt_drag`): Maya rebuilds UI often
  (channel box, attribute editor, outliner rows) — exercise tools while it does.
- [ ] **Modal dialog blocks RPC**: a click that opens a modal dialog must return; later
  calls on the same connection must still be answered.
- [ ] **Cross-thread mutation refusal** (ce2f04e) must not refuse Maya's main-thread widgets.
- [ ] **QQuickWidget paints blank** on screen (Houdini). Check on-screen pixels in Maya.
- [ ] **QML import paths**: Nuke shipped no QML modules. Maya ships `<install>/qml`; check
  QtQuick, Controls, Layouts import without help.
- [ ] **Slow shiboken import stalls** (Houdini, 25 s). Time the first attach.
- [ ] **Stepped slider settling** for `qt_set_value`.

## 1. Set-up and attach

- [ ] Maya launched with a scrubbed environment (no `PYTHON*`, `QT_*`, `QML*`, `MAYA_*`
  except a throw-away `MAYA_APP_DIR`), no `userSetup`, no qtpy-mcp in its Python.
- [ ] `qt_attach` into the untouched Maya succeeds; the probe registers; `qt_list_instances`
  and `qt_select_instance` show it.
- [ ] Attach twice is safe; attaching to a missing PID says why.
- [ ] `qt_attach` into `mayapy` (no QApplication) returns a clear error.
- [ ] `qt_host`: `info` says maya; `run` runs MEL (`about -version`, `polyCube`);
  `selection` matches `cmds.ls(sl=True)`; `open_panel` opens a workspace control
  (`NodeEditorWindow`, `Outliner`), and an unknown name fails clearly.
- [ ] `qt_launch` with Maya: expected NOT APPLICABLE (Maya is attached, not launched with the
  probe). Confirm that the docs say so; test `qt_launch` of a plain QML file from the server
  still works on this machine.
- [ ] `qt_eval` is refused without the `eval` capability; with it enabled, it runs in Maya.

## 2. Maya's own Qt UI (widgets)

For each, the effect is checked through `maya.cmds` (attribute values, selection, existence).

### Discovery and reading
- [ ] `qt_snapshot` of the main window: has the menu bar, shelf, channel box, time slider.
- [ ] `qt_find_widget` by class, objectName, text; `visible_only` on and off.
- [ ] `qt_find_anywhere` (fuzzy) finds "Channel Box", "Outliner", a menu item.
- [ ] `qt_widget_details`, `qt_object_tree`, `qt_list_windows`, `qt_get_text`.
- [ ] `qt_neighbors`, `qt_describe_layout`, `qt_check_visible`, `qt_layout_check`.
- [ ] `qt_read_hint` (tooltip / status tip of a shelf button and a menu item).
- [ ] `qt_generate_locator` on Maya widgets; locator resolves back to the same widget.
- [ ] `qt_accessibility_audit`, `qt_thread_check`, `qt_messages` (Script Editor output
  and Qt warnings), `qt_signals`, `qt_settings` (read), `qt_environment` (change and reset).

### Actions and values
- [ ] `qt_click` on a Maya `cmds.button` / `checkBox` in a `cmds.window` built for the test;
  effect seen in Python state.
- [ ] `qt_type` into a `textField` / `floatField`; value read back with `cmds`.
- [ ] `qt_set_value` on `intSlider`, `floatSliderGrp`, `optionMenu`, `checkBox`, spin box.
- [ ] `qt_set_property`, `qt_invoke_slot`, `qt_emit_signal`, `qt_trigger_action`.
- [ ] Channel box: set `translateX` of a cube through the channel box widgets (it is a
  `QTableView`-like item view): `qt_item_view` count/read/select/edit; value checked with
  `cmds.getAttr`.
- [ ] Outliner: `qt_item_view` lists scene nodes; selecting a row selects the node in Maya.
- [ ] `qt_menu` list and trigger on Maya's main menu bar (Create > Polygon Primitives >
  Cube creates a cube; Edit > Select All); `qt_menu_items`, `qt_active_popup` on a
  torn-off or opened menu.
- [ ] `qt_container` on a tab widget (Attribute Editor tabs, `cmds.tabLayout`).
- [ ] `qt_dock` list on the main window; float / dock a workspace control.
- [ ] `qt_window` move / resize / raise on a `cmds.window`; `qt_resize_sweep`,
  `qt_find_min_size` on it.
- [ ] `qt_focus` get / set / next.
- [ ] `qt_batch` of several clicks in one round trip.
- [ ] `qt_clipboard` set and read.
- [ ] `qt_stub` file dialogs (then `cmds.fileDialog2` returns the stubbed path) and network.

### Dialogs
- [ ] `cmds.confirmDialog` (modal, opened from a deferred call): `qt_dialog` reads its
  buttons and answers it; the answer reaches Python.
- [ ] `cmds.promptDialog`: type text and accept; text read back.
- [ ] A plain `QMessageBox` and a `QInputDialog` parented to Maya's main window.
- [ ] A click that opens a modal dialog returns, and the next call is answered.

### Graphics view
- [ ] Maya's Node Editor (`QGraphicsView`): `qt_scene_snapshot` lists node items;
  `qt_graphics` click selects a node (checked with `cmds.ls(sl=True)`).
- [ ] A test `QGraphicsScene` with an unretained `scene.addText()` item: `qt_graphics`
  finds it by text (QTMCP-002).
- [ ] `qt_vtk_scene_info` refuses a non-VTK widget clearly; `qt_vtk_screenshot` grabs any
  widget.

## 3. Interactive input, both input modes

Every case runs with `input_mode` synthetic (Qt events) and, where the tool offers it,
`input_mode="os"` (real OS input to Maya's window, foreground handled by the tool).

- [ ] Click: Maya button, checkbox, shelf button (creates an object), menu bar item.
- [ ] Double click: rename a node in the Outliner, or a test widget that counts.
- [ ] Right click: context menu appears (`qt_active_popup`).
- [ ] `qt_mouse` hover shows a tooltip (`qt_read_hint`); press/move/release sequence.
- [ ] `qt_drag` within a widget (slider handle) and between widgets (Outliner row onto
  another to parent it; checked with `cmds.listRelatives`).
- [ ] `qt_drop` of external files / text onto a widget and onto a QML DropArea.
- [ ] `qt_scroll` wheel and to-bottom in the Script Editor history and the Outliner.
- [ ] `qt_keys`: shortcuts to a field, Return / Escape in dialogs, `method="ime"`,
  text into the Script Editor input and execute it (Ctrl+Return); effect checked.
- [ ] Viewport (OpenGL / DirectX `QWidget`): clicks reach it without error; screenshots of
  it are not blank (or a documented limit).

## 4. Screenshots, recording and visual checks

- [ ] `qt_screenshot` of the main window, a `cmds.window`, a menu, a dialog, the viewport,
  a QML item, a QQuickWidget, a QQuickView: correct size and not blank (colour checks
  against known colours set by the test).
- [ ] Screenshot with `annotate` / element boxes, region, scale options.
- [ ] `qt_record` GIF start / stop around an interaction; frame count > 1; frames differ.
- [ ] `qt_visual_diff` baseline then change (Pillow-free if Maya has no Pillow).
- [ ] `qt_highlight` with and without capture.
- [ ] `qt_timing` event loop and paint; `qt_animations` list / advance; `qt_trace`
  start / capture / stop.
- [ ] `qt_expect`, `qt_wait_for`, `qt_wait_until` (property, widget visible, window
  appears, event loop idle) on Maya widgets.
- [ ] `qt_codegen` start / record / stop; the generated script compiles and replays
  against the live Maya.

## 5. QML inside Maya

Two demos (plain QtQuick and QtQuick.Controls), each hosted three ways:
a `QQuickWidget` inside a Maya `workspaceControl`, a `QQuickWidget` in a floating window,
and a `QQuickView` window. Fixtures live in `tests/fixtures/maya/`.

- [ ] Maya's bundled QML modules import with no extra import path.
- [ ] Every QML-capable tool: find, details, get text, set property, `qt_qml`,
  `qt_qml_property`, invoke slot, click, type, keys, hover, scroll, drag (slider, drag
  handle onto a DropArea), drop, popups / ComboBox / Menu (`qt_active_popup`),
  locator and codegen, layout check, describe layout, neighbors, signal spy, expect,
  wait, highlight, screenshot, GIF, visual diff.
- [ ] Cross-boundary links: a QML slider drives a Maya attribute (`cmds.setAttr`) and a
  Maya attribute change updates the QML label; a QML button creates a Maya node; the
  QML list mirrors `cmds.ls`.
- [ ] On-screen pixels: the QQuickWidget inside a workspace control is not blank.
- [ ] Lifecycle: close the workspace control / window while refs are held; stale refs
  give a clear error, no crash. Reopen and repeat several times.
- [ ] Load: a 1000-row ListView, animations running while screenshots and GIFs run.

## 6. Robustness

- [ ] Refs to Maya widgets that Maya deletes (close a `cmds.window`, rebuild the Attribute
  Editor by changing selection) give a clear "destroyed" error.
- [ ] Many calls in a row and from several threads (concurrent RPC) do not crash Maya.
- [ ] `qt_close` quits an attached Maya cleanly (new scene first so nothing asks to save);
  exit code and stderr checked for a crash. Runs last (`test_zz_close.py`).
- [ ] Exit of Maya with the probe attached and QML open does not crash.

## 7. Output

- [ ] `docs/VERIFIED.md` Maya rows replace "UNVERIFIED".
- [ ] `docs/MAYA_NOTES.md`: what Maya taught us (like `NUKE_NOTES.md`).
- [ ] Each bug fixed at the narrowest layer with a CI-runnable regression test where possible,
  in its own commit.
- [ ] `ruff check`, `ruff format --check`, `mypy` clean.
