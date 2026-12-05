# Security Policy

## Supported Versions

Only the latest released version is supported with security fixes.

## Reporting a Vulnerability

Please do not open a public issue for security vulnerabilities.

Use GitHub's private vulnerability reporting flow:

- the repository's **Security → Report a vulnerability** page

Include:

- A clear description of the issue and impact
- Steps to reproduce
- Any proof-of-concept details
- Suggested mitigations (if known)

You will receive acknowledgement as quickly as possible, followed by triage,
fix development, and coordinated disclosure.

## Threat model

qtpy-mcp lets an AI agent (or a test script) drive desktop applications. Treat it like a
remote-control tool for your own session, not like a sandbox.

### Who can reach the probe

- The probe (`qtpy_mcp.probe`) runs inside the target app and listens on `127.0.0.1` only,
  on an ephemeral port. It is never bound to other interfaces.
- Every request must carry a per-process token (256 random bits by default). It is compared
  in constant time. A `QTPY_MCP_TOKEN` shorter than 16 characters is ignored with a warning.
- Requests are newline-delimited JSON, capped at 4 MiB; an oversized request is refused and
  the connection dropped.
- **Residual risk:** any local process of the same user that can read the token can control
  the app. Any local process can open the port, but without the token every call fails.
  A different user on the same machine cannot read the token (see registry below).

### Registry file and token

- Each probe writes `<id>.json` (port, pid, token) into a per-user directory
  (`%LOCALAPPDATA%\qtpy-mcp\instances`, `~/Library/Caches/qtpy-mcp/instances`, or
  `$XDG_RUNTIME_DIR/qtpy-mcp/instances`). Whoever can read that file controls the app.
- The restrictions below are applied when the directory is created; an existing directory is
  left as it is (files inside are still written owner-only on POSIX).
- POSIX: directory mode 0700, files 0600, written atomically. Entries that are not owned
  by the current user or are group/world accessible are ignored.
- Windows: the directory is restricted with `icacls` (inheritance removed, current user
  only). If that fails a warning is logged and the default per-user profile ACL applies.
  `QTPY_MCP_REGISTRY_DIR` overrides the location: you are then responsible for its
  permissions.
- Entries whose host is not loopback are ignored, and `QTPY_MCP_HOST` must be loopback, so
  a planted file cannot make the server send the token over the network. For a remote app
  use an SSH tunnel to a local port.

### What the powerful features can do

| Feature | Capability | Notes |
|---|---|---|
| Probe in general | Click, type, read text and screenshots, set properties, call slots, emit signals | Full control of the app as the user who runs it |
| `qt_attach` (Frida) | Runs Python inside another running process | Crosses a process boundary. Antivirus/EDR products commonly flag Frida injection; expect alerts on managed machines. See attach policy |
| `qt_stub` | Replaces file dialogs and network replies with canned answers | Can make the app read or write a path you choose, or accept forged server responses. Only in the app instance you target |
| `qt_host` (`host_run`) | Runs a host command (Houdini hscript, Maya MEL, Blender/Nuke Python) | Effectively arbitrary code execution inside the DCC, with its permissions. Untested against real DCCs |
| `input_mode="os"` | Moves the real cursor and sends real OS input | Acts on whatever is under the cursor, including other applications; needs an unlocked desktop. Use `qt` mode where possible |
| `qt_clipboard` | Reads and writes the system clipboard | May expose copied secrets to the model |
| `qt_settings`, screenshots, traces, GIFs | Read app state, write files under the evidence directory | Screenshots can contain secrets drawn on screen |
| `qt_eval` | Runs arbitrary Python inside the app | Off by default. Needs both `--capabilities +eval` on the server and `QTPY_MCP_ALLOW_EVAL=1` in the app. Equivalent to code execution as the app's user |
| `qt_launch` | Starts a program (or a `.qml` file) with the probe enabled | Runs whatever command the model names, as the user who runs the server. Disable the `lifecycle` group if the model should not start processes |
| HTTP transport | MCP over streamable HTTP | Binds to `127.0.0.1` by default; any other bind address is unauthenticated exposure |

### Attach policy

`qt_attach` is controlled by the **server-side** environment variable
`QTPY_MCP_ALLOW_ATTACH`; a tool argument cannot change it.

- `user` (default): only processes of the same user that are not elevated
  (administrator on Windows, root on POSIX).
- `any`: also processes of other users and elevated processes (Frida/OS permissions still
  apply).
- `off`: `qt_attach` is disabled.

If the owner or elevation of the target cannot be read, it is treated as blocked. The check is made just before attaching, so a process id reused in that instant is a
residual race. A blocked
attach returns a message that names the reason and the setting to change, and never loads
Frida. Do not set `any` unless you understand that the agent can then run code in
privileged processes. Attach also requires a CPython target and the `qtpy-mcp[frida]` extra.

### Limiting what the model can do

`--capabilities` / `QTPY_MCP_CAPABILITIES` choose which tool groups are exposed, and
`--read-only` / `QTPY_MCP_READ_ONLY=1` keep only tools that never change the app (see the
README). Use them to remove `attach`, `lifecycle`, `input` or `eval` entirely. These are
separate from the attach policy below, which still applies when the `attach` group is on.

### Secrets in responses and traces

Text in a line edit (or a QML `TextInput` / `TextField`) whose echo mode is Password,
PasswordEchoOnEdit or NoEcho, or in any widget or item with the dynamic property
`qtpy_mcp_secret=True`, is returned as `[REDACTED]` by
snapshots, widget details, `qt_get_text`, search results, `qt_expect` output and trace
folders. `qt_expect` refuses to compare the text of such a field (a pass/fail answer would let an agent guess it); `expected=""` checks that it is empty. **Not covered:** secrets
shown in screenshots, copied to the clipboard, or in non-password widgets; typing a secret
with `qt_type` is possible, the typed text then lives in the agent's own context. Use the
server's `--secrets` placeholders (`${secret:NAME}`) with `qt_type` (and typing steps of
`qt_batch`) so the value never enters the model's context; `qt_keys` does not expand them; `qt_codegen` records typed text as given, so do not record sessions that type
real passwords.

### Audit log

Set `QTPY_MCP_AUDIT_LOG=<path>` to append one JSON line per probe call and attach attempt
made by the MCP server (method, redacted parameters, outcome; never results). Credentials
keys are replaced by `[REDACTED]`, typed or pasted text is reduced to its length, long
strings are truncated, and the file is created owner-only on POSIX (on Windows it inherits the folder's permissions). Calls made directly through
`qtpy_mcp.client` are not logged.

### Not defended against

A malicious process running as the same user, a compromised target application, or a
model instructed to misuse the tools you gave it. Run untrusted automation in a VM or a
separate account.
