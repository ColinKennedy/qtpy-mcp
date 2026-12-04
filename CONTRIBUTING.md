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

## Pull requests

- Keep PRs focused. Update `README.md` for user-facing changes and `CHANGELOG.md` for notable ones.
- Make sure CI passes. CI also enforces a coverage floor (currently 60% overall, measured at
  73%); do not lower it to land a change, add tests instead. Run
  `uv run pytest --cov=qtpy_mcp --cov-report=term-missing` to see gaps.

## Releasing (maintainers)

Releases are **tag-driven**. Merging to `main` never publishes. Publishing happens only when a
maintainer pushes a tag `vX.Y.Z`; `.github/workflows/pypi.yml` then verifies, tests, builds,
publishes to PyPI (trusted publishing) and creates the GitHub release from the changelog.

PRs do not bump the version. They add a line under `## [Unreleased]` in `CHANGELOG.md` (CI
requires a changelog change; the `skip-changelog` label opts out).

### Release checklist

1. Start from an up-to-date `main` with green CI.
2. Pick the version (SemVer; while 0.x, breaking changes bump the minor version).
3. In one "Release X.Y.Z" PR: set `__version__` in `src/qtpy_mcp/__init__.py`, rename
   `## [Unreleased]` to `## [X.Y.Z] - YYYY-MM-DD` and add a fresh empty `## [Unreleased]` above it.
4. Check the README stability table still matches what is tested, and that every deprecation
   due for removal in this version (see below) is handled.
5. Locally: `uv build && uvx twine check --strict dist/*` (this also checks the PyPI long
   description renders).
6. Merge the PR, then tag the merge commit and push the tag:
   `git tag -a vX.Y.Z -m "vX.Y.Z" && git push origin vX.Y.Z`.
   The workflow refuses a tag that does not match `__version__`, has no changelog section, or is
   not on `main`.
7. Approve the `pypi` environment deployment if required reviewers are configured.
8. Verify: the PyPI page renders and its links work, `uvx qtpy-mcp@X.Y.Z --version` prints the new
   version, and the GitHub release notes match the changelog.

Pre-release tags such as `v1.0.0rc1` are published as pre-releases. A bad release is never
overwritten: yank it on PyPI and ship a new patch version.

## Deprecation policy

Applies to tool names, argument names, result fields and `qtpy_mcp.client` functions.

- A rename or removal is announced in `CHANGELOG.md` under `### Deprecated`.
- The old name keeps working as an alias for at least **one minor version** and returns a
  `deprecated` note naming the replacement. It is removed in the next minor release (0.x) or the
  next major release (1.x and later).
- Experimental features (see the README stability table) may change without an alias, but the
  change is still listed in the changelog.
- Removal is listed under `### Removed`.

## 1.0 criteria

1.0 is released only when all of these hold:

1. Real-application tests (not only the sample apps in `tests/`) are green on Linux, Windows
   and macOS.
2. `SECURITY.md` is complete: threat model, attach controls and any code-evaluation gating
   documented.
3. Configuration and capability groups are stable, and no breaking change to them is planned.
4. No tool that is unverified or experimental in the README stability table is in the default
   tool group.
5. Every tool group in the stability table is at least beta and the deprecation policy above has
   been followed for every rename since 0.9.
6. CI enforces a coverage floor, and the PyPI page renders correctly.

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
