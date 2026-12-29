"""Embedded Quick captures must use the window's current viewport and pixel ratio."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from qtpy_mcp.probe._qt import QT_BINDING
from tests.native_crash_support import run_native_case
from tests.qml_core_support import has_quick


@pytest.mark.qt
@pytest.mark.skipif(
    sys.platform != "win32" or QT_BINDING != "PySide6" or not has_quick(),
    reason="Windows PySide6 embedded Quick DPI regression",
)
def test_embedded_capture_tracks_window_across_dpi_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Embedded capture tracks window across DPI changes."""
    config = tmp_path / "screens.json"
    config.write_text(
        json.dumps(
            {
                "synchronousWindowSystemEvents": True,
                "windowFrameMargins": False,
                "screens": [
                    {
                        "name": name,
                        "x": x,
                        "width": width,
                        "height": height,
                        "logicalDpi": dpi,
                        "logicalBaseDpi": 96,
                        "dpr": 1,
                    }
                    for name, x, width, height, dpi in (
                        ("base", 0, 960, 720, 96),
                        ("fractional", 960, 1440, 1080, 144),
                        ("double", 2400, 1920, 1440, 192),
                    )
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("QT_QUICK_BACKEND", "software")
    monkeypatch.setenv("QT_QUICK_CONTROLS_STYLE", "Basic")
    script = Path(__file__).parent / "fixtures" / "embedded_mixed_dpi_capture.py"
    run_native_case(script, str(config), require_return=True)
