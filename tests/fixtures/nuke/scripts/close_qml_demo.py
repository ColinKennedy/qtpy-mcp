"""Close the QML demo windows.

Run inside Nuke (``qt_host`` -> Tcl ``python -exec``): close the QML demo window(s) opened by
``qml_host.py`` so the next test module starts from a clean slate.

``HOSTING`` (set by the test) names the one to close; every open one when it is ``"all"``.
"""

import __main__

_kept = getattr(__main__, "qtpy_mcp_test_windows", {})

for _key in list(_kept):
    if HOSTING in ("all", _key):  # noqa: F821  (set by the test before this file runs)
        _window, _bridge = _kept.pop(_key)
        _window.close()
        _window.deleteLater()
        _bridge.deleteLater()
