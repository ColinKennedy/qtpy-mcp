# QML (Qt Quick) status

Every MCP tool either works on Qt Quick refs or rejects them with an error that names the tool
to use instead. `tests/test_qml_coverage.py` enforces that: each tool has a row, and each row
names the test that proves it. A new tool without a row fails the suite.

## What each tool does with a Quick ref

| Result | Tools |
|---|---|
| **Works** on items, windows and `QQuickWidget` | `qt_qml`, `qt_qml_property`, `qt_snapshot`, `qt_find_widget`, `qt_find_anywhere`, `qt_list_windows`, `qt_object_tree`, `qt_widget_details`, `qt_set_property`, `qt_active_popup`, `qt_accessibility_audit`, `qt_neighbors`, `qt_describe_layout`, `qt_check_visible`, `qt_layout_check`, `qt_screenshot`, `qt_visual_diff`, `qt_record`, `qt_trace`, `qt_highlight`, `qt_timing`, `qt_click`, `qt_mouse`, `qt_scroll`, `qt_drag`, `qt_type`, `qt_keys`, `qt_focus`, `qt_get_text`, `qt_set_value`, `qt_item_view`, `qt_container`, `qt_dialog`, `qt_invoke_slot`, `qt_wait_for`, `qt_wait_until`, `qt_expect`, `qt_signals`, `qt_signal_spy`, `qt_emit_signal`, `qt_animations`, `qt_window`, `qt_resize_sweep`, `qt_find_min_size`, `qt_menu`, `qt_menu_items`, `qt_trigger_action`, `qt_read_hint` (tooltips; `kind="status"` has no QML equivalent), `qt_generate_locator` |
| **Rejects** with a pointer to the right tool | `qt_dock` (use `qt_window` or `qt_qml`), `qt_graphics`, `qt_scene_snapshot`, `qt_vtk_scene_info`, `qt_vtk_screenshot` |
| **Takes no ref** | `qt_attach`, `qt_launch` (`qml=` runs a QML file), `qt_close`, `qt_list_instances`, `qt_select_instance`, `qt_codegen`, `qt_messages`, `qt_thread_check`, `qt_settings`, `qt_clipboard`, `qt_host`, `qt_stub`, `qt_batch`, `qt_environment` |

Notes on the table:

- Quick window tools (`qt_window`, `qt_resize_sweep`, `qt_find_min_size`, `qt_layout_check`)
  have no layout manager to ask. They report `clipped_by_window` (an item the window cuts off)
  and `text_truncated` (an elided `Text`). `qt_find_min_size` searches for the smallest size that
  adds no such issue.
- QML menus: `qt_menu` walks `MenuBar`/`Menu`/`Action`, and `qt_trigger_action` fires an `Action` or
  the `action` of a control. `qt_generate_locator` for a Quick item offers `object_name`, `qml_id`,
  `text` and `tree_path` (there is no `delegate` strategy yet).
- `qt_container` on a `SwipeView`/`StackLayout` lists page names (`pages`) and selects by name or
  index; a `StackView` supports `info` only (the application pushes and pops). `qt_item_view`
  `find` searches the first 2000 rows and says `truncated` when the view has more. On a
  `TableView`, `selected` lists the `selectionModel` cells and `select` adds the clicked cell to it
  when the delegate did not. `qt_set_value` takes `[first, second]` for a `RangeSlider`.
- `TreeView` rows are the flattened, expanded rows: `read`, `find`, `select` and `selected` use
  that numbering (a collapsed parent hides its children from `find`). A `ListView` with an
  integer model has no row data; `read` and `find` say so in `note`, and `find` reports whether a
  match came from the `model` or from `delegate` text.
- Windows-style (native) controls: on the `offscreen` platform the style draws nothing, so a
  `Slider` has zero size and `qt_set_value` rejects it as not actionable. On a real window the
  Windows, Fusion and Universal styles all set correctly. Test native styles on a real window.
- `qt_timing` for Quick measures `update()` to the next `frameSwapped`.
- Items QML destroys while a tree is walked appear as `[N destroyed item(s) skipped]` in
  `qt_snapshot` and `qt_object_tree`. A `TapHandler`/`PointerHandler` counts as covering what is
  below it in the actionability check.
- `qt_stub` only stubs `QFileDialog` and the network. A QML `FileDialog`/`Dialog` is a Quick
  popup: drive it with `qt_dialog`.
- `qt_environment` is app-wide. A palette change (and `reset=True`) reaches live Quick controls on Qt 6 (Qt 5 controls ignore it); a font or scale
  change only reaches Quick items created afterwards (Quick copies the app font at creation).

## Known limits

- Synchronous property writes and slot calls require the target QObject to belong to the
  calling Qt thread. Worker-thread objects return an error directing the caller to the
  object's owning thread. QML item and context-object calls share this check.
- Embedded Quick views use a content-item grab. A grab that cannot render the content may fall
  back to the native child window's screen capture. That fallback depends on what the host and
  window system expose.
- `qt_drag` with `input_mode="os"` does not work on QML items (pointer events do).
- `qt_qml_property(call)` needs `Q_ARG`, which PySide2 lacks.
- Opt-in `tests/test_attach_late_qml.py` covers Frida attachment before engine creation in
  QGuiApplication and QApplication hosts. Both passed on Windows/offscreen with PySide6 6.5.3,
  including late discovery, input, capture and normal exit. Other host builds remain unverified.
- `qt_item_view` on a `TableView` needs Qt 6 (`itemAtCell`).
- `qt_environment` font and scale changes do not reach Quick items that already exist.

## Bindings

| Binding | Result (Windows, offscreen) |
|---|---|
| PySide6 6.12 | All QML suites pass. |
| PySide6 6.5.3 | Popup-owner and control-indicator lifetime regressions pass, alongside selected capture, lifetime and signal checks. Broader runtime and host combinations remain partly verified. |
| PyQt6 6.12 | All QML suites pass, including `qt_widget_details`. The crash seen earlier on a Quick item (heap corruption on Windows, abort on Linux CI) did not reproduce with 6.12.1. |
| PyQt5 5.15 | All QML suites pass except two skips: `TableView.itemAtCell` and live palette changes are Qt 6 only. |
| PySide2 5.15 | Only `tests/test_qml_tool_gaps.py` runs and passes. The other QML suites are skipped on purpose (`tests/conftest.py`): offscreen Quick grabs abort the process there. |

## Resolving a ref

`_quick.resolve_quick` turns a ref into a Quick object. `resolve_item` and `resolve_window`
build on `_quick.root_item` / `_quick.owning_window`, and `QuickInput.resolve` calls
`resolve_quick`. The capture module (`_capture.py`) does not resolve refs itself; the
screenshotter resolves and then asks `_capture.supported_target`.

## History

Before #33 most rows were gaps. `tests/test_qml_current_behaviour.py` keeps the original probes
of the first tools, now as passing tests.
