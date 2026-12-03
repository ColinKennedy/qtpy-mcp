# qtpy-mcp

An MCP server that lets an AI agent **see, find, drive and test Qt applications**: any app that
uses PySide6, PyQt6, PySide2 or PyQt5 (through [Qt.py](https://github.com/mottosso/Qt.py)),
including ones embedded in Houdini, Blender, Maya or Nuke.

Think "Playwright, but for Qt widgets". It is a fork of
[0xCarbon/qt-mcp](https://github.com/0xCarbon/qt-mcp) (MIT OR Apache-2.0).

> **Status:** see [What works today and what does not](#what-works-today-and-what-does-not).
> The full wish list for end-to-end testing is in [docs/ROADMAP.md](docs/ROADMAP.md).

## What an agent can do

| Goal | Tools |
|---|---|
| **Find a widget by meaning**: text, title, class, `objectName`, placeholder, tooltip, whatsThis, statusTip, accessible name, tab text, dynamic properties, style sheet. Fuzzy-ranked; each hit says which field matched. | `qt_find_widget`, `qt_find_anywhere` |
| **Read the UI**: widget tree, one widget's properties, geometry and parent chain, text, menus, open popups. | `qt_snapshot`, `qt_object_tree`, `qt_widget_details`, `qt_get_text`, `qt_menu_items`, `qt_active_popup`, `qt_list_windows` |
| **Take pictures**: a window, a dialog or any sub-widget. A match on a label like `Name goes here:` can capture the form around it. | `qt_screenshot`, `qt_vtk_screenshot` |
| **Record a GIF** of a window or widget, using `QWidget.grab()` and Pillow (no ffmpeg). | `qt_record_gif`, `qt_record_start`, `qt_record_stop` |
| **Act**: click, type, press keys, trigger menu actions, set properties, call slots, wait for a condition, run several steps at once. | `qt_click`, `qt_type`, `qt_key_press`, `qt_trigger_action`, `qt_set_property`, `qt_invoke_slot`, `qt_wait_for`, `qt_batch` |
| **Debug**: signals, layout problems (overlaps, zero-size, clipped), thread misuse, Qt log messages, `QGraphicsScene` and VTK contents. | `qt_signals`, `qt_layout_check`, `qt_thread_check`, `qt_messages`, `qt_scene_snapshot`, `qt_vtk_scene_info` |
| **Work with many apps at once** by process id, window title or app name. | `qt_list_instances`, `qt_select_instance` |

## What works today and what does not

Being straight about the limits:

- **"The widget above X" / "left of Y":** *not supported yet as a query.* `qt_snapshot` returns
  the widget **tree** (who contains whom), and each widget's size and position **relative to its
  parent**. There are no window or screen coordinates and no above / below / left-of /
  inside / overlapping queries. An agent can only answer these by taking a screenshot and
  looking at it. Closing this gap is the first item in the roadmap.
- **Connecting to a running process:** *requires the probe.* A small piece of code
  (`install()` or `QTPY_MCP_PROBE=1`) must run inside the target app. You cannot yet point
  the server at an arbitrary pid and drive it. The roadmap describes how to remove this
  requirement.
- **Input is simulated inside Qt**, not sent through the operating system. Clicks and keys
  reach widgets as Qt events. Real drag and drop, window resizing and mouse hover/cursor
  effects are not covered yet.

## Install

Two pieces: the **probe** lives inside the Qt application; the **server** runs next to your
MCP client.

```bash
# MCP client side (any Python 3.10+):
uvx qtpy-mcp                      # or: pip install qtpy-mcp

# Inside a DCC, whose Python already has a Qt binding: install without dependencies
hython -m pip install --no-deps qtpy-mcp Qt.py          # Houdini
<blender-python> -m pip install --no-deps qtpy-mcp Qt.py PySide6-Essentials   # Blender
```

Standalone apps can use an extra: `pip install "qtpy-mcp[pyside6]"` (or `pyqt6`, `pyqt5`, `pyside2`).
Choose a binding with `QT_PREFERRED_BINDING=PyQt6` (Qt.py's own variable).

MCP client config:

```json
{ "mcpServers": { "qtpy": { "command": "uvx", "args": ["qtpy-mcp"] } } }
```

## Put the probe in your app

```python
from qtpy_mcp.probe import install

install(name="myapp")  # after the QApplication exists
```

or set `QTPY_MCP_PROBE=1` in the environment before launching (no code change).
Working examples: [`examples/houdini`](examples/houdini/qt_in_houdini.py),
[`examples/blender`](examples/blender/qt_in_blender.py).

## Talking to several apps

Every tool takes an optional `instance`. The server finds running apps through a per-user
registry, so apps may start and stop at any time. A reference can be any of:

| You say | `instance` |
|---|---|
| a window title or part of one | `"PIPE-1234"`, `"DEV-1515"` |
| a process id | `1252151`, `"1252151"`, `"pid:1252151"`, `"houdini-1252151"` |
| an app name (if unique) | `"blender"` |

If a reference matches more than one app, the tool errors with the candidates (pid, name,
window titles) rather than guessing. With one app running, `instance` can be omitted.
`qt_find_anywhere` searches every app and names the owner of each hit.

## Configuration

| Variable | Meaning |
|---|---|
| `QTPY_MCP_PROBE=1` | auto-install the probe when a `QApplication` is created |
| `QTPY_MCP_NAME` | label for this instance (default: application name) |
| `QTPY_MCP_PORT` | fixed probe port (default: ephemeral); on the server side, connect to this one port and skip the registry |
| `QTPY_MCP_HOST` | host the server connects to in fixed-port mode |
| `QTPY_MCP_TOKEN` | shared secret instead of a random one |
| `QTPY_MCP_REGISTRY_DIR` | where instances register (default: per-user runtime dir) |
| `QTPY_MCP_SCREENSHOT_MAX_WIDTH` / `_HEIGHT` | cap screenshot size |
| `QT_PREFERRED_BINDING` | Qt.py: `PySide6`, `PyQt6`, `PySide2`, `PyQt5` |

## Security

The probe can click, type and call slots in the host application. It listens on `127.0.0.1`
only, on an ephemeral port, and every request needs a per-process token kept in a registry
file readable only by your user. See [SECURITY.md](SECURITY.md).

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md). Quality gates in CI: `ruff`, `mypy --strict`, tests on
PySide6 / PyQt6 / PyQt5 (Linux, Windows, macOS), a Blender smoke test, build checks and
`pip-audit`. Pushing a `vX.Y.Z` tag publishes to PyPI.

## License

MIT OR Apache-2.0, at your option ([LICENSE-MIT](LICENSE-MIT), [LICENSE-APACHE](LICENSE-APACHE)).
Portions derive from `qt-mcp`; see [NOTICE](NOTICE).
