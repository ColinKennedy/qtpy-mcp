"""Application-level control: signals, QSettings, clipboard, animations, stubs.

Everything here changes the *running application's* state, not its widgets' look, so it
is opt-in per call. Stubs patch Qt classes process-wide until ``unstub`` is called.
"""

from __future__ import annotations

import functools
import itertools
import logging
import tempfile
import time
from collections.abc import Callable
from typing import Protocol

from qtpy_mcp.json_types import JSON, JsonList, JsonObject, opt_int
from qtpy_mcp.probe import _quick, _quick_widgets
from qtpy_mcp.probe._json import limit_text
from qtpy_mcp.probe._qt import QT_BINDING, QtCore, QtGui, QtNetwork, QtWidgets, top_level_widgets
from qtpy_mcp.probe._quick_protocols import SignalLike, SignalSpyLike
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.reply_types import (
    AnimationInfo,
    AnimationsReply,
    ClipboardReply,
    EmitSignalReply,
    QuitReply,
    SettingsIsolateReply,
    SettingsReadReply,
    SettingsWriteReply,
    SpyReadReply,
    SpyStartReply,
    StubCallsReply,
    StubDialogsReply,
    StubNetworkReply,
    UnstubReply,
)

logger = logging.getLogger(__name__)


_QObject = QtCore.QObject
_QSettings = QtCore.QSettings

_SPY_MAX_EVENTS = 500
_NETWORK_VERBS = ("get", "post", "put", "deleteResource", "head", "sendCustomRequest")
_DIALOG_METHODS = {
    "open": "getOpenFileName",
    "open_many": "getOpenFileNames",
    "save": "getSaveFileName",
    "directory": "getExistingDirectory",
}


class _SpyLike(Protocol):
    """What ``spy_read`` and ``spy_stop`` need from either kind of signal spy."""

    name: str
    events: list[JsonObject]
    dropped: int

    def sync(self) -> None: ...

    def stop(self) -> None: ...


class _QmlSpy:
    """Signal spy for QML objects, whose signals are not Python attributes (QSignalSpy)."""

    def __init__(self, obj: QtCore.QObject, name: str) -> None:
        self.obj = obj
        self.name = name
        self.events: list[JsonObject] = []
        self.dropped = 0
        self._spy: SignalSpyLike | None = _quick_widgets.signal_spy(obj, name)
        self._seen = 0

    def sync(self) -> None:
        spy = self._spy

        if spy is None:
            return

        while self._seen < spy.count():
            args = spy.at(self._seen)
            self._seen += 1

            if len(self.events) >= _SPY_MAX_EVENTS:
                self.events.pop(0)
                self.dropped += 1

            self.events.append({"time": time.time(), "args": [_plain(a) for a in args]})

    def stop(self) -> None:
        self._spy = None


class _FakeReplyFactory:
    """Builds QNetworkReply objects with canned content (created lazily: needs QtNetwork)."""

    def __init__(self) -> None:
        reply_base = QtNetwork.QNetworkReply

        class FakeReply(reply_base):  # type: ignore[misc, valid-type]
            def __init__(
                self, parent: QtCore.QObject, url: QtCore.QUrl, status: int, body: bytes
            ) -> None:
                super().__init__(parent)
                self._body = body
                self._pos = 0
                self.setUrl(url)
                self.setOpenMode(QtCore.QIODevice.OpenModeFlag.ReadOnly)
                attr = QtNetwork.QNetworkRequest.Attribute.HttpStatusCodeAttribute
                self.setAttribute(attr, status)

                if status >= 400:
                    self.setError(
                        QtNetwork.QNetworkReply.NetworkError.UnknownContentError, "stubbed error"
                    )

            def abort(self) -> None:
                pass

            def bytesAvailable(self) -> int:
                return len(self._body) - self._pos + int(super().bytesAvailable())

            def isSequential(self) -> bool:
                return True

            def readData(self, maxlen: int) -> bytes:
                chunk = self._body[self._pos : self._pos + maxlen]
                self._pos += len(chunk)

                return chunk

        self.cls = FakeReply


class AppControl:
    """Signals, spies, settings, clipboard, animation time, dialog and network stubs."""

    def __init__(self, registry: RefRegistry) -> None:
        """Resolve refs through the given registry and start with no stubs or spies."""
        self._registry = registry
        self._spies: dict[str, _SpyLike] = {}
        self._spy_ids = itertools.count(1)
        self._originals: dict[tuple[type, str], object] = {}
        self._dialog_calls: list[JsonObject] = []
        self._network_calls: list[JsonObject] = []
        self._network_rules: list[JsonObject] = []
        self._reply_factory: _FakeReplyFactory | None = None

    # -- lifecycle -------------------------------------------------------------------

    def app_quit(self) -> QuitReply:
        """Ask the application to exit: close every window, then ``QApplication.quit()``.

        Deferred to the next event-loop turn so this call can still answer. A window that
        refuses to close (e.g. an unsaved-changes prompt) keeps the app alive.
        """
        app = QtWidgets.QApplication.instance()

        if app is None:
            raise ValueError("No QApplication is running")

        def shut_down() -> None:
            for window in top_level_widgets(app):
                if not _close_window(window):
                    logger.debug("app_quit: '%s' vetoed the close; shutdown stopped", window)

                    return

            for qwindow in QtGui.QGuiApplication.topLevelWindows():
                if not qwindow.isVisible():
                    # Already closed with its widget; Qt 5 would deliver a second close event.
                    continue

                if not _close_window(qwindow):
                    logger.debug("app_quit: '%s' vetoed the close; shutdown stopped", qwindow)

                    return

            QtWidgets.QApplication.quit()

        QtCore.QTimer.singleShot(0, shut_down)
        open_windows = len(top_level_widgets(app)) + sum(
            1 for window in _quick.quick_windows() if window.isVisible()
        )

        return {"quitting": True, "windows": open_windows}

    # -- signals --------------------------------------------------------------------

    def _qobject(self, ref: str) -> QtCore.QObject:
        obj = self._registry.resolve_or_raise(ref)

        if not isinstance(obj, _QObject):
            raise ValueError(f"Ref {ref} ({type(obj).__name__}) is not a QObject")

        return obj

    def emit_signal(self, ref: str, signal: str, args: JsonList | None = None) -> EmitSignalReply:
        """Emit ``signal`` (a name such as ``clicked``; no parentheses needed) with ``args``."""
        obj = self._qobject(ref)
        name = _signal_name(signal)
        sig = _signal_of(obj, name)

        if sig is None and _quick.is_quick(obj):
            # QML signals are not Python attributes: emit by calling the signal in QML.
            _quick_widgets.emit_qml_signal(obj, name, args or [])

            return {"emitted": name, "args": _plain(args or []), "qml": True}

        if sig is None:
            raise ValueError(f"{type(obj).__name__} has no signal {name!r}")

        sig.emit(*(args or []))

        return {"emitted": name, "args": _plain(args or [])}

    def spy_start(self, ref: str, signal: str) -> SpyStartReply:
        """Start recording emissions of an object's signal."""
        obj = self._qobject(ref)
        name = _signal_name(signal)
        sig = _signal_of(obj, name)
        spy_id = f"spy{next(self._spy_ids)}"

        if sig is None and _quick.is_quick(obj):
            if QT_BINDING == "PySide6":
                method = _quick_widgets.signal_method(obj, name)
                signature = bytes(method.methodSignature()).decode()
                self._spies[spy_id] = _spy_factory()(obj, name, signature)
            else:
                self._spies[spy_id] = _QmlSpy(obj, name)

            return {"spy_id": spy_id, "signal": name, "qml": True}

        if sig is None:
            raise ValueError(f"{type(obj).__name__} has no signal {name!r}")

        self._spies[spy_id] = _spy_factory()(obj, name, None)

        return {"spy_id": spy_id, "signal": name}

    def spy_read(self, spy_id: str, clear: bool = False) -> SpyReadReply:
        """Return the emissions a spy has recorded."""
        spy = self._spy(spy_id)
        spy.sync()
        events = list(spy.events)

        if clear:
            spy.events.clear()

        return {
            "spy_id": spy_id,
            "signal": spy.name,
            "count": len(events),
            "events": events,
            "dropped": spy.dropped,
        }

    def spy_stop(self, spy_id: str) -> SpyReadReply:
        """Disconnect a spy and return its recorded emissions."""
        spy = self._spy(spy_id)
        result = self.spy_read(spy_id)
        spy.stop()
        del self._spies[spy_id]

        return result

    def stop_spies(self) -> None:
        """Disconnect every observer before the probe leaves the running application."""
        for spy in self._spies.values():
            spy.stop()

        self._spies.clear()

    def _spy(self, spy_id: str) -> _SpyLike:
        spy = self._spies.get(spy_id)

        if spy is None:
            raise ValueError(f"Unknown spy {spy_id!r}; active: {sorted(self._spies)}")

        return spy

    # -- QSettings ------------------------------------------------------------------

    def settings_isolate(self, directory: str | None = None) -> SettingsIsolateReply:
        """Redirect the default ``QSettings`` (INI format) into a scratch directory.

        Only ``QSettings`` objects created *after* this call are affected; ones the
        application already holds keep writing to the real location.
        """
        target = directory or tempfile.mkdtemp(prefix="qtpy-mcp-settings-")
        _QSettings.setDefaultFormat(_QSettings.Format.IniFormat)

        for scope in (_QSettings.Scope.UserScope, _QSettings.Scope.SystemScope):
            _QSettings.setPath(_QSettings.Format.IniFormat, scope, target)

        return {"directory": target}

    def _settings(self, file: str | None) -> QtCore.QSettings:
        if file:
            return _QSettings(file, _QSettings.Format.IniFormat)

        return _QSettings()

    def settings_read(self, key: str | None = None, file: str | None = None) -> SettingsReadReply:
        """Read one key, or all keys when ``key`` is omitted."""
        s = self._settings(file)

        # An empty string is a value of its own here, not the same as None.
        if key is not None:  # colint: ignore[API-006]
            return {"key": key, "exists": bool(s.contains(key)), "value": _plain(s.value(key))}

        return {"file": s.fileName(), "values": {k: _plain(s.value(k)) for k in s.allKeys()}}

    def settings_write(
        self, key: str, value: object, file: str | None = None
    ) -> SettingsWriteReply:
        """Write one value to the settings and sync them."""
        s = self._settings(file)
        s.setValue(key, value)
        s.sync()

        return {"key": key, "value": _plain(s.value(key)), "file": s.fileName()}

    # -- clipboard ------------------------------------------------------------------

    def clipboard(self, text: str | None = None) -> ClipboardReply:
        """Set the clipboard text when ``text`` is given; always return what it holds."""
        cb = QtWidgets.QApplication.clipboard()

        # An empty string is a value of its own here, not the same as None.
        if text is not None:  # colint: ignore[API-006]
            cb.setText(text)

        return _clipboard_reply(cb)

    # -- animations (best-effort fake time) -----------------------------------------

    def animations(self, action: str = "list", ms: int = 0) -> AnimationsReply:
        """List or fast-forward ``QAbstractAnimation`` objects.

        Qt has no public global clock, so this is *not* a fake clock: ``advance`` moves each
        animation's own current time forward by ``ms`` and ``finish`` jumps it to its end.
        QTimer, QElapsedTimer and animations driven by other means are untouched.
        """
        if action not in ("list", "advance", "finish"):
            raise ValueError("action must be list, advance or finish")

        found = _find_animations()

        out: list[AnimationInfo] = (
            _quick_widgets.animations(action, ms) if _quick.quick_module() is not None else []
        )

        for anim in found:
            total = int(anim.totalDuration())

            if action != "list" and total >= 0:
                if action == "finish":
                    target = total
                else:
                    target = min(int(anim.currentTime()) + int(ms), total)

                anim.setCurrentTime(target)

            out.append(
                {
                    "class": type(anim).__name__,
                    "object_name": anim.objectName(),
                    "state": str(anim.state()).rsplit(".", 1)[-1],
                    "current_ms": int(anim.currentTime()),
                    "total_ms": total,
                }
            )

        return {"action": action, "count": len(out), "animations": out}  # incl. QML animations

    # -- stubs ----------------------------------------------------------------------

    def _patch(self, owner: type, name: str, replacement: object) -> None:
        if name in owner.__dict__:
            original = owner.__dict__[name]
        elif hasattr(owner, name):
            original = getattr(owner, name)
        else:
            raise ValueError(f"{owner.__name__} has no {name!r} to stub")

        self._originals.setdefault((owner, name), original)
        setattr(owner, name, replacement)

    def stub_file_dialogs(
        self,
        open: str | list[str] | None = None,  # noqa: A002
        save: str | None = None,
        directory: str | None = None,
        cancel: bool = False,
    ) -> StubDialogsReply:
        """Make the static ``QFileDialog`` pickers return canned paths (or cancel)."""
        dlg = QtWidgets.QFileDialog
        open_list = [open] if isinstance(open, str) else list(open or [])
        canned: JsonObject = {
            "open": ("" if cancel or not open_list else open_list[0], ""),
            "open_many": ([] if cancel else open_list, ""),
            "save": ("" if cancel or save is None else save, ""),
            "directory": "" if cancel or directory is None else directory,
        }

        for kind, method in _DIALOG_METHODS.items():

            def stub(
                *args: object, _kind: str = kind, _result: JSON = canned[kind], **kw: object
            ) -> JSON:
                self._dialog_calls.append(
                    {"kind": _kind, "args": _plain(args[1:]), "kwargs": _plain(kw)}
                )

                return _result

            self._patch(dlg, method, staticmethod(stub))

        return {"stubbed": sorted(_DIALOG_METHODS.values()), "canceling": cancel}

    def stub_network(self, rules: list[JsonObject] | None = None) -> StubNetworkReply:
        """Answer ``QNetworkAccessManager`` requests with canned replies.

        Each rule: ``{"url_contains": str, "status": 200, "body": str}``; the first match
        wins, no match gives 404. Only the manager's public verbs (get, post, put,
        deleteResource, head, sendCustomRequest) are intercepted, not requests Qt makes
        internally.
        """
        self._network_rules = list(rules or [])

        if self._reply_factory is None:
            self._reply_factory = _FakeReplyFactory()

        mgr_cls = QtNetwork.QNetworkAccessManager

        for verb in _NETWORK_VERBS:

            def stub(
                mgr: QtNetwork.QNetworkAccessManager,
                request: QtNetwork.QNetworkRequest,
                *args: object,
                _verb: str = verb,
            ) -> QtNetwork.QNetworkReply:
                return self._fake_reply(mgr, _verb, request, args)

            self._patch(mgr_cls, verb, stub)

        return {"rules": len(self._network_rules)}

    def _fake_reply(
        self,
        mgr: QtNetwork.QNetworkAccessManager,
        verb: str,
        request: QtNetwork.QNetworkRequest,
        args: tuple[object, ...],
    ) -> QtNetwork.QNetworkReply:
        url = request.url()
        text = url.toString()
        status, body = 404, b""

        for rule in self._network_rules:
            if str(rule.get("url_contains", "")) in text:
                status = opt_int(rule, "status") or 200
                body = str(rule.get("body", "")).encode()

                break

        payload = args[0] if args else None

        if isinstance(payload, QtCore.QByteArray):
            payload = bytes(payload.data())

        self._network_calls.append(
            {
                "verb": verb,
                "url": text,
                "status": status,
                "data": _plain(payload) if isinstance(payload, bytes) else None,
            }
        )

        if self._reply_factory is None:
            raise RuntimeError("expected self._reply_factory is not None")

        reply = self._reply_factory.cls(mgr, url, status, body)

        def finish() -> None:
            reply.setFinished(True)
            reply.readyRead.emit()
            reply.finished.emit()
            mgr.finished.emit(reply)

        QtCore.QTimer.singleShot(0, finish)

        return reply

    def _restore_originals(self) -> None:
        """Put back every replaced attribute."""
        for (owner, name), original in self._originals.items():
            setattr(owner, name, original)

    def unstub(self) -> UnstubReply:
        """Restore every patched Qt method."""
        count = len(self._originals)

        self._restore_originals()

        self._originals.clear()

        return {"restored": count}

    def stub_calls(self, clear: bool = False) -> StubCallsReply:
        """What the application asked the stubs for."""
        result: StubCallsReply = {
            "dialogs": [*self._dialog_calls],
            "network": [*self._network_calls],
        }

        if clear:
            self._dialog_calls.clear()
            self._network_calls.clear()

        return result


def _plain(value: object) -> JSON:
    """Make a signal argument JSON-safe."""
    if value is None or isinstance(value, bool | int | float | str):
        return value

    if isinstance(value, bytes | bytearray):
        return bytes(value).decode("utf-8", "replace")

    if isinstance(value, list | tuple | set):
        return [_plain(v) for v in value]

    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}

    return f"<{type(value).__name__}> {value}"


def _signal_name(signal: str) -> str:
    return signal.split("(", 1)[0].strip()


def _signal_of(obj: object, name: str) -> SignalLike | None:
    """The Python signal ``name`` on ``obj``; ``None`` when there is none (e.g. QML signals)."""
    if not hasattr(obj, name):
        return None

    signal = getattr(obj, name)

    return signal if isinstance(signal, SignalLike) else None


def _close_window(window: QtWidgets.QWidget | QtGui.QWindow) -> bool:
    """Close one top-level widget or window; ``False`` when it vetoed the close.

    A wrapper a host already deleted (Nuke's menus) is skipped and counts as closed.
    """
    try:
        return bool(window.close())
    except RuntimeError as exc:
        logger.debug("app_quit: top-level window already deleted, skipped: '%s'", exc)

        return True


@functools.cache
def _spy_factory() -> Callable[[QtCore.QObject, str, str | None], _SpyLike]:
    """The bounded callback spy class, built on first use.

    A ``QObject`` subclass with a ``Signal`` cannot be declared at import time: the probe is
    imported before (and sometimes without) a usable Qt binding.
    """

    class _Spy(QtCore.QObject):
        _forwarded = QtCore.Signal(object)

        def __init__(self, obj: QtCore.QObject, name: str, signature: str | None) -> None:
            super().__init__()
            self.obj = obj
            self.name = name
            self.events: list[JsonObject] = []
            self.dropped = 0
            self._active = True
            self._forwarded.connect(self._record_args)
            self.slot = self._forward
            self._meta_connection: QtCore.QMetaObject.Connection | None = None

            # An empty string is a value of its own here, not the same as None.
            if signature is not None:  # colint: ignore[API-006]
                # PySide accepts the SIGNAL() signature prefix for meta-object connections.
                connection = QtCore.QObject.connect(obj, f"2{signature}", self.slot)

                if not connection:
                    raise ValueError(f"Could not connect to {type(obj).__name__}.{signature}")

                self._meta_connection = connection

                return

            signal = _signal_of(obj, name)

            if signal is None:
                raise ValueError(f"{type(obj).__name__} has no signal {name!r}")

            signal.connect(self.slot)

        def _forward(self, *args: object) -> None:
            if self._active:
                self._forwarded.emit(args)

        @QtCore.Slot(object)
        def _record_args(self, args: object) -> None:
            if self._active and isinstance(args, tuple):
                self._record(*args)

        def _record(self, *args: object) -> None:
            if len(self.events) >= _SPY_MAX_EVENTS:
                self.events.pop(0)
                self.dropped += 1

            self.events.append({"time": time.time(), "args": [_plain(a) for a in args]})

        def sync(self) -> None:
            return

        def stop(self) -> None:
            self._active = False

            if self._meta_connection is not None:
                if not QtCore.QObject.disconnect(self._meta_connection):
                    logger.debug("QML spy '%s' already disconnected", self.name)

                self.deleteLater()

                return

            try:
                signal = _signal_of(self.obj, self.name)
            except RuntimeError as exc:
                logger.debug("Spy sender '%s' disappeared before cleanup: '%s'", self.name, exc)
                signal = None

            if signal is None:
                self.deleteLater()

                return

            try:
                signal.disconnect(self.slot)
            except (RuntimeError, TypeError) as exc:
                logger.debug(
                    "spy on '%s'.'%s': already disconnected: '%s'",
                    type(self.obj).__name__,
                    self.name,
                    exc,
                )

            self.deleteLater()

    return _Spy


def _limited_text_reply(full_text: str) -> ClipboardReply:
    """Build the reply for clipboard text, noting any cut."""
    text_value, cut = limit_text(full_text)
    reply: ClipboardReply = {"text": text_value}

    if cut:
        reply["length"] = len(full_text)
        reply["truncated"] = True

    return reply


def _clipboard_reply(cb: QtGui.QClipboard) -> ClipboardReply:
    """Report the clipboard text, cut to the reply limit."""
    full_text = cb.text()

    return _limited_text_reply(full_text)


def _find_animations() -> list[QtCore.QAbstractAnimation]:
    """Find every animation owned by the application or its windows."""
    app = QtWidgets.QApplication.instance()
    found: list[QtCore.QAbstractAnimation] = []

    if app is not None:
        roots: list[QtCore.QObject] = [app, *top_level_widgets(app)]

        for root in roots:
            for anim in root.findChildren(QtCore.QAbstractAnimation):
                if not any(anim is seen for seen in found):
                    found.append(anim)

    return found
