# Running headless

qtpy-mcp drives Qt the way Playwright drives a browser: with synthetic events, without a
desktop, and without taking the foreground from whatever you are doing.

- **Synthetic input is the default** (`input_mode="qt"`). Clicks, keys, scrolls, drags and drops
  are delivered to the widget or QML item as Qt events. No cursor moves, no OS key is sent, and
  the OS is never asked to bring a window to the front (no `activateWindow()`,
  `requestActivate()` or `raise_()`). A shortcut still fires, because the target window is made
  active *inside Qt* for the duration of the call and the previous active window is put back.
- **`input_mode="os"` is the one exception.** It moves the real cursor and sends real keys, so it
  needs a real, non-offscreen desktop session and refuses to run anywhere else.
- **The `offscreen` Qt platform shows no windows at all.** Windows still exist, lay out, paint
  and can be screenshotted; they are just never put on a screen.

## Starting an app headless

| How | Headless by default? | Turn it on or off |
| --- | --- | --- |
| `qtpy_mcp_launch` pytest fixture | Yes | `launch(..., headless=False)` or `QTPY_MCP_HEADLESS=0` |
| `qt_launch` MCP tool | No (a person may be watching) | `offscreen=True` or `QTPY_MCP_HEADLESS=1` |
| An app you start yourself | n/a | `QT_QPA_PLATFORM=offscreen` |

An explicit `QT_QPA_PLATFORM` (in the environment or in `env=`) always wins.

## No subprocess at all: widgets built in the test

Most unit tests build their widgets in the test process. `InProcessQtClient` drives them
directly: same calls and replies as the remote client, no socket, no second process.

```python
def test_counter(qtpy_mcp_inprocess):  # fixture from the qtpy-mcp pytest plugin
    window = make_window()
    window.show()  # offscreen: nothing appears on screen
    qt = qtpy_mcp_inprocess
    button = qt.find_widget(object_name="IncrementButton")["widgets"][0]["ref"]
    qt.click(button)
    qt.call("keys", ref=qt.find_widget(object_name="Field")["widgets"][0]["ref"], text="hi")
```

Without pytest, `InProcessQtClient.create()` does the same and creates a `QApplication` on the
offscreen platform when there is none. Call it from the thread that owns the `QApplication`.

## What needs what

Every tool is one of two kinds; a tool that needs a shown window says so in its description:

| Kind | Meaning |
| --- | --- |
| works on any object | Reads and writes widgets, QML items, properties, signals and slots whether or not their window was ever shown. |
| **needs a shown window** | Renders or hit-tests, or waits for its target to be visible, enabled and stable first. `show()` the window (offscreen counts). |

Tools that **need a shown window**: `qt_screenshot`, `qt_record`,
`qt_visual_diff`, `qt_highlight`, `qt_timing`, `qt_vtk_screenshot`, `qt_resize_sweep`,
`qt_find_min_size`, and the input and widget-action tools `qt_click`, `qt_type`,
`qt_keys`, `qt_focus`, `qt_mouse`, `qt_scroll`, `qt_drag`, `qt_drop`, `qt_trigger_action`,
`qt_set_value`, `qt_item_view`, `qt_menu`, `qt_container`, `qt_dialog`, `qt_graphics`.

Tools whose **`input_mode="os"`** needs a real desktop: `qt_mouse`, `qt_scroll`, `qt_drag`,
`qt_keys`. Their default `input_mode="qt"` is fully headless.

Everything else (find, snapshot, widget details, get text, set property, invoke slot, signals,
messages, expectations and waits, layout checks, accessibility audit, settings, clipboard,
stubs, eval, ...) works on any object, shown or not.

## What is verified, and how

`tests/test_background_matrix.py` (widgets), `test_background_matrix_qml.py` (Qt Quick) and
`test_background_vtk.py` (VTK) call every tool that needs a window while that window is **in the
background**: another window holds Qt's active state and records any request for OS activation.
Each call must succeed, must not call `activateWindow()` / `raise_()` / `requestActivate()`, and
must leave the other window active. `test_every_window_tool_is_in_the_matrix` fails if a window
tool is added without a case. The same cases pass on the `offscreen` platform and on a real
Windows desktop platform; on unfixed code they catch the tools that used to steal focus (key
chords, `qt_focus`, and the QML click, mouse, type and drag paths).

Not covered: macOS and Linux/X11 desktop platforms (CI runs the matrices on offscreen only), and
VTK in CI (`pyvista` is not installed there, so that test skips; it was run locally).

## Telling an AI agent

The `input_mode="os"` warning is not repeated on every tool. It is in the MCP server's
`instructions`, which an agent receives when it connects: default to `qt`, and use `os` only when
the user asked for it or `qt` demonstrably cannot do the job, because `os` drives the user's real
cursor and keyboard, can bring the window to the front and steals focus.

## Known limits

- **Qt Quick `focus`:** in a window the OS has not activated, Qt Quick will not report *active*
  focus. Keys still reach the item and the item gets its logical `focus`; `qt_focus` says
  `focus_confirmed: false` and names the requested item.
- **Native drags** cannot run from synthetic events on the offscreen platform; drops are
  delivered as real `QDragEnter/Move/Drop` events with the source's MIME data instead.
- **PySide2:** offscreen Qt Quick is unstable (see [QML_STATUS.md](QML_STATUS.md)).
- **VTK widgets** take Qt's active window when first shown (VTK's own interactor does it); show
  any other window afterwards if you need it to hold the foreground.
- **Native OS dialogs and the system tray** live outside Qt's widgets. Use `qt_stub` to stub
  file dialogs.
