"""Thread affinity inspector — detects QObjects/QWidgets on wrong threads."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from qtpy_mcp.json_types import JsonObject
from qtpy_mcp.probe._qt import QtCore, QtWidgets, optional, running_app, top_level_widgets
from qtpy_mcp.reply_types import ThreadCheckReply, ThreadInfo, ThreadWarning

logger = logging.getLogger(__name__)


_QObject = QtCore.QObject
_QThread = QtCore.QThread
_QApplication = QtWidgets.QApplication
_QWidget = QtWidgets.QWidget


@dataclass
class _ThreadInfo:
    """What the inspector learned about one thread."""

    name: str
    id: int
    object_count: int = 0
    widget_count: int = 0


class ThreadInspector:
    """Walks the QObject tree and reports thread affinity information."""

    def thread_check(self) -> ThreadCheckReply:
        """Report the application's threads and objects used from the wrong one."""
        app = running_app()

        if app is None:
            return {
                "gui_thread": None,
                "threads": [],
                "warnings": [],
                "qthreads": [],
            }

        gui_thread = app.thread()

        # Collect all QObjects by walking top-level widgets + app children
        all_objects: list[_QObject] = []

        for widget in top_level_widgets(app):
            self._collect_objects(widget, all_objects)

        for child in app.children():
            self._collect_objects(child, all_objects)

        # Group by thread (use Python id of QThread object as key)
        thread_map: dict[int, _ThreadInfo] = {}
        warnings: list[ThreadWarning] = []
        qthreads: list[JsonObject] = []

        for obj in all_objects:
            try:
                # The stubs say thread() is never None; a thread-less QObject returns None.
                obj_thread = optional(obj.thread())

                if obj_thread is None:
                    continue

                tid = id(obj_thread)
            except RuntimeError:
                continue  # C++ object deleted

            if tid not in thread_map:
                is_gui = obj_thread is gui_thread
                thread_name = obj_thread.objectName() or ("main" if is_gui else f"thread-{tid}")
                thread_map[tid] = _ThreadInfo(name=thread_name, id=tid)

            thread_map[tid].object_count += 1

            if isinstance(obj, _QWidget):
                thread_map[tid].widget_count += 1

                # Flag widgets on non-GUI threads
                if obj_thread is not gui_thread:
                    try:
                        warnings.append(
                            {
                                "class": type(obj).__name__,
                                "object_name": obj.objectName(),
                                "thread_name": thread_map[tid].name,
                            }
                        )
                    except RuntimeError:
                        continue

            # Track QThread instances
            if isinstance(obj, _QThread):
                try:
                    qthreads.append(
                        {
                            "object_name": obj.objectName(),
                            "running": obj.isRunning(),
                            "finished": obj.isFinished(),
                        }
                    )
                except RuntimeError:
                    continue

        threads_out: list[ThreadInfo] = [
            {
                "name": t.name,
                "id": t.id,
                "object_count": t.object_count,
                "widget_count": t.widget_count,
            }
            for t in thread_map.values()
        ]

        return {
            "gui_thread": gui_thread.objectName() or "main",
            "threads": threads_out,
            "warnings": warnings,
            "qthreads": qthreads,
        }

    def _collect_objects(self, obj: _QObject, result: list[_QObject]) -> None:
        """Collect ``obj`` and every descendant (iterative: trees may be thousands deep)."""
        pending = [obj]

        while pending:
            current = pending.pop()
            result.append(current)
            children = _children_of(current)
            pending.extend(reversed(children))


def _children_of(obj: QtCore.QObject) -> list[QtCore.QObject]:
    """``obj.children()``, or nothing when the C++ object was deleted meanwhile."""
    try:
        return list(obj.children())
    except RuntimeError:
        logger.debug(
            "thread check: '%s' was deleted while listing its children", type(obj).__name__
        )

        return []
