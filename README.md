# qtpy-mcp

An MCP server that lets an AI agent **see, find, drive and test Qt applications**: any app that
uses PySide6, PyQt6, PySide2 or PyQt5 (through [Qt.py](https://github.com/mottosso/Qt.py)),
including ones embedded in Houdini, Blender, Maya or Nuke.

Think "Playwright, but for Qt widgets". It is a fork of
[0xCarbon/qt-mcp](https://github.com/0xCarbon/qt-mcp) (MIT OR Apache-2.0).

> **Status:** 0.x, pre-1.0. See [Stability](#stability) and [What works today and what does not](#what-works-today-and-what-does-not).

## What an agent can do

| Goal | Tools |
|---|---|
| **Find a widget by meaning**: text, title, class, `objectName`, placeholder, tooltip, whatsThis, statusTip, accessible name, tab text, dynamic properties, style sheet. Fuzzy-ranked; each hit says which field matched. | `qt_find_widget`, `qt_find_anywhere` |
| **Find by position**: above, below, left of, right of, inside, contains, overlaps, nearest. | `qt_find_widget(relation=..., to=...)`, `qt_neighbors`, `qt_describe_layout`, `qt_check_visible` |
| **Read the UI**: widget tree, one widget's properties, geometry and parent chain, text, menus, open popups. | `qt_snapshot`, `qt_object_tree`, `qt_widget_details`, `qt_get_text`, `qt_menu_items`, `qt_active_popup`, `qt_list_windows` |
| **Take pictures**: a window, a dialog or any sub-widget. A match on a label like `Name goes here:` can capture the form around it. | `qt_screenshot`, `qt_vtk_screenshot` |
| **Record a GIF** of a window or widget, using `QWidget.grab()` and Pillow (no ffmpeg). | `qt_record` |
| **Act**: click, type, press keys, trigger menu actions, set properties, call slots, wait for a condition, run several steps at once. | `qt_click`, `qt_type`, `qt_trigger_action`, `qt_set_property`, `qt_invoke_slot`, `qt_wait_for`, `qt_batch` |
| **Drive input like a user**: mouse, scroll, drag and drop, keyboard chords, focus; optionally real OS-level input. | `qt_mouse`, `qt_scroll`, `qt_drag`, `qt_drop`, `qt_keys`, `qt_focus` |
| **Control windows and widgets**: resize, dock, DPI; values, item views, menus, tabs, dialogs, graphics scenes, QML. | `qt_window`, `qt_resize_sweep`, `qt_find_min_size`, `qt_dock`, `qt_environment`, `qt_set_value`, `qt_item_view`, `qt_menu`, `qt_container`, `qt_dialog`, `qt_graphics`, `qt_qml` |
| **Assert and wait**: auto-waiting actions, expectations with readable diffs, wait for dialogs, animations or signals. | `qt_expect`, `qt_wait_until` |
| **Debug**: signals, layout problems (overlaps, zero-size, clipped), thread misuse, Qt log messages, `QGraphicsScene` and VTK contents. | `qt_signals`, `qt_layout_check`, `qt_thread_check`, `qt_messages`, `qt_scene_snapshot`, `qt_vtk_scene_info` |
| **Control the app**: emit signals, spy on them, settings, clipboard, animations, stub dialogs and network, host-specific helpers. | `qt_emit_signal`, `qt_signal_spy`, `qt_settings`, `qt_clipboard`, `qt_animations`, `qt_stub`, `qt_host` |
| **Work with many apps at once** by process id, window title or app name. | `qt_list_instances`, `qt_select_instance` |
| **Attach to an already-running app** without restarting it (needs the `frida` extra). | `qt_attach` |

## What works today and what does not

Being straight about the limits:

- **Attaching to a running process** is supported for local CPython apps through Frida
  (`qt_attach`, see [Attach after launch](#attach-after-launch)). It can still fail where the
  OS blocks injection, the process is protected, or Python is built without exported symbols.
  Apps that are not CPython are not supported.
- **Input is simulated inside Qt by default.** Clicks and keys reach widgets as Qt events.
  Pass `input_mode="os"` for real cursor and key events; this is best effort and needs a real
  desktop session.
- **DPI changes are best effort**: they scale the application font, because Qt reads
  `QT_SCALE_FACTOR` only at startup. `qt_animations` is not a global clock. `qt_host` has been run
  against Houdini Apprentice 20.5 and Nuke 17.1 non-commercial (see docs/VERIFIED.md), not
  against Maya (it needs a licence); Nuke 15 is unverified.
- **What has really been run** is listed in [docs/VERIFIED.md](docs/VERIFIED.md), tool by tool
  and environment by environment. Anything not listed there as PASS is unverified.

## Stability

qtpy-mcp is 0.x: tool names, arguments and results can still change between minor versions
(see the [deprecation policy](https://github.com/ColinKennedy/qtpy-mcp/blob/main/CONTRIBUTING.md#deprecation-policy)). Levels are based only on what
the automated tests cover today. All tests drive small sample apps on an offscreen or virtual
display; **no group has yet been verified against a real third-party application.**

- **Stable**: exercised by automated tests on real Qt widgets in CI (PySide6/PyQt6/PyQt5 on
  Linux, Windows, macOS). Changes follow the deprecation policy.
- **Beta**: tested, but narrower or newer. Expect small breaking changes in a minor release.
- **Experimental**: little or no automated coverage, needs a special setup, or never run
  against the real thing. May change or be removed at any time.

<!-- TODO(workstream 4): sync this table with docs/VERIFIED.md once it lands. Until then
     anything not clearly covered by tests is marked experimental/unverified. -->

| Tool group | Level | Basis |
|---|---|---|
| Instances and routing (`qt_list_instances`, `qt_select_instance`, `qt_find_anywhere`) | Stable | Fake probes and real multi-process tests |
| Finding and spatial (`qt_find_widget`, `qt_snapshot`, `qt_object_tree`, `qt_neighbors`, ...) | Stable | Finder, spatial and introspection tests |
| Inspecting (`qt_widget_details`, `qt_get_text`, `qt_signals`, `qt_layout_check`, ...) | Stable | Unit tests on real widgets |
| Screenshots (`qt_screenshot`) | Stable | Screenshot tests |
| Driving, simulated input (`qt_click`, `qt_type`, `qt_mouse`, `qt_keys`, `qt_drag`, ...) | Beta | Tested in-process; large surface, edge cases open |
| Windows (`qt_window`, `qt_resize_sweep`, `qt_dock`) | Beta | Tested; DPI changes are best effort |
| Widgets and reliability (`qt_set_value`, `qt_item_view`, `qt_menu`, `qt_container`, `qt_dialog`, `qt_expect`, `qt_wait_until`) | Beta | Tested in-process |
| Evidence (`qt_visual_diff`, `qt_trace`, `qt_highlight`, `qt_accessibility_audit`, `qt_timing`) | Beta | New in 0.9.0; unit tests only |
| GIF recording (`qt_record`) | Beta | Encoding and recording tests |
| App control (`qt_emit_signal`, `qt_signal_spy`, `qt_settings`, `qt_clipboard`, `qt_animations`, `qt_stub`) | Beta | Tested; `qt_animations` is not a global clock |
| Launch and close (`qt_launch`, `qt_close`) | Beta | New in 0.10.x; tested with sample apps |
| Locators and codegen (`qt_generate_locator`, `qt_codegen`) | Beta | New in 0.13.0; unit and end-to-end tests |
| Test client and pytest plugin (`qtpy_mcp.client`) | Beta | Tested end to end against a sample app |
| `qt_graphics` | Beta | Scene tests only |
| QML / Qt Quick (Quick refs in most tools, `qt_qml`) | Beta | Every tool works on Quick refs or rejects them with a pointer; suites pass on PySide6, PyQt6 and PyQt5 (PySide2: offscreen Quick unstable); limits in [docs/QML_STATUS.md](https://github.com/ColinKennedy/qtpy-mcp/blob/main/docs/QML_STATUS.md) |
| Real OS-level input (`input_mode="os"`) | Experimental | Needs a real desktop; not run in CI |
| `qt_eval` (off by default) | Experimental | Equivalent to code execution; gated by capability and environment variable |
| `qt_attach` (Frida injection) | Experimental | Real-process tests are opt-in and skipped in CI |
| `qt_host` (Houdini, Blender, Maya, Nuke) | Experimental | Real-Houdini and real-Nuke opt-in suites (`tests/houdini`, `tests/nuke`, not run in CI) and a Blender smoke test; none for Maya |
| VTK tools (`qt_vtk_screenshot`, `qt_vtk_scene_info`) | Experimental | Optional dependency; barely covered |

What 1.0 requires is written in [CONTRIBUTING.md](https://github.com/ColinKennedy/qtpy-mcp/blob/main/CONTRIBUTING.md#10-criteria).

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

Qt.py is not a base dependency, because hosts such as Houdini bring their own. Install
`qtpy-mcp[qt]` for a known-good Qt.py (it combines with other extras, for example
`qtpy-mcp[qt,frida]`).

Standalone apps can use an extra: `pip install "qtpy-mcp[pyside6]"` (or `pyqt6`, `pyqt5`, `pyside2`).
To attach to apps that are already running, add the `frida` extra: `pip install "qtpy-mcp[frida]"`.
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
Working examples: [`examples/houdini`](https://github.com/ColinKennedy/qtpy-mcp/blob/main/examples/houdini/qt_in_houdini.py),
[`examples/blender`](https://github.com/ColinKennedy/qtpy-mcp/blob/main/examples/blender/qt_in_blender.py).

### Attach after launch

Install `qtpy-mcp[frida]`, then call `qt_attach(pid=<application pid>, name="",
timeout=10)`. It injects a small bootstrap into an existing local CPython process and
queues the normal authenticated probe on the application thread. Use `qt_list_instances`
afterwards. Blender is supported through its main-thread timer (Blender itself does not use
Qt for its own UI).

This works on Windows, macOS, and Linux when Frida is allowed to attach to the local target,
the target exposes CPython's C API, and its application event loop is running. Platform
security controls, attach permissions, protected processes, or statically/hidden-symbol
Python builds can prevent injection.

## Talking to several apps

Every tool takes an optional `instance`. The server finds running apps through a per-user
registry, so apps may start and stop at any time. A reference can be any of:

| You say | `instance` |
|---|---|
| a window title or part of one | `"PIPE-1234"`, `"DEV-1515"` |
| a process id | `1252151`, `"1252151"`, `"pid:1252151"`, or the instance id `"houdini-1252151"` |
| an app name (if unique) | `"blender"` |

If a reference matches more than one app, the tool errors with the candidates (pid, name,
window titles) rather than guessing. With one app running, `instance` can be omitted.
`qt_list_instances` shows what is running; `qt_find_anywhere` searches every app for a
description and names the owner of each hit; `qt_select_instance` sets a default.

Routing is covered by tests against fake probes, and against real separate Qt processes
(`tests/test_multiprocess.py`).

## Tools

| | |
|---|---|
| Instances | `qt_attach` (inject the probe into a running CPython app; needs `qtpy-mcp[frida]`), `qt_launch` (start an app with the probe and wait for it; `qml="app.qml"` runs a bare QML file), `qt_close` (quit it; `force=True` terminates), `qt_list_instances`, `qt_select_instance`, `qt_find_anywhere` |
| Finding | `qt_find_widget` (semantic: `describe`, `window_title`, `class_name`, `object_name`, `search_fields`, `min_score`), `qt_snapshot`, `qt_object_tree`, `qt_list_windows` |
| Spatial | `qt_find_widget(relation=above\|below\|left_of\|right_of\|inside\|contains\|overlaps\|nearest, to=...)`, `qt_neighbors`, `qt_describe_layout`, `qt_check_visible`, `qt_screenshot(annotate=true)` |
| Pictures | `qt_screenshot` (by ref or by description), `qt_record` (`gif`, or `start` then `stop`), `qt_vtk_screenshot` |
| Driving | `qt_click`, `qt_type`, `qt_trigger_action`, `qt_set_property`, `qt_invoke_slot`, `qt_wait_for`, `qt_batch` |
| Windows | `qt_window`, `qt_resize_sweep`, `qt_find_min_size`, `qt_dock`, `qt_environment` (DPI is best-effort: scales the application font, because Qt reads `QT_SCALE_FACTOR` only at startup) |
| Input | `qt_mouse` (click, double/triple click, press/release, move, hover, context menu with `choose="File > Export"`), `qt_scroll` (wheel, to an end, into view), `qt_drag` (drag and drop with real QDrag/MIME, reorder, rubber band, splitter and dock handles), `qt_drop` (drop files, text, HTML or MIME from outside the app onto a widget or QML `DropArea`), `qt_keys` (chords, sequences, key down/up, Unicode text, paste), `qt_focus` (get, set, Tab walk). All take `input_mode="os"` for real cursor and key events (best effort; needs a real desktop) |
| Inspecting | `qt_widget_details`, `qt_get_text`, `qt_menu_items`, `qt_active_popup`, `qt_signals`, `qt_layout_check`, `qt_thread_check`, `qt_messages`, `qt_scene_snapshot`, `qt_vtk_scene_info` |
| Evidence | `qt_visual_diff`, `qt_trace`, `qt_highlight`, `qt_accessibility_audit`, `qt_timing` |
| Widgets | `qt_set_value` (combo, spin box, slider, dial, date/time; `step`), `qt_item_view` (list/table/tree: find, select, expand, edit, sort, read, count), `qt_menu` (`File > Export > PNG`, tool-button menus), `qt_read_hint` (status bar, tooltips), `qt_container` (tabs, stacked pages, group boxes, scroll areas), `qt_dialog` (message, file, colour, font, input), `qt_graphics` (click/drag scene items), `qt_qml` (QQuickItem tree), `qt_qml_property` (Quick property access) |
| Reliability | Every input/action tool auto-waits for its target to be visible, enabled and positionally stable (per-call timeout `wait_timeout_ms`; a screenshot is attached to the timeout error). Every wait or delay argument (`timeout_ms`, `wait_timeout_ms`, `idle_ms`, `delay_ms`, `step_delay_ms`, `hold_ms`, batch `wait_ms`) must be a finite number from 0 to 120000 ms; anything else is rejected, never silently clamped. `qt_expect` (text, enabled, checked, visible, focused, count, geometry, property, model data; readable diff on mismatch; optional retry `timeout_ms`). `qt_wait_until` (window/dialog appears or closes, busy cursor ends, animation finished, event loop idle, signal emitted) |
| App control | `qt_emit_signal`, `qt_signal_spy`, `qt_settings`, `qt_clipboard`, `qt_animations` (best effort, not a global clock), `qt_stub` (file dialogs, network), `qt_host` (Houdini/Blender/Maya/Nuke; Maya unverified, see [docs/VERIFIED.md](docs/VERIFIED.md)) |
| Locators and codegen | `qt_generate_locator` (stable, ref-free locator with explanation and uniqueness check), `qt_codegen` (`start`/`status`/`stop`: record tool calls into a runnable pytest file; see [Locators and generated tests](#locators-and-generated-tests)) |

## Capability groups

Every tool belongs to one group. Expose only what an agent needs: fewer tools cost less
context and give a prompt-injected agent less to misuse. Tools marked `*` only read state and
survive `--read-only`.

| Group | Tools |
|---|---|
| `core` | `qt_list_instances`*, `qt_select_instance`*, `qt_snapshot`*, `qt_find_widget`*, `qt_generate_locator`*, `qt_screenshot`*, `qt_find_anywhere`*, `qt_widget_details`*, `qt_get_text`*, `qt_wait_for`*, `qt_batch`*, `qt_list_windows`*, `qt_object_tree`*, `qt_active_popup`*, `qt_menu_items`*, `qt_messages`*, `qt_thread_check`*, `qt_signals`*, `qt_layout_check`*, `qt_scene_snapshot`*, `qt_neighbors`*, `qt_describe_layout`*, `qt_check_visible`* |
| `input` | `qt_click`, `qt_type`, `qt_set_property`, `qt_invoke_slot`, `qt_trigger_action`, `qt_mouse`, `qt_scroll`, `qt_drag`, `qt_drop`, `qt_keys`, `qt_focus` |
| `widgets` | `qt_set_value`, `qt_item_view`, `qt_menu`, `qt_read_hint`*, `qt_container`, `qt_dialog`, `qt_graphics`, `qt_qml`*, `qt_qml_property` |
| `window` | `qt_window`, `qt_resize_sweep`, `qt_find_min_size`, `qt_dock`, `qt_environment` |
| `evidence` | `qt_record`*, `qt_visual_diff`, `qt_trace`, `qt_highlight`, `qt_codegen`, `qt_accessibility_audit`*, `qt_timing` |
| `assert` | `qt_expect`*, `qt_wait_until`* |
| `app` | `qt_emit_signal`, `qt_signal_spy`, `qt_settings`, `qt_clipboard`, `qt_animations`, `qt_stub`, `qt_host` |
| `lifecycle` | `qt_launch`, `qt_close` |
| `attach` | `qt_attach` |
| `eval` | `qt_eval` (**equivalent to code execution**, see below) |
| `vtk` | `qt_vtk_scene_info`*, `qt_vtk_screenshot`* |

| Option | Effect |
|---|---|
| (default) | `core`, `input`, `widgets`, `assert`, `lifecycle` and `attach`: find, read, drive and assert on an app, and start or attach to one. `window`, `evidence`, `app` and `vtk` are opt-in; `eval` is off unless asked for |
| `--capabilities core,input` or `QTPY_MCP_CAPABILITIES=core,input` | exactly these groups (`core` is always on); `all` = every group |
| `--capabilities=+window,+evidence,+app,+vtk` or `QTPY_MCP_CAPABILITIES=+window,+evidence,+app,+vtk` | the default set plus (`+`) or minus (`-`) groups, here the old default of everything but `eval`; do not mix with plain names |
| `--read-only` or `QTPY_MCP_READ_ONLY=1` | only the `*` tools, combined with `--capabilities` |
| `--os-input on\|off\|minimal` or `QTPY_MCP_OS_INPUT` (config file: `os_input`) | real OS mouse and keyboard input (`input_mode="os"`). `minimal` (default) offers it only on `qt_drag` (native `QDrag`) and `qt_keys` (OS-wide shortcuts). `on` offers it on every input tool. `off` hides it from the model completely: no `input_mode` parameter in any tool schema, nothing in descriptions or instructions. A call that passes `input_mode="os"` anyway, including in a `qt_batch` step, fails with an error that tells the model to use `input_mode="qt"` |

A disabled tool is missing from the tool list and a call to it fails with "Unknown tool".
`qt_batch` steps are checked against the same rules. `scripts/measure_tools.py` prints the
size of the tool list a client receives (`--capabilities`, `--read-only`, `--per-tool`).

## Calling slots and running code

`qt_invoke_slot(ref, method_name, args=[...])` calls a slot, signal or `Q_INVOKABLE` method
found in the object's Qt meta-object (never an arbitrary Python attribute). JSON arguments are
converted to the declared parameter types: `int` (and the other integer types), `double` and
`float`, `bool`, `QString`, `QStringList`, `QVariantList`, `QVariantMap`, `QVariant`. A value of
the wrong type is an error (a string is never turned into a number, `true` is not an `int`),
and other parameter types (widgets, enums, structs) cannot be passed. The return value comes
back as JSON; if it cannot be expressed in JSON you get its `repr`, marked as inexact. It is in
the `input` group and on by default.

`qt_eval(code, ref=None)` runs Python inside the app on its GUI thread, with `widget` (the
object `ref` names), `app`, `Qt`, `QtCore`, `QtGui` and `QtWidgets` in scope. An expression
returns its value; statements return the variable `result`; `print()` output and tracebacks
come back too. **This is equivalent to arbitrary code execution as the app's user**: read
files, start processes, open sockets. Prefer a dedicated tool when one fits. It is off unless
**both** switches are set:

1. the server exposes the `eval` group: `--capabilities +eval` (or `QTPY_MCP_CAPABILITIES=+eval`), and
2. the application itself is started with `QTPY_MCP_ALLOW_EVAL=1`.

The second one lives in the app's own environment, so changing the MCP server configuration
alone cannot turn evaluation on. Limits: `timeout_ms` (default 10 s, at most 120 s; the code
is interrupted at the next Python bytecode, so a long blocking call into C or Qt code is only
stopped once it returns, and the GUI is frozen meanwhile) and `max_output_chars` (default
20,000, at most 200,000) for printed output, the value and the traceback.

### QML

Every tool either works on Qt Quick refs or rejects them with an error that names the tool to use
instead; a test fails if a new tool has no QML row. What each tool does, the known limits and the
per-binding results are in [QML status](docs/QML_STATUS.md).

## Configuration

| Variable | Meaning |
|---|---|
| `QTPY_MCP_PROBE=1` | auto-install the probe when a `QApplication` is created |
| `QTPY_MCP_ALLOW_EVAL=1` | app side: allow `qt_eval` (also needs `--capabilities +eval` on the server) |
| `QTPY_MCP_CAPABILITIES` / `QTPY_MCP_READ_ONLY` | server side: capability groups and read-only mode (see above) |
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
file readable only by your user. See [SECURITY.md](https://github.com/ColinKennedy/qtpy-mcp/blob/main/SECURITY.md).

## Testing without an agent

`qtpy_mcp.client` is the same probe tools as plain Python functions — synchronous
(`QtClient`) or `async` (`AsyncQtClient`) — connecting straight to the probe's TCP socket,
no MCP server or LLM involved:

```python
from qtpy_mcp.client import QtClient


def test_increment_button() -> None:
    with QtClient.connect() as qt:  # one running app; pass pid/id/title for several
        btn = qt.find_widget(object_name="IncrementButton")["widgets"][0]["ref"]
        qt.click(btn)
        label = qt.find_widget(object_name="CounterLabel")["widgets"][0]["ref"]
        assert "1" in qt.get_text(label)["text"]
```

Installing `qtpy-mcp` also registers a `pytest` plugin with fixtures to launch, attach to
and close an app around each test, with clean settings and a screenshot saved on failure:

```python
def test_app_starts_up(qtpy_mcp_launch):
    qt = qtpy_mcp_launch(["myapp"])  # terminated automatically at the end of the test
    assert qt.find_widget(object_name="MainWindow")["count"] == 1
```

- `qtpy_mcp_launch`: starts a command with the probe enabled (`QTPY_MCP_PROBE=1` — no code
  change needed in the target), waits for it to register, and returns a connected
  `QtClient`; every app it started is terminated and every client closed at teardown.
- `qtpy_mcp_settings_env`: environment variables pointing a launched app's `QSettings` at a
  throwaway per-test directory (merged into `qtpy_mcp_launch` automatically). Covers the
  `IniFormat`/file-backed config Linux and macOS use by default; an app wanting the same
  isolation on Windows should call `QSettings.setDefaultFormat(QSettings.IniFormat)`.
- On failure, a screenshot of each app still open is written under `test-artifacts/`
  (override with `QTPY_MCP_ARTIFACTS_DIR`) and linked from the pytest report.

### Locators and generated tests

Refs (`w12`) only live for one session, so tests must not store them. A *locator* is plain
JSON that finds the widget again each run. `qt_generate_locator(ref)` returns the most stable
one and says why:

| Order | Strategy | Stability | Breaks when |
|---|---|---|---|
| 1 | `object_name` | high | the objectName changes |
| 2 | `accessible` (accessibleName + class) | high | the accessible name changes |
| 3 | `text` (button, label or group-box text + class; not text with digits) | medium | the text is reworded or translated |
| 4 | `neighbour` (position next to a sibling that has one of the above) | medium | widgets are inserted between them |
| 5 | `tree_path` (classes, names and indices from the window) | low | the widget structure changes |

The first strategy that matches exactly one widget right now wins; the result also lists
what the others did. Give widgets an `objectName` and you get the first row. Locators carry a
`version` and a `kind` (`"widget"` today) so QML items can be added later without changing the
format; QML refs are rejected with an error that points at `qt_find_widget`.

`qt_codegen(action="start")` records your tool calls (clicks, typing, key presses, set value,
slot calls, menu and action triggers; `get_text` becomes an assertion), and
`qt_codegen(action="stop", path="test_app.py", app_command=["python", "app.py"])` writes a
runnable pytest file built on `qtpy_mcp.client` and the `qtpy_mcp_launch` fixture. Only calls
that succeeded are recorded, and real user input is not recorded. Generated code looks like:

```python
SAVE_BUTTON: Locator = {
    "version": 1,
    "kind": "widget",
    "strategy": "object_name",
    "object_name": "SaveButton",
}


def test_recorded(qtpy_mcp_launch: Callable[..., QtClient]) -> None:
    qt = qtpy_mcp_launch(["python", "app.py"])
    qt.call("click", ref=locate(qt, SAVE_BUTTON))
```

`qtpy_mcp.client.codegen.locate(qt, locator)` waits up to 5 seconds for exactly one match and
raises `LocatorError` otherwise. From Python, `Recorder` and `emit_pytest_file` do the same
without an agent.

Headless by default: the `qtpy_mcp_launch` fixture starts apps on the `offscreen` Qt platform (no window, no focus
stolen, no real input; `headless=False` or `QTPY_MCP_HEADLESS=0` opts out), and the `qtpy_mcp_inprocess` fixture
drives widgets and QML built inside the test itself with no subprocess or socket. Default `input_mode="qt"` never
takes the OS foreground. Which tools need a shown window or a real desktop is in
[docs/HEADLESS.md](https://github.com/ColinKennedy/qtpy-mcp/blob/main/docs/HEADLESS.md).

CI recipe: headless Linux needs `QT_QPA_PLATFORM=offscreen` (or a real X server via `xvfb-run`
if a test needs actual rendering); Windows and macOS runners need nothing special. See
[tests/test_client.py](https://github.com/ColinKennedy/qtpy-mcp/blob/main/tests/test_client.py) and
[tests/test_pytest_plugin.py](https://github.com/ColinKennedy/qtpy-mcp/blob/main/tests/test_pytest_plugin.py) for complete, runnable examples,
including the `requires_socket`/`qt` markers CI uses to skip what a given runner can't do.

## Development

See [CONTRIBUTING.md](https://github.com/ColinKennedy/qtpy-mcp/blob/main/CONTRIBUTING.md). Quality gates in CI: `ruff`, `mypy --strict`, tests on
PySide6 / PyQt6 / PyQt5 (Linux, Windows, macOS), a Blender smoke test, build checks and
`pip-audit`. Every merge to `main` is released automatically; see "Releasing" in CONTRIBUTING.md.

## License

MIT OR Apache-2.0, at your option ([LICENSE-MIT](https://github.com/ColinKennedy/qtpy-mcp/blob/main/LICENSE-MIT), [LICENSE-APACHE](https://github.com/ColinKennedy/qtpy-mcp/blob/main/LICENSE-APACHE)).
Portions derive from `qt-mcp`; see [NOTICE](https://github.com/ColinKennedy/qtpy-mcp/blob/main/NOTICE).
