# Notes: QML (and Qt) inside Houdini

Things learned while proving qtpy-mcp on Houdini Apprentice 20.5.654 (Python 3.11, PySide2 / Qt 5.15).
Read this before debugging a Houdini-hosted or PySide-hosted failure.

## A QQuickWidget panel is blank on screen; use QQuickView in a container

Found when a person opened the demo panel in a live Houdini and saw an empty grey area, while
every test passed. A `QQuickWidget` in a Python Panel loads without errors (`status()` is Ready,
`errors()` empty), has the right size, and has all its items: every qtpy-mcp tool reads and
drives it, and `qt_screenshot` (a widget grab) even shows the controls. But nothing reaches the
screen. `QT_QUICK_BACKEND=software` did not help.

What paints: a `QQuickView` wrapped with `QWidget.createWindowContainer(view)` and returned from
`onCreateInterface`. Same QML, same tools. Use that for any QML panel a person must see:
`tests/fixtures/houdini/python_panels/qml_demo_view.pypanel` (label "QML Demo"). The older
`qml_demo.pypanel` (QQuickWidget) is kept because the tests cover QQuickWidget hosts; its label
says it is blank on screen.

Lesson: item-tree tests and widget grabs cannot see a panel that never paints. The only check is
the window's real pixels: `tests/houdini/winshot.py` captures one window of the Houdini process
with `PrintWindow` (never the screen) and `test_zz_visible_panel.py` asserts the controls paint.
Do not call `QQuickWidget.grabFramebuffer()` in a live Houdini: it crashed one.

## Driving Houdini: use `qt_attach`, never a start-up script

Start Houdini normally and call `qt_attach` with its process id. The probe is injected in
memory (the snippet puts the qtpy-mcp checkout on `sys.path` for that process only) and nothing
is written to Houdini's folders, preferences or your project; it is gone when Houdini exits.
The `456.py` under `tests/fixtures/houdini/startup/` is a test fixture for the start-up-script
route only: do not copy it into a real Houdini setup or commit it anywhere.

## How Houdini's UI is built

- Houdini's own UI (viewport, network editor, menus) is OpenGL (`RE_Window`), **not** Qt widgets.
  Only Python Panels, floating panels and dialogs made from Python are real Qt.
- A Python Panel that shows QML is a `QQuickWidget` (class name appears as `QT_Feel`-style
  renamed widgets). Reach its items through the widget; the Quick roots list them too, so the
  finder must visit each object once.
- `hou.ui.displayMessage` is an `RE_Window` (about 208x121), not a Qt dialog. Buttons are not
  clickable Qt widgets. It takes key events: **Return** = default choice, **Escape** = close
  choice. Tab does not move focus. A modal Qt `QMessageBox` made from Python works with
  `qt_click` as usual.
- Production Houdini has no `qtpy_mcp` and no top-level `Qt.py`. `import Qt` finds Houdini's
  `qt` folder as an empty namespace package; the real Qt.py is `hutil.Qt` (v1.2.3, old: no
  `QtGui.QWindow`). We resolve it with `resolve_qt_py()` and fall back to the binding's own
  module for missing names (`_WithNativeFallback`).

## The big one: popups looked empty (finder reference cycle)

Symptom: in Houdini a QML `Popup`'s content (a `CheckBox`) was missing from `qt_find`.

Cause: `find_widget` used a recursive nested `_walk` closure. A closure that calls itself
references itself through its cell, so it is a reference cycle holding `visited` (every wrapper
walked). Only the cyclic garbage collector could free it, in arbitrary order. When a parent
wrapper went before its children's, PySide **deleted the real C++ child items**: popup content
vanished from the scene.

Proof: `gc.disable()` inside Houdini made all 38 tests pass; `gc.DEBUG_SAVEALL` showed the popup
items in the garbage list.

Fix: `visited.clear()` at the end of the find, so wrappers are freed in visit order (parents
first). Releasing in reverse order (children first) looked right in theory but broke PySide2 in
Houdini ("already deleted" on later calls). Do not retain the wrappers in a long-lived container: see the next
section.

Lessons: never keep self-referencing closures that hold PySide wrappers; free them promptly with
`visited.clear()`, and verify any change to the order in Houdini.

## PySide wrapper hazards (PySide2 and PySide6)

- PySide keeps one Python wrapper per C++ address. When a C++ object dies and another is
  allocated at the same address, the old wrapper can be handed back for the new object, with the
  wrong type. PySide6 shows it as `'QMetaObject' object has no attribute 'opacity'` /
  `'metaObject'` / `.property` called with wrong argument types.
- PySide6 and PySide2 want opposite things. On PySide6, holding old wrappers makes the stale
  type confusion **worse** (stale wrappers stay in the address map): free them promptly. On
  PySide2 (Houdini), freeing the walked wrappers right away deletes the C++ items of the QML
  scene ("already deleted" on later calls): the finder keeps the wrappers of its last 64 walks,
  for PySide2 only (`_KEEP_FIND_WALKS` in `introspector.py`).
- Guard walks that touch `children()` and `parentItem()`: skip a result that
  `_quick.is_alive()` rejects (`_quick.parent_item()` does this).
- "C++ object already deleted" means the QML item was destroyed since it was listed (a closed
  popup's content). Treat as gone, do not crash.
- `registry.hold(*touched)` after actionability checks keeps PySide2 wrappers alive while a
  click is in flight (needed in Houdini).

## Input into QML

- Qt Quick starts a drag on the first move beyond the drag distance and follows on the next.
  `qt_drag` therefore nudges first and pumps events between moves; one big jump does nothing.
- A `Flickable` or `ListView` that is `interactive` steals the press from a row drag; the demo
  panel sets `interactive: false` on its list.
- Popups: `anchors.centerIn: Overlay.overlay`. Popup items are found through the content root,
  the overlay's children, and `QQuickPopupItem`.

## Testing without pictures

- Expose state through properties and `objectName`s; read them with `qt_get_property` instead
  of screenshots (screenshots are capped at 4 per run).
- `popupState()` in `tests/fixtures/houdini/qml/demo_panel.qml` reports what QML itself says
  about the popup, used in failure messages.

## Running things

- Opt-in suite: set `QTPY_MCP_HOUDINI=<install dir>` and run `pytest tests/houdini -m houdini`.
  It takes several minutes; run it in the background. A leftover Houdini process makes the next
  run exit at start-up: kill it first.
- Locally run only that suite, ruff and mypy. Everything else runs in CI.
- Windows: `PYTHONPATH="src;."`, `MYPYPATH=src`. No `pkill`: use `Stop-Process`.
