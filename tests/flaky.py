"""Skip markers for tests that fail intermittently on CI and pass when the job is re-run.

Evidence (GitHub Actions runs of PR #51, ``typing/typed-replies``); every failed job below
passed unchanged when re-run, and PRs #48 and #49 (no related changes) were green:

* Run 47715875246: ``Qt . pyside6 . py3.12`` on ubuntu and windows failed in
  ``test_qml_input.py::test_drag_slider_handle_and_delta`` and
  ``test_qml_core.py::test_spatial_occlusion_and_annotated_screenshot`` /
  ``test_accessibility_flags_unlabeled_control``; all passed on re-run.
* Run 47735169529: ``Qt . pyside6 . py3.12 . ubuntu`` failed three attempts in a row on
  ``test_spatial_neighbors_relative_layout``, ``test_accessibility_flags_unlabeled_control``,
  ``test_covered_item_is_not_actionable`` (a different test each time) and passed on the fourth.
* Run 47737865253: ``Qt . pyside6 . py3.13 . ubuntu`` failed
  ``test_qml_core.py::test_spatial_neighbors_relative_layout``; ``Qt . pyqt6 . py3.12 . windows``
  failed ``test_multiprocess.py::test_ambiguous_name_is_an_error_that_lists_candidates``
  ("apps did not register within 120.0s: started 3, registered 2").

* Run 47739003639: ``Qt . pyside6 . py3.12 . ubuntu`` failed ``test_accessibility_audits_qml``
  with ``'QMetaObject' object has no attribute 'isVisible'`` (a stale PySide wrapper).

* Run 47869685001 (release 0.19.0, commit 4acfc04): ``Qt . pyside6 . py3.10 . ubuntu`` failed
  ``test_qml_input.py::test_invisible_item_is_not_actionable`` in ``Scene.ref`` (``findChild``
  returned ``None`` for ``invisible``, an item that is in the fixture); the same commit passed on
  other runs and on re-run. ``test_auto_wait_times_out_on_invisible_item`` does the same lookup.

* PRs #73, #81 and #84 (Windows ``Qt . pyside6 . py3.12``): ``test_multiprocess.py`` failed with
  ``apps did not register within 120.0s: started {3 pids}, registered {2 pids}`` in the shared
  ``fleet`` fixture (``test_routes_by_window_title[1]`` each time); it passed on re-run. The
  fixture now skips instead of failing on Windows (``SLOW_APP_REGISTRATION_ON_WINDOWS``).
* PRs #74 and #81 (Linux ``Qt . pyside6 . py3.10`` and ``py3.12``): the pytest process itself
  died with a segmentation fault just after ``test_batch.py`` started (the tests before it are
  the QML background matrix); it passed on re-run. A crash cannot be skipped from inside a test,
  and it may be a real stale-wrapper fault in a test that ran earlier, so nothing is marked.
* PR #78 (macOS ``Qt . pyside6 . py3.12``):
  ``test_qml_core.py::test_active_popup_reports_qml_popup`` segfaulted once;
  it passed on re-run. Not marked, for the same reason.

* PR #135 and #140 (Windows ``Qt . pyqt6 . py3.12`` and ``Qt . pyside6 . py3.12``), reruns
  included: ``test_multiprocess.py::test_every_app_is_listed_with_its_pid_and_title`` listed
  only the Blender and Houdini instances left on the runner and not the test's own apps, and
  ``test_client.py::test_async_client_drives_the_same_app`` raised "No running instance matches
  'client-test-app-async-...'". Both depend on instance discovery finding a just-launched app;
  the same code passed on #134, #137 and #138. Skipped on Windows only
  (``WINDOWS_INSTANCE_DISCOVERY``).

The QML failures are all a first ``find`` that returns no widgets right after the window shows;
the cause is not understood yet. Remove the markers once it is fixed.
"""

from __future__ import annotations

import sys

import pytest

QML_FIND_RACE = pytest.mark.skip(
    reason="flaky on CI: first QML find returns nothing; passes on re-run (see tests/flaky.py)"
)
SLOW_APP_REGISTRATION = pytest.mark.skip(
    reason="flaky on CI: launched apps sometimes miss the 120s registration window "
    "(see tests/flaky.py)"
)
SLOW_APP_REGISTRATION_ON_WINDOWS = (
    "flaky on Windows CI: launched apps sometimes miss the registration window (see tests/flaky.py)"
)
QML_STALE_WRAPPER = pytest.mark.skip(
    reason="flaky on CI: PySide returns a stale QMetaObject wrapper for a QML item "
    "(see tests/flaky.py)"
)
WINDOWS_INSTANCE_DISCOVERY = pytest.mark.skipif(
    sys.platform == "win32",
    reason="flaky on Windows CI: instance discovery misses a just-launched app "
    "(see tests/flaky.py)",
)
