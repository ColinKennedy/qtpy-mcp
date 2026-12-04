# Playwright-parity gap plan

Nine workstreams that close the gaps found when comparing qtpy-mcp 0.9.0 with
playwright-mcp. Each one is sized for **one git worktree, one branch, one subagent, one PR**
against `main`.

Baseline: `main` after PR1-PR9 and #19 (Frida attach). `qt_launch` (PR #12) is still open.

## Workstreams at a glance

| # | Workstream | Branch | Depends on | Touches (owns) |
|---|---|---|---|---|
| 1 | Launch and close apps | `parity/launch` | none (takes over PR #12) | `server/mcp_server.py` (launch tools), `client/launcher.py`, new `server/lifecycle.py` |
| 2 | Code evaluation (gated) | `parity/eval` | 3 (capability gate) | new `probe/evaluator.py`, `qt_invoke_slot` args |
| 3 | Tool surface and capability groups | `parity/caps` | none, **land first** | new `server/capabilities.py`, tool registration |
| 4 | Real-world verification | `parity/verify` | none | `tests/real/`, CI job, doc status lines |
| 5 | Codegen and locators | `parity/codegen` | none | `client/codegen.py`, new tools `qt_generate_locator`, `qt_codegen` |
| 6 | Security docs and attach controls | `parity/security` | none | `SECURITY.md`, `attach.py`, probe auth |
| 7 | Configuration and transports | `parity/config` | 3 (reads capabilities) | new `server/config.py`, `server/__main__.py` |
| 8 | Release and maturity | `parity/release` | 4 | `.github/workflows/`, `CHANGELOG.md`, `CONTRIBUTING.md` |

| 9 | QML integration and leftovers | `parity/qml-finish` | in-flight QML branches merged | `probe/_quick*.py`, `_capture.py`, QML gaps below |

Suggested merge order: **in-flight typing and QML branches → 3 → (1, 4, 5, 6 in parallel) → 2, 7 → 9 → 8**.

## Already in flight (do not duplicate)

Other agents are working in sibling worktrees under `.claude/worktrees/`. This plan was
written from reading their files, not their git state, so check each branch before
starting. Anything marked "gap" is **not** covered by them and is owned by this plan.

| Worktree / branch | What it does | Overlaps workstream |
|---|---|---|
| `qml-core` / `qml/core` | QML as a first-class target: `q…` refs, QQuickItem/QQuickWindow/QQuickWidget in `qt_snapshot`, `qt_object_tree`, `qt_find_widget` (id, class, text, properties), `qt_widget_details`, spatial tools, `qt_accessibility_audit`; new `qt_qml_property` (get, set, list, signals, methods, `call`). Shared helpers in `probe/_quick.py`. | 2, 3, 5 |
| `qml-input` / `qml/input` | Pointer, wheel, key and drag events into Quick items; actionability checks (covered, clipped, transparent); `qt_set_value`, `qt_container`, `qt_item_view`, `qt_dialog`, `qt_expect`, `qt_wait_until`, signal spy and animations for QML. Also adds `AGENTS.md`. | 4, 6 |
| `qml-capture` (branch not checked) | Screenshots, GIF, highlight and annotation for QML via `probe/_capture.py`. | none |
| `qml-realapps` (branch not checked) | Opt-in suite that runs real FOSS QML apps (pinned qtdeclarative examples: controls gallery, todolist, views, animation, samegame), nightly on Ubuntu. | **4** |
| `qml-first-class` (branch not checked) | Earlier base for the QML work. May be superseded by the branches above. | none |
| `typing/no-any-typeddict` | Removes `Any`, adds TypedDicts across about 72 files. | **all** (merge conflicts) |
| `typing/no-duck-typing-b` | Removes duck typing. | **all** (merge conflicts) |

Consequences for this plan:
- **Merge the typing branches first, then rebase every workstream.** They touch most files.
- The QML branches each carry a private stand-in copy of the "resolve a ref to a Quick item"
  logic (`_quick.py`, `_quick_input.py`, `_capture.py`). Workstream 9 unifies them.
- Workstream 4 must reuse `qml-realapps` instead of building a second real-app harness.
- Workstream 2 must reuse `qt_qml_property.call` for QML and not add a second QML call path.
- Workstream 3 must count the QML tools (`qt_qml_property`) when it measures tool-list size.

## Rules for every subagent

1. Work only in your own worktree and branch. Never push to `main`; open a **draft PR**.
2. Stay inside the files in "Touches". Shared hotspots are listed below: keep edits there
   small and additive, and rebase on `main` right before opening the PR.
3. Every PR: tests, `ruff` and `mypy --strict` clean, a `CHANGELOG.md` entry under
   `[Unreleased]`, and README rows only in your own section.
4. Do not claim something works unless it ran for real. If you could not verify it (no
   licence, locked desktop, no display), say so in the PR and in the docs.
5. Prefer an option on an existing tool over a new tool (tool count is a goal-level risk, see 3).
6. Anything outward-facing or hard to reverse (release workflow, publishing, injection
   behaviour) is **proposed in the PR description and left for the repo owner to merge**.

7. **QML is first-class** (rule from the in-flight `AGENTS.md`): any new tool, or change to a
   tool, must accept `QQuickItem` and `QQuickWindow` refs as well as widgets, with a real
   `.qml` fixture and test, or reject QML with a clear documented error. Keep QtQuick
   imports lazy.
8. Follow the typing and error rules from the in-flight branches: no `Any`, TypedDicts for
   results, no duck typing, no blanket `except` or silent recovery (catch specific
   exceptions and log them).

Shared hotspots (expect merge conflicts, resolve by keeping both sides):
`src/qtpy_mcp/server/mcp_server.py`, `README.md`, `CHANGELOG.md`, `pyproject.toml`.

---

## 1. Launch and close apps

**Gap:** Playwright starts and closes its own browser. qtpy-mcp needs an app that is already
running with the probe, or Frida attach (CPython only).

**Do**
- Rebase or replace PR #12 (`qt_launch`): start a command with the probe pre-enabled
  (`QTPY_MCP_PROBE=1`), wait until it registers, return its pid and instance id.
- Add `qt_close(instance, force=False)`: graceful (`QApplication.quit()` / close all
  windows), then terminate on timeout if `force`.
- Reuse `client/launcher.py` so tests and the MCP tool share one implementation.
- Options: `args`, `cwd`, `env`, `startup_timeout`, `binding` (`QT_PREFERRED_BINDING`),
  `offscreen` (`QT_QPA_PLATFORM=offscreen`), capture stdout/stderr into `qt_messages`.
- Launched apps are closed when the MCP server exits (opt out with `keep_alive=True`).
- Works for non-Python Qt apps only if they load the probe; say so plainly in the docs.
- **QML:** add `qt_launch(qml="app.qml", mode="engine"|"view", initial=..., style=...)` so a
  bare `.qml` file can be started without a Python wrapper. Reuse the loader logic in
  `qml-realapps` (`tests/realapps/qml_launcher.py`) rather than rewriting it.

**Done when:** an agent can launch the sample app, drive it, close it and see it gone from
`qt_list_instances`, on Linux, macOS and Windows CI. Crashed or never-registering apps return
a clear error with captured output.

**Not in scope:** attaching to un-instrumented C++ apps (accessibility backend).

## 2. Code evaluation (gated)

**Gap:** Playwright has `browser_evaluate` / `browser_run_code_unsafe`. qtpy-mcp's
`qt_invoke_slot` takes no arguments, so an agent cannot read model data or call a method with
parameters unless a built-in tool covers it.

**Do**
- `qt_invoke_slot(ref, method_name, args=[...])`: JSON-typed arguments converted to the
  slot's parameter types. Return the result when it is JSON-friendly. Safe, **on by default**.
- `qt_eval(code, ref=None, instance=None)`: run a Python expression/snippet in the app on the
  GUI thread with `widget` (the resolved ref), `app` and the Qt module in scope. Return the
  value or the traceback. **Off by default**; enabled only by the `eval` capability group
  (workstream 3) and an explicit `QTPY_MCP_ALLOW_EVAL=1` set on the *probe* side too, so a
  compromised server config cannot turn it on alone.
- Timeout and output-size limits. Name it clearly as equivalent to code execution.
- **QML:** `qml-core` already adds `qt_qml_property(action="call")` for QML functions and
  `Q_INVOKABLE`. Do not duplicate it: make `qt_invoke_slot` route QML refs to the same code,
  and for `qt_eval` on a QML ref expose `item` and the root `engine`. Known limit to keep
  documenting: `call` needs `Q_ARG`, so it fails on PySide2.

**Done when:** tests prove `qt_eval` is rejected without both switches, works with them, runs
on the GUI thread, and that `qt_invoke_slot` args round-trip for int, str, bool, float, list.

## 3. Tool surface and capability groups (land first)

**Gap:** about 62 tools versus about 25 core tools in Playwright. No way to hide optional
groups, no read-only mode. This costs agent context and increases risk.

**Do**
- Measure first: write a script that prints the size (characters and rough tokens) of the
  tool list as sent to a client. Put the number in the PR.
- Add `server/capabilities.py`: named groups, for example `core`, `input`, `widgets`, `window`,
  `evidence`, `assert`, `app` (settings, clipboard, stubs, host), `attach`, `eval`, `vtk`.
- `--capabilities a,b,c` flag and `QTPY_MCP_CAPABILITIES` env var. Default keeps today's behaviour minus
  `eval`. Provide a `--read-only` mode that exposes only inspection tools.
- Register tools through one decorator (`@qt_tool(group=...)`) so other workstreams just tag
  their tools.
- Trim tool descriptions and parameter docs; keep the examples that change agent behaviour.
- Consider merging near-duplicate tools only where a clean option exists; do not break
  existing names without a deprecation alias.

**Done when:** a documented before/after token count, tests that disabled groups are absent
from the tool list and rejected if called, and the README lists each tool's group.

## 4. Real-world verification

**Gap:** Houdini was never run for real; `input_mode="os"` was only tested against a fake
backend; `qt_host` is untested for Houdini, Maya and Nuke; DPI and animations are best effort.

**Do**
- Add `tests/real/` (marked `@pytest.mark.real`, skipped by default) with end-to-end tests
  against a real, separate Qt process: every tool family once, through the MCP server.
- CI job: Linux with Xvfb to test `input_mode="os"` for real (XTest); Windows and macOS real
  desktop where the runner allows it. Keep the Blender smoke test and extend it to
  `qt_host`.
- Houdini and Maya/Nuke: add a runnable checklist script plus a results table in the docs
  (`docs/VERIFIED.md`: tool x environment x date x result). Items needing a licence stay
  marked **unverified** until someone runs the script. Do not mark them verified from stubs.
- **Reuse `qml-realapps`** (pinned real QML apps, `tests/realapps/`, nightly workflow). Do
  not build a second harness. What it does not cover, and this workstream adds: real
  **widget** apps (a pinned open-source PySide/PyQt app), Windows and macOS runs (it is
  Ubuntu-only), `input_mode="os"`, and DCC hosts.
- Fix bugs found along the way, one commit each, with a regression test.
- Test the hard cases: modal dialogs open while a tool runs, apps that block the GUI thread,
  app exit mid-call, multi-monitor and high DPI.

**Done when:** `docs/VERIFIED.md` exists, the README status lines match it, and the real
tests run in CI on at least Linux.

## 5. Codegen and locators

**Gap:** Playwright has `browser_generate_locator` and `--codegen`. `client/codegen.py`
exists but is a stub and no MCP tool exposes it.

**Do**
- `qt_generate_locator(ref)`: return the most stable locator for a widget, in preference
  order: `objectName`, accessible name + role, unique text, relation to a neighbour, tree
  path. Say which one it chose and how stable it is (is it unique right now?).
- Recording: `qt_codegen(action="start"|"stop")` records the agent's tool calls (and optionally
  real user input via an event filter) and emits a runnable pytest file using
  `qtpy_mcp.client` and the plugin fixtures.
- **QML:** locators for Quick items prefer QML `id`, then `objectName`, then text, then
  delegate index inside a view (`row`/`text`). Refs start with `q`, and they must not be
  baked into generated tests (refs are per-session; locators are not).
- Replay test: record a session on the sample app, run the generated file, assert it passes.
- Document the client library and pytest plugin in the README (currently missing).

**Done when:** the generated test for the sample app passes unmodified, and locators are
re-resolved after a UI change that moves widgets but keeps `objectName`s.

## 6. Security docs and attach controls

**Gap:** SECURITY.md only describes the localhost token. It says nothing about Frida
injection, `qt_stub`, `qt_host`, `qt_eval`, or `input_mode="os"`.

**Do**
- Rewrite the threat model: who can reach the probe, what each powerful feature can do,
  what an attacker with the registry file can do, what attach crosses (privilege boundary,
  AV/EDR flags).
- Add an attach policy: `QTPY_MCP_ALLOW_ATTACH` (server side) defaulting to **off** unless
  the `attach` capability group is enabled; refuse to attach to processes owned by another
  user or running elevated unless explicitly allowed; print a clear message when blocked.
- Registry and token hardening review: file permissions on Windows (ACLs, not just mode
  bits), token length, constant-time compare, bind address, request size limits.
- Optional audit log of tool calls (`QTPY_MCP_AUDIT_LOG=<path>`) with secrets redacted.
- Add a redaction option so typed text for fields tagged as secret (password echo mode)
  does not appear in responses or traces.

**Done when:** SECURITY.md covers every feature above, the attach policy has tests, and a
security review (`/security-review`) of the branch has no open findings.

## 7. Configuration and transports

**Gap:** env vars only. Playwright has a config file, output directory, timeouts, secrets,
redaction, and HTTP transport.

**Do**
- Config file (`qtpy-mcp.toml`, path via `--config`): capabilities, instance defaults, timeouts
  (action, wait, screenshot), output directory, screenshot size limits, redaction rules.
  Precedence: CLI flag > env var > config file > default. One schema, documented in the README.
- `--output-dir`: where screenshots, GIFs, traces and visual diffs are written; tools return
  paths relative to it (`--file-paths relative|absolute`).
- Streamable HTTP transport: `--port`, `--host` (default `127.0.0.1`), `--allowed-hosts`,
  with a warning when binding beyond loopback. Stdio stays the default.
- `--secrets <dotenv>`: values usable as placeholders in `qt_type` and never echoed back.
- Idle timeout for launched or attached instances.

**Done when:** each option has a test, `qtpy-mcp --help` documents them, and an HTTP client
can list tools and drive the sample app.

## 8. Release and maturity

**Gap:** 0.x, eight versions published in one day, every merge to `main` auto-releases, and
little evidence of testing against real apps.

**Do (propose, do not merge without the owner):**
- Change releases to tag-driven or label-driven instead of every merge; add a release
  checklist in `CONTRIBUTING.md`.
- Add a stability table to the README: stable / beta / experimental per tool group, taken
  from `docs/VERIFIED.md` (workstream 4).
- Deprecation policy for tool renames; keep aliases for one minor version.
- Coverage report in CI and a minimum for `probe/` and `server/`.
- Define the **1.0 criteria**: real-app tests green on three OSes, security docs complete,
  config and capabilities stable, no unverified tool in the default group.
- Fix the PyPI page: ensure the long description renders and links resolve (the page was
  unreachable by automated fetch during the review; check it in a browser).

**Done when:** the release workflow change is reviewed by the repo owner, the stability
table matches the verified-status document, and 1.0 criteria are written down.

## 9. QML integration and leftovers

**Gap:** the in-flight QML branches cover most tools, but they were built in parallel and
each has its own stand-in helpers, and they list known gaps. This workstream starts only after
`qml/core`, `qml/input`, capture and realapps are merged (or abandoned).

**Do**
- **Unify helpers:** one shared module for "resolve a ref to a QQuickItem/QQuickWindow",
  QtQuick lazy import and window/screen rects. Delete the copies in `_quick_input.py` and
  `_capture.py`. Pure refactor, behaviour unchanged, proven by the existing tests.
- **Coverage audit:** a test that walks every registered tool and fails if a tool neither
  handles a Quick ref nor rejects it with a documented error (enforces the `AGENTS.md` rule).
- Close the gaps the branches themselves report:
  - `input_mode="os"` for dragging QML items.
  - The "covered" check ignores items driven only by `TapHandler` / `PointerHandler`.
  - Native (non-QML) file dialogs opened from QML are not stubbed by `qt_stub`.
  - `qt_qml_property(call)` does not work on PySide2.
  - Items destroyed by QML mid-walk are silently skipped (log and report them instead).
- Not seen in any branch, so check and add if missing: `qt_attach` (Frida) into a QML-only
  app and a `QQmlApplicationEngine` that is created after attach; `qt_visual_diff`,
  `qt_trace` and `qt_timing` on Quick windows; QML in `qt_host`; `qt_resize_sweep` and
  `qt_environment` (DPI, palette) on Quick windows; Quick-aware `qt_find_min_size`.
- Qt 5 versus Qt 6: run the QML suite on PySide2/PyQt5 as well as 6.x and write down what
  differs.

**Done when:** one shared resolver, the audit test passes, each listed gap is fixed or has
a documented, tested error, and the README QML section lists remaining limits honestly.

---

## How to run this plan

From the repo root, one subagent per workstream, each in its own worktree:

```
git worktree add .claude/worktrees/parity-capabilities -b parity/caps origin/main
```

Start with workstream 3, merge it, then start the others from the updated `main`.
Give each subagent: this file, its section number, and the rules above.
