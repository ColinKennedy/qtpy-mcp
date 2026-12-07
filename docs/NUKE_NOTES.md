# Nuke notes

What running qtpy-mcp against Nuke 17.1v3 (non-commercial) taught us. The opt-in suite is
`tests/nuke` (`QTPY_MCP_NUKE=<install dir>`, `-m nuke`). Nuke 15 and PySide2 have **not** been run.

## Nothing goes into Nuke

Nuke is started with `--nukex --nc` and an environment with no qtpy-mcp in it. `qt_attach`
injects the probe from outside; Python is run in Nuke only through the tools (Tcl `python -exec`
via `qt_host`). No start-up script, no `NUKE_PATH` entry, no file in the install.

## What Nuke's Python lacks, and what attach does about it

- **No Qt.py**: `qt_attach` copies the server's `Qt.py` to a temp folder and adds it to the END of
  `sys.path` in memory.
- **No Pillow**: the probe starts without it. Visual diff and highlight use Qt's `QImage`.
- **No QML modules**: even `import QtQuick` fails. The tests download the matching PySide wheel
  and give the engine its `qml` folder with `addImportPath`. A real user installs or points to one.

## Start-up

- Licensing screen: skip it with `--nc`. A modal "non-commercial" box follows; it blocks
  `qt_attach`, so the fixtures answer it from outside (a key message), then accept any left over.
- Kill all helper processes between runs: each Nuke launch starts several.

## Nuke's own UI is Qt

The Properties panel knobs are real widgets (`QLineEdit` named `KnobDoubleSpinBox`,
`QCheckBox` named after the knob, `QComboBox`, `QTabBar`), the menu bar is a `QMenuBar`, and
`nuke.message/ask` are message boxes. `nuke.getInput` is a plain `QDialog`, not `QInputDialog`:
drive it with widget tools. The node graph and viewer are OpenGL: use `qt_host` and the `nuke`
API for those.

## Gotchas

- In Qt callbacks `nuke.toNode()` can find nothing: hold the node object, or use
  `nuke.allNodes(group=nuke.root())`. That call also answers an empty list now and then while
  Nuke is busy: ignore an empty answer if you rebuild a QML model from it.
- `nuke.nodes.NoOp(name=...)` does not set the name: call `.setName()`.
- A `ListView` destroys delegates dragged out of view: set `cacheBuffer` large in drag demos.
- Do not declare `property bool enabled` on a QML item: it hides `Item.enabled`.
- Both QQuickWidget (top-level window) and QQuickView paint on screen in Nuke 17.1.
- Tab clicks by index: `qt_mouse` (`tab=`); `qt_click` has no `tab`.
- Known flake: `test_recorded_script_replays_against_the_live_app[controls-view]` can see the
  replayed text a few seconds late in a long run (it passes alone). The test waits up to 20 s.
  Cause not found; nothing suggests a tool bug.
