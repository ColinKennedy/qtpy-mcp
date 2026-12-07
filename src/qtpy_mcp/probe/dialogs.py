"""Standard dialogs: detect, fill, accept, reject (message, file, colour, font, input)."""

from __future__ import annotations

from qtpy_mcp.json_types import to_float, to_int
from qtpy_mcp.probe import _quick_input, _quick_widgets
from qtpy_mcp.probe._qt import QtGui, QtWidgets, active_modal_widget, optional, top_level_widgets
from qtpy_mcp.probe.ref_registry import RefRegistry
from qtpy_mcp.reply_types import (
    DialogInfo,
    PopupClickReply,
    PopupInfo,
)

QApplication = QtWidgets.QApplication
QDialog = QtWidgets.QDialog
QMessageBox = QtWidgets.QMessageBox
QFileDialog = QtWidgets.QFileDialog
QColorDialog = QtWidgets.QColorDialog
QFontDialog = QtWidgets.QFontDialog
QInputDialog = QtWidgets.QInputDialog
QColor = QtGui.QColor
QFont = QtGui.QFont


def _kind(dialog: object) -> str:
    for name, cls in (
        ("message", QMessageBox),
        ("file", QFileDialog),
        ("color", QColorDialog),
        ("font", QFontDialog),
        ("input", QInputDialog),
    ):
        if isinstance(dialog, cls):
            return name
    return "dialog"


def _clean(text: str) -> str:
    return text.replace("&", "").strip()


class DialogActions:
    """Drive modal and modeless ``QDialog`` windows."""

    def __init__(self, registry: RefRegistry) -> None:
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
            QApplication.processEvents()
            return {"ok": True, "kind": _kind(dialog), "visible": dialog.isVisible()}
        raise ValueError(f"Unknown action {action!r} (detect, fill, accept, reject)")

    # ---------------------------------------------------------------- resolve

    def _wants_quick(self, ref: str | None) -> bool:
        """QML Popup/Dialog/Menu refs, or no ref while only a QML popup is open."""
        if ref is not None:
            return _quick_widgets.is_popup(self._registry.resolve(ref))
        app = QApplication.instance()
        widget_dialog = isinstance(active_modal_widget(app), QDialog) or any(
            isinstance(w, QDialog) and w.isVisible() for w in top_level_widgets(app)
        )
        return not widget_dialog and _quick_widgets.has_open_popup()

    def _resolve(self, ref: str | None) -> QDialog:
        if ref is not None:
            obj = self._registry.resolve_or_raise(ref)
            if not isinstance(obj, QDialog):
                raise ValueError(f"Ref {ref} ({type(obj).__name__}) is not a dialog")
            return obj
        app = QApplication.instance()
        if app is None:
            raise ValueError("No QApplication running")
        modal = active_modal_widget(app)
        if isinstance(modal, QDialog):
            return modal
        visible = [w for w in top_level_widgets(app) if isinstance(w, QDialog) and w.isVisible()]
        if not visible:
            raise ValueError("No dialog is open")
        return visible[-1]

    # --------------------------------------------------------------- describe

    def _describe(self, dialog: QDialog) -> DialogInfo:
        kind = _kind(dialog)
        info: DialogInfo = {
            "kind": kind,
            "ref": self._registry.register(dialog),
            "class": type(dialog).__name__,
            "title": dialog.windowTitle(),
            "modal": dialog.isModal(),
            "visible": dialog.isVisible(),
        }
        if isinstance(dialog, QMessageBox):
            info["text"] = dialog.text()
            info["informative_text"] = dialog.informativeText()
            info["detailed_text"] = dialog.detailedText()
            info["buttons"] = [_clean(b.text()) for b in dialog.buttons()]
        elif isinstance(dialog, QFileDialog):
            info["directory"] = dialog.directory().absolutePath()
            info["selected"] = [str(p) for p in dialog.selectedFiles()]
            info["name_filters"] = [str(f) for f in dialog.nameFilters()]
        elif isinstance(dialog, QColorDialog):
            info["color"] = dialog.currentColor().name()
        elif isinstance(dialog, QFontDialog):
            font = dialog.currentFont()
            info["font_family"] = font.family()
            info["font_size"] = font.pointSizeF()
        elif isinstance(dialog, QInputDialog):
            info["label"] = dialog.labelText()
            info["value"] = self._input_value(dialog)
        else:
            info["buttons"] = [
                _clean(b.text()) for b in dialog.findChildren(QtWidgets.QPushButton) if b.text()
            ]
        return info

    @staticmethod
    def _input_value(dialog: QInputDialog) -> int | float | str:
        mode = dialog.inputMode()
        if mode == QInputDialog.InputMode.IntInput:
            return dialog.intValue()
        if mode == QInputDialog.InputMode.DoubleInput:
            return dialog.doubleValue()
        return dialog.textValue()

    # ------------------------------------------------------------------- fill

    def _fill(
        self,
        dialog: QDialog,
        path: str | list[str] | None,
        color: str | None,
        font_family: str | None,
        font_size: float | None,
        value: object,
    ) -> None:
        if path is not None:
            if not isinstance(dialog, QFileDialog):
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
        if color is not None:
            if not isinstance(dialog, QColorDialog):
                raise ValueError("color only applies to colour dialogs")
            qcolor = QColor(color)
            if not qcolor.isValid():
                raise ValueError(f"Invalid colour {color!r}")
            dialog.setCurrentColor(qcolor)
        if font_family is not None or font_size is not None:
            if not isinstance(dialog, QFontDialog):
                raise ValueError("font_family/font_size only apply to font dialogs")
            font = QFont(dialog.currentFont())
            if font_family is not None:
                font.setFamily(font_family)
            if font_size is not None:
                font.setPointSizeF(float(font_size))
            dialog.setCurrentFont(font)
        if value is not None:
            if not isinstance(dialog, QInputDialog):
                raise ValueError("value only applies to input dialogs")
            mode = dialog.inputMode()
            if mode == QInputDialog.InputMode.IntInput:
                dialog.setIntValue(to_int(value))
            elif mode == QInputDialog.InputMode.DoubleInput:
                dialog.setDoubleValue(to_float(value))
            else:
                dialog.setTextValue(str(value))
        QApplication.processEvents()

    # ----------------------------------------------------------------- accept

    def _accept(self, dialog: QDialog, button: str | None) -> PopupClickReply:
        kind = _kind(dialog)
        clicked: str | None = None
        if button is not None:
            candidates = dialog.buttons() if isinstance(dialog, QMessageBox) else []
            if not candidates:
                candidates = dialog.findChildren(QtWidgets.QAbstractButton)
            wanted = _clean(button).casefold()
            match = next((b for b in candidates if _clean(b.text()).casefold() == wanted), None)
            if match is None:
                names = [_clean(b.text()) for b in candidates]
                raise ValueError(f"No button {button!r}. Buttons: {names}")
            match.click()
            clicked = _clean(match.text())
        else:
            dialog.accept()
        QApplication.processEvents()
        result: PopupClickReply = {
            "ok": True,
            "kind": kind,
            "clicked": clicked,
            "visible": dialog.isVisible(),
            "result": int(dialog.result()),
        }
        if isinstance(dialog, QFileDialog):
            result["selected"] = [str(p) for p in dialog.selectedFiles()]
        elif isinstance(dialog, QColorDialog):
            result["color"] = dialog.currentColor().name()
        return result
