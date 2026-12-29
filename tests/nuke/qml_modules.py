"""QML modules for a Nuke that ships none.

An untouched Nuke has no QML module folders: even ``import QtQuick`` fails there with
``module "QtQml.WorkerScript" is not installed`` until an import path is given. A pipeline's QML
app has to provide one, and so do these tests. The modules must be the same Qt version as the
Nuke's own binding, so they are taken from the matching PySide wheel on PyPI (only its ``qml``
folder is extracted) and cached.

Nothing is tied to one Nuke version: the binding name and version come from the running Nuke
(PySide2 5.15.x in Nuke 15, PySide6 6.5.x and later after that).
"""

from __future__ import annotations

import json
import logging
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

logger = logging.getLogger(__name__)

# Which PyPI project holds the QML modules of each binding.
_PROJECTS = {"PySide6": "PySide6-Essentials", "PySide2": "PySide2"}
_PLATFORM_TAGS = {"win32": "win_amd64", "linux": "manylinux", "darwin": "macosx"}


def cache_root() -> Path:
    """Return the folder for the generated Nuke QML import path."""
    return Path(tempfile.gettempdir()) / "qtpy-mcp-nuke-qml"


def _wheel_url(project: str, version: str) -> str:
    with urllib.request.urlopen(f"https://pypi.org/pypi/{project}/{version}/json", timeout=60) as r:
        files = json.load(r)["urls"]

    tag = _PLATFORM_TAGS[sys.platform]

    for entry in files:
        if entry["packagetype"] == "bdist_wheel" and tag in entry["filename"]:
            return str(entry["url"])

    raise LookupError(f"{project} {version} has no wheel for {tag}")


def qml_import_path(binding: str, version: str) -> Path:
    """The ``qml`` folder for ``binding`` ``version``, downloaded and cached on first use."""
    target = cache_root() / f"{binding}-{version}" / "qml"

    if (target / "QtQuick").is_dir():
        return target

    project = _PROJECTS[binding]
    wheel = cache_root() / f"{binding}-{version}.whl"
    wheel.parent.mkdir(parents=True, exist_ok=True)
    logger.debug("downloading '%s' '%s' for its QML modules", project, version)
    urllib.request.urlretrieve(_wheel_url(project, version), wheel)
    prefix = f"{binding}/qml/"

    with zipfile.ZipFile(wheel) as archive:
        for member in archive.namelist():
            if member.startswith(prefix) and not member.endswith("/"):
                destination = target / member[len(prefix) :]
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(archive.read(member))

    wheel.unlink()

    return target
