"""Environment simulation: font, palette, layout direction, locale and (best-effort) scale.

Everything is applied to the running ``QApplication`` and can be undone with
``reset=True``. DPI cannot be changed live in Qt (``QT_SCALE_FACTOR`` is read at startup),
so ``scale`` multiplies the application font size instead, which makes text-driven layouts
behave as they would on a high-DPI display. Pixel-sized fixed geometry does not scale.
"""

from __future__ import annotations

from dataclasses import dataclass

from qtpy_mcp.probe import _quick
from qtpy_mcp.probe._qt import QtCore, QtGui, QtWidgets, all_widgets, scoped, top_level_widgets
from qtpy_mcp.reply_types import EnvironmentState

QApplication = QtWidgets.QApplication
QWidget = QtWidgets.QWidget
QFont = QtGui.QFont
QPalette = QtGui.QPalette
QColor = QtGui.QColor
QLocale = QtCore.QLocale
Qt = scoped(QtCore.Qt)
ColorRole = scoped(QPalette).ColorRole
ColorGroup = scoped(QPalette).ColorGroup

PALETTES = ("light", "dark")


def _build_palette(kind: str) -> QPalette:
    p = QPalette()
    if kind == "dark":
        window, base, text, button = "#353535", "#232323", "#e6e6e6", "#454545"
        highlight, disabled = "#2a82da", "#7f7f7f"
    else:
        window, base, text, button = "#f0f0f0", "#ffffff", "#000000", "#e8e8e8"
        highlight, disabled = "#308cc6", "#a0a0a0"
    for role, colour in (
        (ColorRole.Window, window),
        (ColorRole.WindowText, text),
        (ColorRole.Base, base),
        (ColorRole.AlternateBase, window),
        (ColorRole.Text, text),
        (ColorRole.Button, button),
        (ColorRole.ButtonText, text),
        (ColorRole.ToolTipBase, base),
        (ColorRole.ToolTipText, text),
        (ColorRole.Highlight, highlight),
        (ColorRole.HighlightedText, "#ffffff"),
    ):
        p.setColor(role, QColor(colour))
    for role in (ColorRole.Text, ColorRole.WindowText, ColorRole.ButtonText):
        p.setColor(ColorGroup.Disabled, role, QColor(disabled))
    return p


def _notify_quick_windows(app: QtWidgets.QApplication) -> None:
    """Tell Quick windows the app palette changed.

    Quick items follow a new palette on their own, but stay on the old one when the palette is
    put back to the value the app started with (``reset=True``). The event makes them re-read it.
    Fonts are not refreshed this way: live Quick items keep the font they were created with.
    """
    for window in _quick.quick_windows():
        app.sendEvent(
            _quick.as_qobject(window), QtCore.QEvent(QtCore.QEvent.Type.ApplicationPaletteChange)
        )


@dataclass
class _OriginalEnvironment:
    """The application settings captured before the first change, for ``reset``."""

    font: QtGui.QFont
    palette: QtGui.QPalette
    direction: QtCore.Qt.LayoutDirection
    locale: QtCore.QLocale


class EnvironmentSimulator:
    """Applies and reverts application-wide appearance settings."""

    def __init__(self) -> None:
        self._original: _OriginalEnvironment | None = None

    def _remember(self, app: QtWidgets.QApplication) -> None:
        if self._original is None:
            self._original = _OriginalEnvironment(
                font=QFont(app.font()),
                palette=QPalette(app.palette()),
                direction=app.layoutDirection(),
                locale=QLocale(),
            )

    def state(self) -> EnvironmentState:
        app = QApplication.instance()
        if app is None:
            raise ValueError("No QApplication running")
        font = app.font()
        direction = "rtl" if app.layoutDirection() == Qt.LayoutDirection.RightToLeft else "ltr"
        return {
            "font_family": font.family(),
            "font_point_size": font.pointSizeF(),
            "direction": direction,
            "locale": QLocale().name(),
            "window_text_lightness": app.palette().color(ColorRole.WindowText).lightness(),
            "window_lightness": app.palette().color(ColorRole.Window).lightness(),
            "device_pixel_ratio": max(
                (float(w.devicePixelRatioF()) for w in top_level_widgets(app)), default=1.0
            ),
            "modified": self._original is not None,
        }

    def set_environment(
        self,
        font_family: str | None = None,
        font_size: float | None = None,
        palette: str | None = None,
        direction: str | None = None,
        locale: str | None = None,
        scale: float | None = None,
        reset: bool = False,
    ) -> EnvironmentState:
        app = QApplication.instance()
        if app is None:
            raise ValueError("No QApplication running")
        if palette is not None and palette not in PALETTES:
            raise ValueError(f"palette must be one of {', '.join(PALETTES)}")
        if direction is not None and direction not in ("ltr", "rtl"):
            raise ValueError("direction must be 'ltr' or 'rtl'")
        if scale is not None and not 0.25 <= scale <= 8:
            raise ValueError("scale must be between 0.25 and 8")
        if font_size is not None and font_size <= 0:
            raise ValueError("font_size must be positive")

        if reset:
            if self._original is not None:
                app.setFont(self._original.font)
                app.setPalette(self._original.palette)
                app.setLayoutDirection(self._original.direction)
                QLocale.setDefault(self._original.locale)
                self._original = None
        else:
            self._remember(app)
            assert self._original is not None
            if font_family is not None or font_size is not None or scale is not None:
                font = QFont(self._original.font)
                if font_family is not None:
                    font.setFamily(font_family)
                size = font_size if font_size is not None else font.pointSizeF()
                if size <= 0:
                    size = 9.0
                if scale is not None:
                    size *= scale
                font.setPointSizeF(size)
                app.setFont(font)
            if palette is not None:
                app.setPalette(_build_palette(palette))
            if direction is not None:
                app.setLayoutDirection(
                    Qt.LayoutDirection.RightToLeft
                    if direction == "rtl"
                    else Qt.LayoutDirection.LeftToRight
                )
            if locale is not None:
                loc = QLocale(locale)
                if loc.name() == "C" and locale not in ("C", "c"):
                    raise ValueError(f"Unknown locale {locale!r} (try e.g. de_DE, ar_SA, ja_JP)")
                QLocale.setDefault(loc)
                for w in all_widgets(app):
                    app.sendEvent(w, QtCore.QEvent(QtCore.QEvent.Type.LocaleChange))

        for w in all_widgets(app):
            w.updateGeometry()
            QWidget.update(w)  # not w.update(): item views overload update(QModelIndex)
        for _ in range(3):
            app.processEvents()
        _notify_quick_windows(app)
        app.processEvents()
        return self.state()
