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

_QApplication = QtWidgets.QApplication
_QWidget = QtWidgets.QWidget
_QFont = QtGui.QFont
_QPalette = QtGui.QPalette
_QColor = QtGui.QColor
_QLocale = QtCore.QLocale
_Qt = scoped(QtCore.Qt)
_ColorRole = scoped(_QPalette).ColorRole
_ColorGroup = scoped(_QPalette).ColorGroup

_PALETTES = ("light", "dark")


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
        """Remember the application's original settings once they are changed."""
        self._original: _OriginalEnvironment | None = None

    def _remember(self, app: QtWidgets.QApplication) -> None:
        if self._original is None:
            self._original = _OriginalEnvironment(
                font=_QFont(app.font()),
                palette=_QPalette(app.palette()),
                direction=app.layoutDirection(),
                locale=_QLocale(),
            )

    def state(self) -> EnvironmentState:
        """Report the current locale, direction, palette and font."""
        app = _QApplication.instance()

        if app is None:
            raise ValueError("No QApplication running")

        font = app.font()
        direction = "rtl" if app.layoutDirection() == _Qt.LayoutDirection.RightToLeft else "ltr"

        return {
            "font_family": font.family(),
            "font_point_size": font.pointSizeF(),
            "direction": direction,
            "locale": _QLocale().name(),
            "window_text_lightness": app.palette().color(_ColorRole.WindowText).lightness(),
            "window_lightness": app.palette().color(_ColorRole.Window).lightness(),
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
        """Change the application's locale, direction, palette or font."""
        app = _QApplication.instance()

        _check_environment(app, direction, palette)

        # Zero is a valid value here, not the same as None.
        if scale is not None and not 0.25 <= scale <= 8:  # colint: ignore[API-006]
            raise ValueError("scale must be between 0.25 and 8")

        # Zero is a valid value here, not the same as None.
        if font_size is not None and font_size <= 0:  # colint: ignore[API-006]
            raise ValueError("font_size must be positive")

        if reset:
            if self._original is not None:
                app.setFont(self._original.font)
                app.setPalette(self._original.palette)
                app.setLayoutDirection(self._original.direction)
                _QLocale.setDefault(self._original.locale)
                self._original = None
        else:
            self._remember(app)

            if self._original is None:
                raise RuntimeError("expected self._original is not None")

            # Zero, False and empty values differ from None here.
            # Zero is a valid value here, not the same as None.
            if (
                font_family is not None  # colint: ignore[API-006]
                or font_size is not None  # colint: ignore[API-006]
                or scale is not None  # colint: ignore[API-006]
            ):
                font = _QFont(self._original.font)

                # An empty string is a value of its own here, not the same as None.
                if font_family is not None:  # colint: ignore[API-006]
                    font.setFamily(font_family)

                size = font_size if font_size is not None else font.pointSizeF()

                if size <= 0:
                    size = 9.0

                # Zero is a valid value here, not the same as None.
                if scale is not None:  # colint: ignore[API-006]
                    size *= scale

                font.setPointSizeF(size)
                app.setFont(font)

            # An empty string is a value of its own here, not the same as None.
            if palette is not None:  # colint: ignore[API-006]
                app.setPalette(_build_palette(palette))

            # An empty string is a value of its own here, not the same as None.
            if direction is not None:  # colint: ignore[API-006]
                app.setLayoutDirection(
                    _Qt.LayoutDirection.RightToLeft
                    if direction == "rtl"
                    else _Qt.LayoutDirection.LeftToRight
                )

            # An empty string is a value of its own here, not the same as None.
            if locale is not None:  # colint: ignore[API-006]
                loc = _require_locale(locale)

                _QLocale.setDefault(loc)

                for w in all_widgets(app):
                    app.sendEvent(w, QtCore.QEvent(QtCore.QEvent.Type.LocaleChange))

        for w in all_widgets(app):
            w.updateGeometry()
            _QWidget.update(w)  # not w.update(): item views overload update(QModelIndex)

        for _ in range(3):
            app.processEvents()

        _notify_quick_windows(app)
        app.processEvents()

        return self.state()


def _build_palette(kind: str) -> _QPalette:
    p = _QPalette()

    if kind == "dark":
        window, base, text, button = "#353535", "#232323", "#e6e6e6", "#454545"
        highlight, disabled = "#2a82da", "#7f7f7f"
    else:
        window, base, text, button = "#f0f0f0", "#ffffff", "#000000", "#e8e8e8"
        highlight, disabled = "#308cc6", "#a0a0a0"

    for role, colour in (
        (_ColorRole.Window, window),
        (_ColorRole.WindowText, text),
        (_ColorRole.Base, base),
        (_ColorRole.AlternateBase, window),
        (_ColorRole.Text, text),
        (_ColorRole.Button, button),
        (_ColorRole.ButtonText, text),
        (_ColorRole.ToolTipBase, base),
        (_ColorRole.ToolTipText, text),
        (_ColorRole.Highlight, highlight),
        (_ColorRole.HighlightedText, "#ffffff"),
    ):
        p.setColor(role, _QColor(colour))

    for role in (_ColorRole.Text, _ColorRole.WindowText, _ColorRole.ButtonText):
        p.setColor(_ColorGroup.Disabled, role, _QColor(disabled))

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


def _check_environment(
    app: QtWidgets.QApplication, direction: str | None, palette: str | None
) -> None:
    """Reject a missing application or unknown palette or direction."""
    if app is None:
        raise ValueError("No QApplication running")

    # An empty string is a value of its own here, not the same as None.
    if palette is not None and palette not in _PALETTES:  # colint: ignore[API-006]
        raise ValueError(f"palette must be one of {', '.join(_PALETTES)}")

    # An empty string is a value of its own here, not the same as None.
    if direction is not None and direction not in ("ltr", "rtl"):  # colint: ignore[API-006]
        raise ValueError("direction must be 'ltr' or 'rtl'")


def _require_locale(locale: str) -> QtCore.QLocale:
    """Build a locale, rejecting an unknown name."""
    loc = _QLocale(locale)

    if loc.name() == "C" and locale not in ("C", "c"):
        raise ValueError(f"Unknown locale {locale!r} (try e.g. de_DE, ar_SA, ja_JP)")

    return loc
