# Maya notes

What running qtpy-mcp against Maya 2027.3 (trial, non-commercial; PySide6 6.8.3) taught us. The
opt-in suite is `tests/maya` (`QTPY_MCP_MAYA=<install dir>`, `-m maya`); the plan it follows is
`docs/MAYA_PLAN.md`. Maya 2024 and earlier (PySide2) have **not** been run.

## Nothing goes into Maya

Maya is started with a scrubbed environment (no `PYTHON*`, `QT_*`, `QML*`, `MAYA_*`, no
qtpy-mcp, no `userSetup`) and a throw-away `MAYA_APP_DIR`. `qt_attach` injects the probe from
outside; Python is run in Maya only through the tools (`qt_host` runs MEL, and MEL's `python()`
runs Python).

## Start-up

- A fresh profile shows only Maya's **Home screen**, a `QWebEngineView` named
  `MayaAppHomeWindow`, and keeps the main window hidden behind it. `appHome -e -v off` (MEL)
  hides it. The `showHomeScreenOnStartup` option in `userPrefs.mel` is not honoured.
- The splash screen is also titled `Maya-2027`, so window titles cannot tell it from the Home
  window. The suite asks the probe for `qt_list_windows` instead (`MayaAppHomeWindow` or
  `MayaWindow`).
- A first launch can open an Autodesk "Welcome to your trial" window from a separate process
  (`AdskLicensingAgent`). While it is open, real OS clicks never reach Maya.
- Attach takes about 18 s from the call to a registered probe (no Houdini-style stall).
- Maya's `sys.stdout` has no file descriptor: `faulthandler.enable()` needs a file of its own.

## What Maya's Qt looks like

- Maya ships PySide6 6.8.3 and its QML modules (`<install>/qml`: QtQuick, Controls, Layouts, ...).
  Pillow is present; the QImage fallback is exercised by hiding it.
- The main window is a plain `QWidget` wrapper (`MayaWindow`), not a `QMainWindow` as far as
  `isinstance` is concerned. Maya has no `QDockWidget`: `workspaceControl` is its own thing.
- Most main-menu menus are empty until they open (filled from `aboutToShow`).
- The Outliner and the Channel Box are custom-painted widgets, not item views: `qt_item_view`
  refuses them with a clear error. The Node Editor is a `QGraphicsView` with
  `QGraphicsSimpleTextItem` labels.
- The 3D viewport is an OpenGL child widget (`QmayaGLWidget`): `QWidget.grab()` returns black.
- `cmds.fileDialog2` is C++: `qt_stub file_dialogs` cannot intercept it (answer it with
  `qt_dialog`).
- `maya.cmds` controls are real widgets whose `objectName` is the control's name.
- Maya's PySide6 has no `QtTest` module.

## Bugs found here (each has a PR and a test)

See the pull requests titled in the Maya verification work: C++-created top-level wrappers
(`qt_find_widget` visible-only failing), black GL child capture, combo `qt_set_value` signal,
unknown `qt_set_property` names, closed `QMenu` trigger, `window_count_changed`, main-window
wrapper, lazily-filled menus, windows that delete themselves on close, `QGraphicsSimpleTextItem`
text.

## Known limits (not bugs)

- `qt_set_value` on a `cmds.floatSliderGrp` slider moves only the Qt slider: Maya's own command
  runs on release. Type into the field and press Return to drive the attribute.
- `qt_type` ignores `\n`; use `qt_keys Return`.
- `qt_drag` in `mode="auto"` with `input_mode="qt"` does not press the slider: use `mode="mouse"`.
- The Outliner reparents only on a middle-button drag.
- Maya's shelf `annotation` is not a Qt tooltip.
- A 2000-node scene keeps Maya busy for about 30 s afterwards; calls made then hit the 30 s
  "did not answer" error.
