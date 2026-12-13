# Contributing

Thanks for contributing to `qtpy-mcp`.

## Development setup

```bash
git clone <this repository>
cd qtpy-mcp
uv sync --group dev --extra pyside6      # or pyqt6 / pyqt5 / pyside2
```

## Local checks

Run these before opening a pull request (CI runs the same):

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy                       # strict
uv run pytest -v                  # needs a Qt binding; set QT_PREFERRED_BINDING to choose
```

Tests that do not need Qt (routing, registry, GIF encoding) run without any binding:

```bash
uv run pytest tests/test_registry.py tests/test_instances.py tests/test_semantic_tools.py
```

`tests/test_multiprocess.py` starts several real offscreen Qt processes and checks that
requests are routed to the right one by window title, process id, name and description.
If you change routing, extend it.

Qt.py (2.0.3 and later) ships its own `Qt-stubs` and depends on `types-PySide6`, so mypy
checks Qt code against the real PySide6 types with nothing extra to install. Do not add
local Qt stubs: they would shadow the real ones. Where the PySide6 stubs are wrong (for
example `QApplication.instance()` is declared non-optional), use a `cast` or
`qtpy_mcp.probe._qt.running_app()` instead of a blanket `# type: ignore`. VTK and PyVista
have no type information and stay untyped (see `pyproject.toml`).

## Adding or changing a tool

Tools are the functions registered with `@qt_tool` in `src/qtpy_mcp/server/mcp_server.py`. What a client (and an
automated grader such as Glama's TDQS) sees is the tool list, so write for that:

- Start with one sentence saying what the tool does, then when to use it instead of a neighbouring tool.
- Document **every** parameter in an `Args:` block. It becomes the parameter's schema description, and the block is
  removed from the tool description. `instance` is covered for you.
- Use a `Literal` type (see the aliases at the top of `mcp_server.py`) for a parameter with a fixed set of values,
  and keep it in step with the probe (`tests/test_tool_enums.py`).
- Pass `read_only=True` only for a tool that never changes the app. Add `destructive=True` for a call that can lose
  state, `idempotent=True` for one that is safe to repeat, and `mutates=True` for a read-only-policy tool such as
  `qt_batch` that can still change the app.
- Run `python scripts/measure_tools.py` to see what the change costs in tool-list size.

## Naming tools

All tools start with `qt_`. A tool that does one thing is named `qt_<verb>_<noun>` (`qt_find_widget`,
`qt_get_text`, `qt_set_property`). A tool that covers a family of operations through an `action`
or `mode` argument is named after what it works on (`qt_menu`, `qt_dialog`, `qt_item_view`,
`qt_container`). Checks end in `_check` (`qt_layout_check`). Give every new tool a description
that says what it changes, which sibling tool to use instead, and which opt-in group it needs.

## Pull requests

- Keep PRs focused. Update `README.md` for user-facing changes and `CHANGELOG.md` for notable ones.
- Make sure CI passes. CI also enforces a coverage floor (currently 60% overall, measured at
  73%); do not lower it to land a change, add tests instead. Run
  `uv run pytest --cov=qtpy_mcp --cov-report=term-missing` to see gaps.

## Releasing (maintainers)

A release happens automatically after every merge to `main`; CI does the rest (tests, build,
PyPI via trusted publishing, Git tag, and GitHub release).

1. Set a new `__version__` in `src/qtpy_mcp/__init__.py` and add a
   `## [X.Y.Z] - date` section to `CHANGELOG.md`.
2. Include those changes in every pull request targeting `main`.

The PR CI fails unless its version differs from `main` and its changelog section exists. After
the merge, the release workflow verifies those details again, runs the full CI matrix, builds
the distributions, publishes to PyPI, and creates the matching `vX.Y.Z` GitHub release.

Before bumping to a release that matters, check the README stability table still matches what is
tested, that every deprecation due for removal in this version (see below) is handled, and run
`uv build && uvx twine check --strict dist/*` to confirm the PyPI description renders. A bad
release is never overwritten: yank it on PyPI and merge a new patch version. Pre-release versions
such as `1.0.0rc1` are published as pre-releases.

### One-time PyPI setup

No API token is stored in GitHub. Instead, on <https://pypi.org/manage/account/publishing/>
add a *pending trusted publisher*:

| Field | Value |
|---|---|
| PyPI project name | `qtpy-mcp` |
| Owner / repository | this GitHub repository |
| Workflow name | `pypi.yml` |
| Environment name | `pypi` |

Then create a GitHub environment named `pypi` (Settings → Environments); adding required
reviewers there gives you a manual approval before each upload if you want one.

## Licensing

By submitting a contribution, you agree that your contribution is licensed under
`MIT OR Apache-2.0`.
