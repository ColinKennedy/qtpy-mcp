"""Fetch the pinned real-world QML apps listed in manifest.toml (sparse, shallow, cached).

Cache directory: ``$QTPY_MCP_REALAPPS_DIR`` or ``~/.cache/qtpy-mcp-realapps``. The cache is
outside the repository on purpose: third-party code is never vendored. Only ``git clone`` /
``git sparse-checkout`` run here; no downloaded script is ever executed.
"""

from __future__ import annotations

import importlib
import logging
import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

MANIFEST = Path(__file__).with_name("manifest.toml")
GIT_TIMEOUT_SECONDS = 600


class FetchError(RuntimeError):
    """Raised when an app cannot be made available (offline, bad pin, no git)."""


@dataclass(frozen=True)
class Repo:
    """A pinned source repository from the manifest."""

    name: str
    url: str
    tag: str
    commit: str
    license: str
    sparse: tuple[str, ...]


@dataclass(frozen=True)
class App:
    """One real QML app from the manifest and how to start it."""

    name: str
    repo: Repo
    entry: str
    mode: str
    style: str
    features: str
    initial: str = ""
    context: tuple[str, ...] = ()
    hints: dict[str, str] = field(default_factory=dict)


def cache_dir() -> Path:
    """Return the folder that holds fetched app sources."""
    override = os.environ.get("QTPY_MCP_REALAPPS_DIR")

    return Path(override) if override else Path.home() / ".cache" / "qtpy-mcp-realapps"


def load_manifest() -> list[App]:
    """Read the apps listed in the manifest."""
    tomllib: Any = importlib.import_module("tomllib")  # stdlib on 3.11+

    with MANIFEST.open("rb") as handle:
        data = tomllib.load(handle)

    repos = {
        r["name"]: Repo(
            r["name"], r["url"], r["tag"], r["commit"], r["license"], tuple(r["sparse"])
        )
        for r in data["repo"]
    }

    return [
        App(
            a["name"],
            repos[a["repo"]],
            a["entry"],
            a["mode"],
            a.get("style", ""),
            a.get("features", ""),
            a.get("initial", ""),
            tuple(a.get("context", [])),
            dict(a.get("hints", {})),
        )
        for a in data["app"]
    ]


def _git(args: list[str], cwd: Path | None = None) -> str:
    try:
        done = subprocess.run(
            ["git", *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=True,
            timeout=GIT_TIMEOUT_SECONDS,
        )
    except FileNotFoundError as exc:
        raise FetchError("git is not installed") from exc
    except subprocess.TimeoutExpired as exc:
        raise FetchError(f"git {' '.join(args)} timed out (offline?)") from exc
    except subprocess.CalledProcessError as exc:
        raise FetchError(f"git {' '.join(args)} failed: {exc.stderr.strip()}") from exc

    return done.stdout.strip()


def ensure_repo(repo: Repo) -> Path:
    """Return the checkout dir for ``repo``, cloning it (pinned, sparse) if missing."""
    target = cache_dir() / repo.name

    if not (target / ".git").exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        log.info("cloning %s@%s into %s", repo.url, repo.tag, target)
        _git(
            [
                "clone",
                "--quiet",
                "--depth",
                "1",
                "--branch",
                repo.tag,
                "--filter=blob:none",
                "--sparse",
                "-c",
                "advice.detachedHead=false",
                repo.url,
                str(target),
            ]
        )

    head = _git(["rev-parse", "HEAD"], cwd=target)

    if head != repo.commit:
        raise FetchError(
            f"{repo.name}: checkout is {head}, manifest pins {repo.commit}; "
            f"delete {target} to refetch"
        )

    _git(["sparse-checkout", "set", *repo.sparse], cwd=target)

    return target


def ensure_app(app: App) -> Path:
    """Return the absolute path of ``app``'s QML entry file, fetching if necessary."""
    entry = ensure_repo(app.repo) / app.entry

    if not entry.is_file():
        raise FetchError(f"{app.name}: entry {app.entry} missing in {app.repo.name}")

    return entry
