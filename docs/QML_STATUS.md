# QML (Qt Quick) status

Where each tool stands on QML, and what is still open.

## PR #33: verified scope

PR #33 adds the shared Quick resolver and the QML suites below. These are the support claims
made for this branch; a tool is not promised beyond the scenarios named here.

| Area | Verified scenarios | Tests |
|---|---|---|
| Core | Quick item/window resolution; property get/set/list/signals/methods/call; finding; snapshots; details; window listing; object tree; popups; spatial and accessibility | `tests/test_qml_core.py` |
| Input | Click/double-click/hover; typing/keys/focus; values; tabs/lists/table cells; scroll/drag; menus/dialogs; assertions/waits; signals and animations | `tests/test_qml_input.py` |
| Capture | Screenshots of items, windows and `QQuickWidget`; GIF recording; highlight; visual diff and annotation | `tests/test_capture_qml.py` |

The audit below is the baseline taken before #33. Its `unsupported` rows must not be read as
claims about this branch; they remain a conservative checklist until each row is connected to
a dedicated proof test. The explicit gaps below are still unsupported or unverified.

## Parity sweep (0.16.3)

Every MCP tool was called against a real launched QML app (`qt_launch(qml=...)`, PySide6 6.12,
offscreen) and the failures were fixed. Verified by `tests/test_qml_parity.py` and the
earlier QML suites:

| Area | Tools | Result |
|---|---|---|
| Menus and actions | `qt_menu`, `qt_menu_items`, `qt_trigger_action` | Work on `MenuBar`, `Menu`, `Action`, and controls with an `action` |
| Tooltips | `qt_read_hint(kind="tooltip")` | Reads `ToolTip.text`; `kind="status"` has no QML equivalent |
| Windows | `qt_window`, `qt_resize_sweep`, `qt_find_min_size`, `qt_list_windows` | Work on Quick windows |
| Layout | `qt_layout_check` | Flags zero-size controls, truncated text, items outside the window |
| Values | `qt_set_value` | Slider, SpinBox, ComboBox (the value was set but the reply failed) |
| Locators | `qt_generate_locator`, `qt_codegen` | Quick items: `object_name`, `qml_id`, `text`, `tree_path` (no `delegate` strategy yet) |

Not applicable to QML and rejected with a clear message: `qt_graphics`, `qt_scene_snapshot`
(need a `QGraphicsView`), `qt_dock` (needs a `QMainWindow`), `qt_vtk_*`.

Still unverified: PySide2 / PyQt5 / PyQt6 (the Quick tests run on PySide6 here), real
OS-level input (`input_mode="os"`) on Quick windows, and `qt_stub` for native dialogs opened
from QML. The `UNSUPPORTED` rows in `tests/test_qml_coverage.py` are the old baseline and have
not been flipped yet.

## Baseline audit (before PR #33)

How to read it:

- **On main** is checked by running the tests named in `tests/test_qml_current_behaviour.py`
  against a real `QQuickView` (PySide6 6.12, offscreen). "Read from code" means I read the
  source but did not run it.
- **Bindings:** the Quick tests run on PySide6 and PyQt6 only. On PySide2 and PyQt5 CI aborts the process as soon as a `QQuickView` is shown (offscreen, no OpenGL), so those tests are skipped with a reason. The Qt 5 behaviour is therefore unknown.
- **In-flight claim** is what the README of the unmerged QML worktree says
  (`qml-core`, `qml-input`, `qml-capture` under `.claude/worktrees/`). I read those files only.
  I did not run or check those branches, so every claim in that column is **unverified**.
- The machine-readable version of the "On main" column is the table in
  `tests/test_qml_coverage.py`. Run `pytest tests/test_qml_coverage.py -rx` to see the
  checklist. Flip a row there when a tool is fixed.

## Per-tool state

| Tool | On main | In-flight claim |
|---|---|---|
| `qt_qml` | Works: item tree with refs (`q1`...), verified | core: also includes popups |
| `qt_widget_details` | Works on a Quick item on PySide6 (verified). On PyQt6 it crashed the process (heap corruption on Windows, abort on Linux CI, also reproduced locally on Windows): a bug, not yet diagnosed | core: QML-aware details (id, declared properties, screen rect) |
| `qt_set_property` | Works on a Quick item, verified | not mentioned |
| `qt_object_tree` | Works from a Quick item ref, verified | core: Quick windows appear in the tree |
| `qt_snapshot` | Gap, verified: empty tree for a Quick window | core: Quick scenes appear |
| `qt_find_widget` | Gap, verified: finds nothing | core: match by objectName, id, class, text |
| `qt_list_windows` | Gap, verified: lists no Quick window | core: lists them |
| `qt_screenshot` | Gap, verified: "No visible window" without ref, "not a QWidget" with a Quick ref | capture: windows, items, `QQuickWidget` |
| `qt_visual_diff` | Gap, verified: same errors as `qt_screenshot` | capture: accepted |
| `qt_click` | Gap, verified: "not a QWidget" | input: real pointer events with actionability checks |
| `qt_get_text` | Gap, verified: "does not support text extraction" | not mentioned |
| `qt_record_gif`, `qt_record_start`, `qt_trace`, `qt_highlight` | Gap, read from code: use the QWidget-only screenshotter | capture: accepted |
| `qt_generate_locator` | Gap, read from code: walks QWidgets; Quick items are not supported yet | not mentioned |
| `qt_codegen` | Not ref-based: records agent tool calls as ref-free locators, never refs (the locators themselves are QWidget-based today) | not mentioned |
| `qt_timing` | Unknown, needs check | not mentioned |
| `qt_accessibility_audit` | Gap, read from code: walks widgets | core: QML controls |
| `qt_mouse`, `qt_scroll`, `qt_drag`, `qt_keys`, `qt_type`, `qt_key_press`, `qt_focus` | Unknown, needs check (likely QWidget only) | input: Quick items and windows |
| `qt_set_value`, `qt_container`, `qt_item_view`, `qt_dialog`, `qt_menu`, `qt_menu_items`, `qt_expect`, `qt_wait_until`, `qt_wait_for`, `qt_signals`, `qt_signal_spy`, `qt_emit_signal`, `qt_animations`, `qt_invoke_slot`, `qt_trigger_action` | Unknown, needs check | input: claims support for most of these |
| `qt_neighbors`, `qt_describe_layout`, `qt_check_visible` | Unknown, needs check | core: work on item geometry |
| `qt_window`, `qt_resize_sweep`, `qt_find_min_size`, `qt_environment`, `qt_dock`, `qt_read_hint` | Unknown, needs check | not mentioned |
| `qt_stub`, `qt_host` | Unknown, needs check | input: native dialogs from QML not stubbed |
| `qt_graphics`, `qt_scene_snapshot`, `qt_vtk_*` | Unknown, needs check what a Quick ref does | not mentioned |
| `qt_qml_property` | Does not exist on main | core: get, set, list, signals, methods, call |
| Connection and lifecycle tools (`qt_attach`, `qt_list_instances`, `qt_select_instance`, `qt_launch`, `qt_close`, `qt_record_stop`, `qt_messages`, `qt_thread_check`, `qt_settings`, `qt_clipboard`) | Not ref-based | not applicable |

## Gap list (plan section 9)

| Gap | State |
|---|---|
| `input_mode="os"` for dragging QML items | Gap: the input worktree lists it as a known gap itself. Not on main. |
| "Covered" check ignores `TapHandler` / `PointerHandler` items | Gap: listed as known by the input worktree. Not on main (no covered check exists there). |
| Native file dialogs opened from QML not stubbed by `qt_stub` | Gap: listed as known by the input worktree. Not checked on main. |
| `qt_qml_property(call)` on PySide2 | Gap: the core and input worktrees say `call` needs `Q_ARG`, absent in PySide2. Tool does not exist on main. |
| Items destroyed mid-walk are skipped silently | Gap: the core and input worktrees say they are skipped. Report-instead-of-skip fix is not written. |
| `qt_attach` (Frida) into a QML-only app, and an engine created after attach | Unknown, needs check. Not tried: needs a real QML-only app and Frida. |
| `qt_visual_diff` on Quick windows | Gap on main (verified). Capture worktree claims it. |
| `qt_trace` on Quick windows | Gap on main (read from code). Capture worktree claims it. |
| `qt_timing` on Quick windows | Unknown, needs check. |
| `qt_resize_sweep`, `qt_find_min_size` on Quick windows | Unknown, needs check. |
| `qt_environment` (DPI, palette) on Quick windows | Unknown, needs check. |
| `qt_host` and QML | Unknown, needs check. |
| Qt 5 vs Qt 6 | Unknown, needs check. Only PySide6 6.12 was available when this was written; PySide2/PyQt5 were not run. |
| One shared resolver (`_quick.py`, `_quick_input.py`, `_capture.py`) | Blocked until the QML branches merge (see below). |

## Follow-up work

1. Connect every verified PR #33 scenario to its row in `tests/test_qml_coverage.py`; remove
   obsolete strict xfails from `tests/test_qml_current_behaviour.py` as the corresponding
   behavior is proved.
2. Fix each remaining gap above, or give it a documented, tested error.
3. Re-run the supported Quick scenarios on PySide2 and PyQt5 and document differences.
