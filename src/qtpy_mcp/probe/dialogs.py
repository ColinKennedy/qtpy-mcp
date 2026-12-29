"""Standard dialogs: detect, fill, accept, reject (message, file, colour, font, input)."""

from __future__ import annotations

from qtpy_mcp.json_types import to_qt_float, to_qt_int
from qtpy_mcp.probe import _quick_input, _quick_widgets
from qtpy_mcp.probe._qt import QtGui, QtWidgets, active_modal_widget, optional, top_level_widgets
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.reply_types import (
    DialogInfo,
    PopupClickReply,
    PopupInfo,
)

_QApplication = QtWidgets.QApplication
_QDialog = QtWidgets.QDialog
_QMessageBox = QtWidgets.QMessageBox
_QFileDialog = QtWidgets.QFileDialog
_QColorDialog = QtWidgets.QColorDialog
_QFontDialog = QtWidgets.QFontDialog
_QInputDialog = QtWidgets.QInputDialog
_QColor = QtGui.QColor
_QFont = QtGui.QFont


class DialogActions:
    """Drive modal and modeless ``QDialog`` windows."""

    def __init__(self, registry: RefRegistry) -> None:
        """Resolve refs through the given registry."""
        self._registry = registry
        self._quick = _quick_input.QuickInput(registry)

    def dialog(
        self,
        action: str = "detect",
        ref: str | None = None,
        button: str | None = None,
        path: str | list[str] | None = None,
        color: str | None = None,
        font_family: str | None = None,
        font_size: float | None = None,
        value: object = None,
    ) -> DialogInfo | PopupInfo | PopupClickReply:
        """Detect, fill, accept or reject a standard dialog.

        Without ``ref`` the active modal (or top-most visible) dialog is used.
        ``fill`` takes ``path`` (file), ``color`` (``#rrggbb``), ``font_family`` /
        ``font_size`` or ``value`` (input dialogs). ``accept`` accepts the same fields
        and applies them first; for message boxes ``button`` clicks the button with that
        text (``Yes``, ``Discard``...). ``reject`` cancels.
        """
        if self._wants_quick(ref):
            return _quick_widgets.popup_action(
                self._quick, self._registry, action, ref, button, value
            )

        dialog = self._resolve(ref)

        if action == "detect":
            return self._describe(dialog)

        if action in ("fill", "accept"):
            self._fill(dialog, path, color, font_family, font_size, value)

        if action == "fill":
            return self._describe(dialog)

        if action == "accept":
            return self._accept(dialog, button)

        if action == "reject":
            dialog.reject()
            _QApplication.processEvents()

            return {"ok": True, "kind": _kind(dialog), "visible": dialog.isVisible()}

        raise ValueError(f"Unknown action {action!r} (detect, fill, accept, reject)")

    # ---------------------------------------------------------------- resolve

    def _wants_quick(self, ref: str | None) -> bool:
        """QML Popup/Dialog/Menu refs, or no ref while only a QML popup is open."""
        # An empty string is a value of its own here, not the same as None.
        if ref is not None:  # colint: ignore[API-006]
            return _quick_widgets.is_popup(self._registry.resolve(ref))

        app = _QApplication.instance()
        widget_dialog = isinstance(active_modal_widget(app), _QDialog) or any(
            isinstance(w, _QDialog) and w.isVisible() for w in top_level_widgets(app)
        )

        return not widget_dialog and _quick_widgets.has_open_popup()

    def _require_dialog(self, ref: str) -> QtWidgets.QDialog:
        """Resolve a ref that must name a dialog."""
        obj = self._registry.resolve_or_raise(ref)

        if not isinstance(obj, _QDialog):
            raise ValueError(f"Ref {ref} ({type(obj).__name__}) is not a dialog")

        return obj

    def _resolve(self, ref: str | None) -> _QDialog:
        # An empty string is a value of its own here, not the same as None.
        if ref is not None:  # colint: ignore[API-006]
            return self._require_dialog(ref)

        app = _QApplication.instance()

        if app is None:
            raise ValueError("No QApplication running")

        modal = active_modal_widget(app)

        if isinstance(modal, _QDialog):
            return modal

        visible = _visible_dialogs(app)

        return visible[-1]

    # --------------------------------------------------------------- describe

    def _describe(self, dialog: _QDialog) -> DialogInfo:
        kind = _kind(dialog)
        info: DialogInfo = {
            "kind": kind,
            "ref": self._registry.register(dialog),
            "class": type(dialog).__name__,
            "title": dialog.windowTitle(),
            "modal": dialog.isModal(),
            "visible": dialog.isVisible(),
        }

        if isinstance(dialog, _QMessageBox):
            info["text"] = dialog.text()
            info["informative_text"] = dialog.informativeText()
            info["detailed_text"] = dialog.detailedText()
            info["buttons"] = [_clean(b.text()) for b in dialog.buttons()]
        elif isinstance(dialog, _QFileDialog):
            info["directory"] = dialog.directory().absolutePath()
            info["selected"] = [str(p) for p in dialog.selectedFiles()]
            info["name_filters"] = [str(f) for f in dialog.nameFilters()]
        elif isinstance(dialog, _QColorDialog):
            info["color"] = dialog.currentColor().name()
        elif isinstance(dialog, _QFontDialog):
            font = dialog.currentFont()
            info["font_family"] = font.family()
            info["font_size"] = font.pointSizeF()
        elif isinstance(dialog, _QInputDialog):
            info["label"] = dialog.labelText()
            info["value"] = self._input_value(dialog)
        else:
            info["buttons"] = [
                _clean(b.text()) for b in dialog.findChildren(QtWidgets.QPushButton) if b.text()
            ]

        return info

    @staticmethod
    def _input_value(dialog: _QInputDialog) -> int | float | str:
        mode = dialog.inputMode()

        if mode == _QInputDialog.InputMode.IntInput:
            return dialog.intValue()

        if mode == _QInputDialog.InputMode.DoubleInput:
            return dialog.doubleValue()

        return dialog.textValue()

    # ------------------------------------------------------------------- fill

    def _fill(
        self,
        dialog: _QDialog,
        path: str | list[str] | None,
        color: str | None,
        font_family: str | None,
        font_size: float | None,
        value: object,
    ) -> None:
        _fill_path(dialog, path)

        # An empty string is a value of its own here, not the same as None.
        if color is not None:  # colint: ignore[API-006]
            if not isinstance(dialog, _QColorDialog):
                raise ValueError("color only applies to colour dialogs")

            qcolor = _require_color(color)

            dialog.setCurrentColor(qcolor)

        # Zero, False and empty values differ from None here.
        if font_family is not None or font_size is not None:  # colint: ignore[API-006]
            if not isinstance(dialog, _QFontDialog):
                raise ValueError("font_family/font_size only apply to font dialogs")

            font = _QFont(dialog.currentFont())

            # An empty string is a value of its own here, not the same as None.
            if font_family is not None:  # colint: ignore[API-006]
                font.setFamily(font_family)

            # Zero is a valid value here, not the same as None.
            if font_size is not None:  # colint: ignore[API-006]
                font.setPointSizeF(float(font_size))

            dialog.setCurrentFont(font)

        _fill_value(dialog, value)

        _QApplication.processEvents()

    # ----------------------------------------------------------------- accept

    def _accept(self, dialog: _QDialog, button: str | None) -> PopupClickReply:
        kind = _kind(dialog)
        clicked: str | None = None

        # An empty string is a value of its own here, not the same as None.
        if button is not None:  # colint: ignore[API-006]
            clicked = _find_button(button, dialog)
        else:
            dialog.accept()

        _QApplication.processEvents()
        result: PopupClickReply = {
            "ok": True,
            "kind": kind,
            "clicked": clicked,
            "visible": dialog.isVisible(),
            "result": int(dialog.result()),
        }

        if isinstance(dialog, _QFileDialog):
            result["selected"] = [str(p) for p in dialog.selectedFiles()]
        elif isinstance(dialog, _QColorDialog):
            result["color"] = dialog.currentColor().name()

        return result


def _kind(dialog: object) -> str:
    for name, cls in (
        ("message", _QMessageBox),
        ("file", _QFileDialog),
        ("color", _QColorDialog),
        ("font", _QFontDialog),
        ("input", _QInputDialog),
    ):
        if isinstance(dialog, cls):
            return name

    return "dialog"


def _clean(text: str) -> str:
    return text.replace("&", "").strip()


def _visible_dialogs(app: QtWidgets.QApplication) -> list[QtWidgets.QDialog]:
    """Return the open dialogs, rejecting when there are none."""
    visible = [w for w in top_level_widgets(app) if isinstance(w, _QDialog) and w.isVisible()]

    if not visible:
        raise ValueError("No dialog is open")

    return visible


def _fill_path(dialog: QtWidgets.QDialog, path: str | list[str] | None) -> None:
    """Select the given path or paths in a file dialog."""
    # An empty string is a value of its own here, not the same as None.
    if path is not None:  # colint: ignore[API-006]
        if not isinstance(dialog, _QFileDialog):
            raise ValueError("path only applies to file dialogs")

        paths = [path] if isinstance(path, str) else list(path)
        dialog.selectFile(paths[0])
        # selectFile ignores files the (asynchronous) model has not listed yet, so
        # type the name too, which is what accept() reads.
        # The stubs say findChild() never returns None; it does when nothing matches.
        edit = optional(dialog.findChild(QtWidgets.QLineEdit, "fileNameEdit"))

        if edit is None:
            edit = optional(dialog.findChild(QtWidgets.QLineEdit))

        if edit is not None:
            edit.setText(paths[0] if len(paths) == 1 else " ".join(f'"{p}"' for p in paths))


def _require_color(color: str) -> QtGui.QColor:
    """Parse a color name, rejecting an invalid one."""
    qcolor = _QColor(color)

    if not qcolor.isValid():
        raise ValueError(f"Invalid colour {color!r}")

    return qcolor


def _fill_value(dialog: QtWidgets.QDialog, value: object) -> None:
    """Set the value of an input dialog."""
    if value is not None:
        if not isinstance(dialog, _QInputDialog):
            raise ValueError("value only applies to input dialogs")

        mode = dialog.inputMode()

        if mode == _QInputDialog.InputMode.IntInput:
            dialog.setIntValue(to_qt_int(value))
        elif mode == _QInputDialog.InputMode.DoubleInput:
            dialog.setDoubleValue(to_qt_float(value))
        else:
            dialog.setTextValue(str(value))


def _find_button(button: str, dialog: QtWidgets.QDialog) -> str:
    """Find a dialog button by its label."""
    candidates = dialog.buttons() if isinstance(dialog, _QMessageBox) else []

    if not candidates:
        candidates = dialog.findChildren(QtWidgets.QAbstractButton)

    wanted = _clean(button).casefold()
    match = next((b for b in candidates if _clean(b.text()).casefold() == wanted), None)

    if match is None:
        names = [_clean(b.text()) for b in candidates]

        raise ValueError(f"No button {button!r}. Buttons: {names}")

    match.click()

    return _clean(match.text())
