# MIT License
#
# Copyright (c) 2025 AditSoft Technologies Ltd.
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

"""Enterprise design system for Aurelia Download Manager.

A single source of truth for every visual token: colour, typography, spacing,
radius, elevation, and component variants.  The default application stylesheet
remains the unified light palette for backwards compatibility, while the
:class:`Theme` class supports light and dark modes for opt-in use.

Usage::

    from download_manager.ui.theme import (
        Theme,
        scale,
        font_size,
        build_stylesheet,
        component_styles,
    )

    theme = Theme(mode="light")
    app.setStyleSheet(theme.build_stylesheet())
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Literal

from PySide6.QtCore import QEvent, QObject, QPropertyAnimation, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QGraphicsBlurEffect,
    QGraphicsOpacityEffect,
    QScrollBar,
    QWidget,
)

from download_manager.resources import resource_path

logger = logging.getLogger(__name__)


def asset_path(name: str) -> str:
    """Return the filesystem path for a named asset as a string."""
    path = resource_path("download_manager", "assets", name)
    return str(path)


Mode = Literal["light", "dark", "system"]

ASSETS_DIR = resource_path("download_manager", "assets")
_CURRENT_MODE: Mode = "dark"


# ---------------------------------------------------------------------------
# Colour palettes
# ---------------------------------------------------------------------------
# Restrained jade primary with neutral surfaces. Every colour is defined in both
# modes so the application can switch themes without touching components.

_PALETTES: dict[str, dict[str, str]] = {
    "light": {
        # Surfaces
        "bg": "#F8FAFC",
        "surface": "#FFFFFF",
        "surface_raised": "#F1F5F9",
        "surface_elevated": "#FFFFFF",
        # Text
        "text_primary": "#0F172A",
        "text_secondary": "#475569",
        "text_muted": "#64748B",
        "text_inverse": "#FFFFFF",
        # Borders
        "border": "#E2E8F0",
        "border_strong": "#CBD5E1",
        "border_focus": "#0284C7",
        # Primary (3uTools-style blue)
        "primary": "#0284C7",
        "primary_hover": "#0369A1",
        "primary_pressed": "#075985",
        "primary_light": "#E0F2FE",
        "primary_rgb": "2, 132, 199",
        # Semantic
        "success": "#15803D",
        "success_bg": "#DCFCE7",
        "success_border": "#86EFAC",
        "warning": "#B45309",
        "warning_bg": "#FEF3C7",
        "warning_border": "#FCD34D",
        "error": "#B91C1C",
        "error_bg": "#FEE2E2",
        "error_border": "#FECACA",
        # UI chrome
        "selection": "#E0F2FE",
        "selection_border": "#BAE6FD",
        "input_bg": "#FFFFFF",
        "input_border": "#CBD5E1",
        "input_disabled_bg": "#F1F5F9",
        "progress_bg": "#E2E8F0",
        # Glassmorphism
        "glass_bg": "rgba(255, 255, 255, 0.65)",
        "glass_border": "rgba(255, 255, 255, 0.4)",
        "glass_shadow": "rgba(0, 0, 0, 0.25)",
        # Scrollbar
        "scroll_handle": "rgba(71, 85, 105, 0.34)",
        "scroll_handle_hover": "rgba(71, 85, 105, 0.65)",
    },
    "dark": {
        # Surfaces
        "bg": "#0F172A",
        "surface": "#1E293B",
        "surface_raised": "#334155",
        "surface_elevated": "#1E293B",
        # Text
        "text_primary": "#F8FAFC",
        "text_secondary": "#CBD5E1",
        "text_muted": "#94A3B8",
        "text_inverse": "#0F172A",
        # Borders
        "border": "#334155",
        "border_strong": "#475569",
        "border_focus": "#38BDF8",
        # Primary (3uTools-style blue)
        "primary": "#38BDF8",
        "primary_hover": "#0EA5E9",
        "primary_pressed": "#0284C7",
        "primary_light": "#0369A1",
        "primary_rgb": "56, 189, 248",
        # Semantic
        "success": "#34D399",
        "success_bg": "#064E3B",
        "success_border": "#10B981",
        "warning": "#FBBF24",
        "warning_bg": "#451A03",
        "warning_border": "#F59E0B",
        "error": "#F87171",
        "error_bg": "#450A0A",
        "error_border": "#EF4444",
        # UI chrome
        "selection": "#0369A1",
        "selection_border": "#38BDF8",
        "input_bg": "#0F172A",
        "input_border": "#475569",
        "input_disabled_bg": "#1E293B",
        "progress_bg": "#334155",
        # Glassmorphism
        "glass_bg": "rgba(30, 41, 59, 0.65)",
        "glass_border": "rgba(255, 255, 255, 0.1)",
        "glass_shadow": "rgba(0, 0, 0, 0.5)",
        # Scrollbar
        "scroll_handle": "rgba(148, 163, 184, 0.34)",
        "scroll_handle_hover": "rgba(148, 163, 184, 0.65)",
    },
}


def _palette(mode: Mode) -> dict[str, str]:
    resolved = _resolve_mode(mode)
    return _PALETTES[resolved]


def _resolve_mode(mode: Mode | None = None) -> Literal["light", "dark"]:
    target = mode if mode is not None else _CURRENT_MODE
    if target == "light":
        return "light"
    if target == "dark":
        return "dark"
    app = QApplication.instance()
    if app is not None:
        hints = QApplication.styleHints()
        if hints is not None and hasattr(Qt, "ColorScheme"):
            scheme = hints.colorScheme()
            if scheme == Qt.ColorScheme.Light:
                return "light"
    return "dark"


# ---------------------------------------------------------------------------
# Design tokens
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Theme:
    """Resolved design tokens for a single mode.

    All pixel values are logical (unscaled).  Call :func:`scale` / :func:`font_size`
    to apply the current DPI factor before emitting CSS.
    """

    mode: Mode = "light"
    palette: dict[str, str] = field(init=False)

    # Typography (logical px)
    TYPE_HEADING_LG: int = 24
    TYPE_HEADING_MD: int = 18
    TYPE_HEADING_SM: int = 14
    TYPE_BODY_LG: int = 15
    TYPE_BODY_MD: int = 13
    TYPE_BODY_SM: int = 12
    TYPE_CAPTION: int = 11
    TYPE_OVERLINE: int = 9

    # Font weights
    WEIGHT_REGULAR: int = 400
    WEIGHT_MEDIUM: int = 500
    WEIGHT_SEMIBOLD: int = 600
    WEIGHT_BOLD: int = 700
    WEIGHT_EXTRA_BOLD: int = 800

    # Spacing (logical px)
    SPACE_XS: int = 4
    SPACE_SM: int = 8
    SPACE_MD: int = 12
    SPACE_LG: int = 16
    SPACE_XL: int = 20
    SPACE_XXL: int = 24
    SPACE_XXXL: int = 32

    # Border radius
    RADIUS_SM: int = 6
    RADIUS_MD: int = 8
    RADIUS_LG: int = 10
    RADIUS_XL: int = 14
    RADIUS_FULL: int = 9999

    # Border widths
    BORDER_HAIRLINE: int = 1
    BORDER_STANDARD: int = 2

    # Component heights
    INPUT_HEIGHT: int = 40
    BUTTON_HEIGHT: int = 40
    BUTTON_LG_HEIGHT: int = 48
    ROW_HEIGHT: int = 72

    # Responsive breakpoints (logical px)
    BP_MOBILE: int = 480
    BP_TABLET: int = 768
    BP_LAPTOP: int = 1024
    BP_DESKTOP: int = 1280
    BP_WIDE: int = 1920

    def __post_init__(self) -> None:
        object.__setattr__(self, "palette", _palette(self.mode))

    @property
    def P(self) -> dict[str, str]:
        """Shortcut to the resolved palette."""
        return self.palette

    def c(self, key: str) -> str:
        """Return a resolved colour string by palette key."""
        return self.palette[key]

    def border_radius(self, r: float | None = None) -> str:
        """DPI-scaled border-radius CSS."""
        return radius(r if r is not None else self.RADIUS_MD)

    def padding(self, top: int, right: int, bottom: int, left: int) -> str:
        """DPI-scaled padding CSS."""
        return pad(top, right, bottom, left)


# ---------------------------------------------------------------------------
# Global DPI scaling
# ---------------------------------------------------------------------------

_SCALE_FACTOR = 1.0
_REFERENCE_DPI = 96.0
SCALE_EPSILON = 0.01


def set_scale_factor(factor: float) -> None:
    """Set the global DPI scale factor used by :func:`scale`."""
    global _SCALE_FACTOR
    _SCALE_FACTOR = max(0.5, factor)


def scale_factor() -> float:
    """Return the DPI factor currently applied by :func:`scale`."""
    return _SCALE_FACTOR


def scale_factor_for(dpi: float) -> float:
    """Return the factor for a raw ``logicalDotsPerInch`` reading."""
    if dpi <= 0:
        return 1.0
    return max(0.5, float(dpi) / _REFERENCE_DPI)


def scale(value: float) -> int:
    """Scale a pixel value by the current DPI factor, returning an int."""
    return max(1, int(value * _SCALE_FACTOR + 0.5))


def font_size(px: float) -> str:
    """Return a font-size CSS string scaled for the current DPI."""
    return f"{scale(px)}px"


def pad(top: int, right: int, bottom: int, left: int) -> str:
    """Return a DPI-scaled padding CSS string."""
    return f"{scale(top)}px {scale(right)}px {scale(bottom)}px {scale(left)}px"


def radius(r: float) -> str:
    """Return a DPI-scaled border-radius CSS string."""
    return f"{scale(r)}px"


def fit_dialog_to_screen(
    dialog: QDialog,
    preferred_width: int = 800,
    preferred_height: int = 600,
) -> None:
    """Resize and center *dialog* on the primary screen, respecting DPI scaling.

    Clamps dialog to screen available geometry with a borderless QScrollArea so
    bottom action buttons are always visible on 768p laptops and smaller screens.
    """
    from PySide6.QtWidgets import QApplication

    screen = QApplication.primaryScreen()
    if screen is None:
        return
    available = dialog.screen().availableGeometry()

    # Calculate responsive size: use percentage of screen, clamped to reasonable bounds
    max_w = int(available.width() * 0.9)
    max_h = int(available.height() * 0.9)
    min_w = scale(320)
    min_h = scale(240)

    w = max(min_w, min(max_w, scale(preferred_width)))
    h = max(min_h, min(max_h, scale(preferred_height)))

    dialog.resize(w, h)
    dialog.move(
        available.x() + (available.width() - w) // 2,
        available.y() + (available.height() - h) // 2,
    )

    # Ensure dialog has a minimum size that allows it to be usable on small screens
    dialog.setMinimumSize(min_w, min_h)


# ---------------------------------------------------------------------------
# Colour helpers
# ---------------------------------------------------------------------------

_CSS_RGB_RE = re.compile(
    r"rgba?\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*(?:,\s*([0-9.]+)\s*)?\)"
)


def css_color(value: str) -> QColor:
    """Convert a CSS colour to a :class:`QColor`."""
    text = value.strip()
    match = _CSS_RGB_RE.fullmatch(text)
    if match:
        red, green, blue, alpha = match.groups()
        alpha_value = float(alpha) if alpha is not None else 1.0
        return QColor(int(red), int(green), int(blue), round(alpha_value * 255))
    return QColor(text)


# ---------------------------------------------------------------------------
# Icon helpers
# -----------
_ICON_CACHE: dict[str, str] = {}


def icon_path(name: str) -> str:
    """Return the filesystem path for a named SVG icon."""
    if name not in _ICON_CACHE:
        candidate = ASSETS_DIR / f"{name}.svg"
        _ICON_CACHE[name] = str(candidate) if candidate.exists() else ""
    return _ICON_CACHE[name]


def tinted_icon_pixmap(name: str, logical_size: int, tint_color: str | None = None) -> QPixmap:
    """Render a bundled SVG icon in the active theme's accent color."""
    path = icon_path(name)
    if not path:
        return QPixmap()
    size = scale(logical_size)
    pixmap = QIcon(path).pixmap(QSize(size, size))
    if pixmap.isNull():
        return pixmap
    if tint_color is None:
        accent = "#38BDF8" if is_dark_theme() else "#0284C7"
    else:
        accent = tint_color
    painter = QPainter(pixmap)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    painter.fillRect(pixmap.rect(), QColor(accent))
    painter.end()
    return pixmap


# ---------------------------------------------------------------------------
# Scrollbar fade controller
# ---------------------------------------------------------------------------


class ScrollBarFadeController(QObject):
    """Fade scroll thumbs down when idle and reveal them during interaction."""

    def __init__(self, parent: QObject) -> None:
        super().__init__(parent)
        self._states: dict[
            QScrollBar, tuple[QGraphicsOpacityEffect, QPropertyAnimation, QTimer]
        ] = {}
        application = QApplication.instance()
        if application is not None:
            application.installEventFilter(self)

    def _state_for(
        self, scrollbar: QScrollBar
    ) -> tuple[QGraphicsOpacityEffect, QPropertyAnimation, QTimer]:
        state = self._states.get(scrollbar)
        if state is not None:
            return state

        effect = QGraphicsOpacityEffect(scrollbar)
        effect.setOpacity(0.3)
        animation = QPropertyAnimation(effect, b"opacity", self)
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.setInterval(850)
        timer.timeout.connect(lambda: self._fade_out(effect, animation))
        state = effect, animation, timer
        self._states[scrollbar] = state
        scrollbar.setGraphicsEffect(effect)
        return state

    @staticmethod
    def _fade_out(effect: QGraphicsOpacityEffect, animation: QPropertyAnimation) -> None:
        animation.stop()
        animation.setDuration(420)
        animation.setStartValue(effect.opacity())
        animation.setEndValue(0.3)
        animation.start()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if not isinstance(watched, QScrollBar):
            return False
        if event.type() not in {
            QEvent.Type.Enter,
            QEvent.Type.Leave,
            QEvent.Type.MouseMove,
            QEvent.Type.MouseButtonPress,
            QEvent.Type.Wheel,
        }:
            return False
        effect, animation, timer = self._state_for(watched)
        if event.type() in {
            QEvent.Type.Enter,
            QEvent.Type.MouseMove,
            QEvent.Type.MouseButtonPress,
            QEvent.Type.Wheel,
        }:
            timer.stop()
            animation.stop()
            effect.setOpacity(1.0)
            timer.start()
        elif event.type() == QEvent.Type.Leave:
            timer.start()
        return False


# ---------------------------------------------------------------------------
# Glass blur
# ---------------------------------------------------------------------------


def glass_blur(widget: QWidget, radius: float = 18.0) -> QGraphicsBlurEffect:
    """Apply a backdrop-style blur to *widget* and return the effect.

    The caller must keep a reference to the returned effect because
    ``QWidget.setGraphicsEffect`` does not take ownership.
    """
    effect = QGraphicsBlurEffect()
    effect.setBlurRadius(scale(radius))
    effect.setEnabled(True)
    widget.setGraphicsEffect(effect)
    return effect


# ---------------------------------------------------------------------------
# Theme mode management (Midnight Navy Dark default + Enterprise Light)
# ---------------------------------------------------------------------------


def set_theme(mode: Mode) -> str:
    """Set the active visual theme mode and return the resolved mode name."""
    global _CURRENT_MODE
    resolved = _resolve_mode(mode)
    _CURRENT_MODE = resolved
    return resolved


def current_theme() -> Mode:
    """Return the resolved active theme name."""
    return _resolve_mode(_CURRENT_MODE)


def is_dark_theme() -> bool:
    """Return True when the active resolved theme is Midnight Navy Dark."""
    return current_theme() == "dark"


def theme_color(key: str) -> str:
    """Return a resolved colour token from the active theme palette."""
    return Theme(mode=current_theme()).palette[key]


# ---------------------------------------------------------------------------
# Component stylesheet
# ---------------------------------------------------------------------------


def _component_styles(theme: Theme) -> str:
    """Enterprise component stylesheet using the theme's tokens."""
    p = theme.palette
    t = theme
    return f"""
/* ---------- Dialog chrome ---------- */
QMenuBar {{
    background: {p["surface"]};
    color: {p["text_primary"]};
    border-bottom: 1px solid {p["border"]};
    padding: {t.padding(t.SPACE_XS, t.SPACE_LG, t.SPACE_XS, t.SPACE_LG)};
}}

QMenuBar::item {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: {t.border_radius(t.RADIUS_SM)};
    padding: {t.padding(t.SPACE_XS, t.SPACE_SM, t.SPACE_XS, t.SPACE_SM)};
}}

QMenuBar::item:selected {{
    background: {p["primary_light"]};
    border-color: {p["primary"]};
}}

QMenu {{
    background: {p["surface"]};
    color: {p["text_primary"]};
    border: 1px solid {p["border_strong"]};
    border-radius: {t.border_radius(t.RADIUS_MD)};
    padding: {t.padding(t.SPACE_XS, 0, t.SPACE_XS, 0)};
}}

QMenu::item {{
    background: transparent;
    border: 0;
    padding: {t.padding(t.SPACE_SM, t.SPACE_MD, t.SPACE_SM, t.SPACE_MD)};
}}

QMenu::item:selected {{
    background: {p["primary_light"]};
    color: {p["primary"]};
}}

QMenu::separator {{
    background: {p["border"]};
    border: 0;
    height: {t.BORDER_HAIRLINE}px;
    max-height: {t.BORDER_HAIRLINE}px;
    margin: {scale(4)}px 0;
}}

QToolTip {{
    background: {p["surface"]};
    color: {p["text_primary"]};
    border: 1px solid {p["border_strong"]};
    border-radius: {t.border_radius(t.RADIUS_SM)};
    padding: {t.padding(t.SPACE_XS, t.SPACE_SM, t.SPACE_XS, t.SPACE_SM)};
    font-size: {font_size(t.TYPE_CAPTION)};
}}

QStatusBar {{
    background: {p["surface"]};
    border-top: 1px solid {p["border"]};
    color: {p["text_secondary"]};
    font-size: {font_size(t.TYPE_CAPTION)};
    font-weight: {t.WEIGHT_MEDIUM};
    padding: {t.padding(t.SPACE_SM, t.SPACE_LG, t.SPACE_SM, t.SPACE_LG)};
    spacing: {scale(16)}px;
}}

QStatusBar::item {{ border: 0; background: transparent; }}
QStatusBar QLabel {{ color: {p["text_secondary"]}; font-size: {font_size(t.TYPE_CAPTION)}; }}

/* ---------- Tab / indicator chrome ---------- */
QTabWidget::pane {{
    background: {p["surface"]};
    border: 1px solid {p["border"]};
    border-radius: {t.border_radius(t.RADIUS_LG)};
}}

QTabBar::tab {{
    background: {p["surface_raised"]};
    color: {p["text_secondary"]};
    border: 1px solid {p["border"]};
    border-bottom: 0;
    border-top-left-radius: {t.border_radius(t.RADIUS_MD)};
    border-top-right-radius: {t.border_radius(t.RADIUS_MD)};
    padding: {t.padding(t.SPACE_SM, t.SPACE_MD, t.SPACE_SM, t.SPACE_MD)};
    min-width: {scale(80)}px;
}}

QTabBar::tab:selected {{
    background: {p["surface"]};
    color: {p["primary"]};
    border-color: {p["primary"]};
    font-weight: {t.WEIGHT_SEMIBOLD};
}}

QTabBar::tab:hover:!selected {{
    background: {p["surface_raised"]};
    border-color: {p["border_strong"]};
}}

QCheckBox::indicator, QRadioButton::indicator {{
    width: {scale(18)}px;
    height: {scale(18)}px;
    border: 1px solid {p["border_strong"]};
    border-radius: {t.border_radius(t.RADIUS_SM)};
    background: {p["input_bg"]};
}}

QCheckBox::indicator:checked, QRadioButton::indicator:checked {{
    background: {p["primary"]};
    border-color: {p["primary"]};
}}

QDateTimeEdit, QDoubleSpinBox, QSpinBox {{
    background: {p["input_bg"]};
    color: {p["text_primary"]};
    border: 1px solid {p["input_border"]};
    border-radius: {t.border_radius(t.RADIUS_LG)};
    padding: {t.padding(t.SPACE_MD, t.SPACE_LG, t.SPACE_MD, t.SPACE_LG)};
    min-height: {scale(t.INPUT_HEIGHT)}px;
    font-size: {font_size(t.TYPE_BODY_MD)};
}}

QDateTimeEdit:focus, QDoubleSpinBox:focus, QSpinBox:focus {{
    border: 1px solid {p["border_focus"]};
}}

QCalendarWidget QAbstractItemView:enabled {{
    background: {p["surface"]};
    color: {p["text_primary"]};
    border: 1px solid {p["border"]};
    selection-background-color: {p["primary_light"]};
    selection-color: {p["text_inverse"]};
}}

QDialog {{
    background: {p["bg"]};
    color: {p["text_primary"]};
}}

/* ---------- Buttons ---------- */
QPushButton {{
    background: {p["surface_raised"]};
    color: {p["text_primary"]};
    border: 1px solid {p["border"]};
    border-radius: {t.border_radius(t.RADIUS_MD)};
    padding: {t.padding(t.SPACE_SM, t.SPACE_MD, t.SPACE_SM, t.SPACE_MD)};
    min-height: {scale(t.BUTTON_HEIGHT)}px;
    font-size: {font_size(t.TYPE_BODY_MD)};
    font-weight: {t.WEIGHT_MEDIUM};
}}

QPushButton:hover {{ background: {p["surface_elevated"]}; border-color: {p["border_strong"]}; }}
QPushButton:pressed {{ background: {p["border"]}; }}
QPushButton:disabled {{ color: {p["text_muted"]}; border-color: {p["border"]}; background: {p["input_disabled_bg"]}; }}

QPushButton[iconic="true"] {{
    padding-left: {t.padding(t.SPACE_SM, t.SPACE_SM, t.SPACE_SM, t.SPACE_SM)};
    padding-right: {t.padding(t.SPACE_SM, t.SPACE_SM, t.SPACE_SM, t.SPACE_SM)};
}}

QPushButton.proButtonPrimary {{
    background: qlineargradient(x:0, y:0, x1:0, y1:1, stop:0 {p["primary"]}, stop:1 {p["primary_hover"]});
    color: {p["text_inverse"]};
    border: 0;
    border-radius: {t.border_radius(t.RADIUS_LG)};
    padding: {t.padding(t.SPACE_MD, t.SPACE_XL, t.SPACE_MD, t.SPACE_XL)};
    font-size: {font_size(t.TYPE_BODY_MD)};
    font-weight: {t.WEIGHT_SEMIBOLD};
    min-height: {scale(t.BUTTON_LG_HEIGHT)}px;
}}

QPushButton.proButtonPrimary:hover {{
    background: qlineargradient(x:0, y:0, x1:0, y1:1, stop:0 {p["primary_hover"]}, stop:1 {p["primary_pressed"]});
}}

QPushButton.proButtonSecondary {{
    background: {p["surface"]};
    color: {p["text_primary"]};
    border: 1px solid {p["border_strong"]};
    border-radius: {t.border_radius(t.RADIUS_LG)};
    padding: {t.padding(t.SPACE_MD, t.SPACE_XL, t.SPACE_MD, t.SPACE_XL)};
    font-size: {font_size(t.TYPE_BODY_MD)};
    font-weight: {t.WEIGHT_SEMIBOLD};
    min-height: {scale(t.BUTTON_LG_HEIGHT)}px;
}}

QPushButton.proButtonSecondary:hover {{
    background: {p["surface_raised"]};
    border-color: {p["primary"]};
}}

QPushButton.proButtonGhost {{
    background: transparent;
    color: {p["text_secondary"]};
    border: 1px solid transparent;
    border-radius: {t.border_radius(t.RADIUS_MD)};
    padding: {t.padding(t.SPACE_XS, t.SPACE_MD, t.SPACE_XS, t.SPACE_MD)};
    font-size: {font_size(t.TYPE_BODY_SM)};
    font-weight: {t.WEIGHT_MEDIUM};
    min-width: {scale(36)}px;
    min-height: {scale(36)}px;
}}

QPushButton.proButtonGhost:hover {{
    background: {p["surface_raised"]};
    border-color: {p["border_strong"]};
    color: {p["text_primary"]};
}}

QPushButton.proButtonDanger {{
    background: {p["error_bg"]};
    color: {p["error"]};
    border: 1px solid {p["error_border"]};
    border-radius: {t.border_radius(t.RADIUS_LG)};
    padding: {t.padding(t.SPACE_MD, t.SPACE_XL, t.SPACE_MD, t.SPACE_XL)};
    font-size: {font_size(t.TYPE_BODY_MD)};
    font-weight: {t.WEIGHT_SEMIBOLD};
    min-height: {scale(t.BUTTON_LG_HEIGHT)}px;
}}

QPushButton.proButtonDanger:hover {{
    background: {p["error"]};
    color: {p["text_inverse"]};
    border-color: {p["error"]};
}}

QPushButton.proButtonOutline {{
    background: transparent;
    color: {p["primary"]};
    border: 1px solid {p["primary"]};
    border-radius: {t.border_radius(t.RADIUS_LG)};
    padding: {t.padding(t.SPACE_MD, t.SPACE_XL, t.SPACE_MD, t.SPACE_XL)};
    font-size: {font_size(t.TYPE_BODY_MD)};
    font-weight: {t.WEIGHT_SEMIBOLD};
    min-height: {scale(t.BUTTON_LG_HEIGHT)}px;
}}

QPushButton.proButtonOutline:hover {{
    background: {p["primary_light"]};
}}

QPushButton.proButtonSuccess {{
    background: {p["success_bg"]};
    color: {p["success"]};
    border: 1px solid {p["success_border"]};
    border-radius: {t.border_radius(t.RADIUS_LG)};
    padding: {t.padding(t.SPACE_MD, t.SPACE_XL, t.SPACE_MD, t.SPACE_XL)};
    font-size: {font_size(t.TYPE_BODY_MD)};
    font-weight: {t.WEIGHT_SEMIBOLD};
    min-height: {scale(t.BUTTON_LG_HEIGHT)}px;
}}

QPushButton.proButtonSuccess:hover {{
    background: {p["success"]};
    color: {p["text_inverse"]};
    border-color: {p["success"]};
}}

QPushButton#primaryAction {{ background: {p["primary"]}; color: {p["text_inverse"]}; font-weight: {t.WEIGHT_BOLD}; }}
QPushButton#primaryAction:hover {{ background: {p["primary_hover"]}; }}

/* ---------- Inputs ---------- */
QLineEdit.proInput, QComboBox.proInput, QSpinBox.proInput, QDoubleSpinBox.proInput,
QDateTimeEdit.proInput, QTextEdit.proInput, QPlainTextEdit.proInput {{
    background: {p["input_bg"]};
    color: {p["text_primary"]};
    border: 1px solid {p["input_border"]};
    border-radius: {t.border_radius(t.RADIUS_LG)};
    padding: {t.padding(t.SPACE_MD, t.SPACE_LG, t.SPACE_MD, t.SPACE_LG)};
    min-height: {scale(t.INPUT_HEIGHT)}px;
    font-size: {font_size(t.TYPE_BODY_MD)};
    selection-background-color: {p["primary_light"]};
}}

QLineEdit.proInput:focus, QComboBox.proInput:focus, QSpinBox.proInput:focus,
QDoubleSpinBox.proInput:focus, QDateTimeEdit.proInput:focus, QTextEdit.proInput:focus,
QPlainTextEdit.proInput:focus {{
    border: 1px solid {p["border_focus"]};
    background: {p["input_bg"]};
}}

QLineEdit.proInput:disabled, QComboBox.proInput:disabled {{
    background: {p["input_disabled_bg"]};
    color: {p["text_muted"]};
    border-color: {p["border"]};
}}

QComboBox::drop-down {{ border: 0; width: 24px; }}
QComboBox::down-arrow {{
    width: 0; height: 0;
    border-left: 4px solid transparent;
    border-right: 4px solid transparent;
    border-top: 5px solid {p["text_secondary"]};
}}

/* ---------- Progress bar ---------- */
QProgressBar.proProgress {{
    background: {p["progress_bg"]};
    border: 0;
    border-radius: {t.border_radius(t.RADIUS_SM)};
    height: {scale(6)}px;
    text-align: center;
    color: {p["text_primary"]};
    font-size: {font_size(t.TYPE_CAPTION)};
    font-weight: {t.WEIGHT_SEMIBOLD};
}}

QProgressBar.proProgress::chunk {{
    background: qlineargradient(x:0, y:0, x1:1, y1:0, stop:0 {p["primary"]}, stop:1 {p["primary_hover"]});
    border-radius: {t.border_radius(t.RADIUS_SM)};
}}

QProgressBar.proProgress[state="complete"]::chunk {{ background: {p["success"]}; }}
QProgressBar.proProgress[state="error"]::chunk {{ background: {p["error"]}; }}
QProgressBar.proProgress[state="paused"]::chunk {{ background: {p["warning"]}; }}

/* ---------- Badges / labels ---------- */
QLabel.proStateBadge {{
    color: {p["text_primary"]};
    font-size: {font_size(t.TYPE_OVERLINE)};
    font-weight: {t.WEIGHT_SEMIBOLD};
    padding: {t.padding(t.SPACE_XS, t.SPACE_SM, t.SPACE_XS, t.SPACE_SM)};
    border-radius: {t.border_radius(t.RADIUS_SM)};
    min-width: {scale(70)}px;
    qproperty-alignment: AlignCenter;
}}

QLabel.proStateBadge[state="running"] {{
    background: {p["primary_light"]};
    border: 1px solid {p["primary"]};
    color: {p["primary"]};
}}

QLabel.proStateBadge[state="complete"] {{
    background: {p["success_bg"]};
    border: 1px solid {p["success_border"]};
    color: {p["success"]};
}}

QLabel.proStateBadge[state="paused"] {{
    background: {p["warning_bg"]};
    border: 1px solid {p["warning_border"]};
    color: {p["warning"]};
}}

QLabel.proStateBadge[state="error"] {{
    background: {p["error_bg"]};
    border: 1px solid {p["error_border"]};
    color: {p["error"]};
}}

QLabel.proStateBadge[state="queued"] {{
    background: {p["surface_raised"]};
    border: 1px solid {p["border_strong"]};
    color: {p["text_secondary"]};
}}

/* ---------- Cards ---------- */
QFrame.proCard {{
    background: {p["surface"]};
    border: 1px solid {p["border"]};
    border-radius: {t.border_radius(t.RADIUS_LG)};
    padding: {t.padding(t.SPACE_LG, t.SPACE_XL, t.SPACE_LG, t.SPACE_XL)};
}}

QFrame.proCard:hover {{ border-color: {p["border_strong"]}; background: {p["surface_raised"]}; }}

QFrame.proMetric {{
    background: {p["surface"]};
    border: 1px solid {p["border"]};
    border-radius: {t.border_radius(t.RADIUS_LG)};
    padding: {t.padding(t.SPACE_LG, t.SPACE_XL, t.SPACE_LG, t.SPACE_XL)};
}}

QFrame.proMetric:hover {{ border-color: {p["border_strong"]}; background: {p["surface_raised"]}; }}

QLabel.proMetricLabel {{
    color: {p["primary"]};
    font-size: {font_size(t.TYPE_OVERLINE)};
    font-weight: {t.WEIGHT_BOLD};
    text-transform: uppercase;
    letter-spacing: 0.08em;
}}

QLabel.proMetricValue {{
    color: {p["text_primary"]};
    font-size: {font_size(28)};
    font-weight: {t.WEIGHT_EXTRA_BOLD};
    line-height: 1.1;
}}

QLabel.proMetricDelta {{ color: {p["success"]}; font-size: {font_size(t.TYPE_CAPTION)}; font-weight: {t.WEIGHT_MEDIUM}; }}

QFrame.proSection {{
    background: {p["surface"]};
    border: 1px solid {p["border"]};
    border-radius: {t.border_radius(t.RADIUS_LG)};
    padding: {t.padding(t.SPACE_LG, t.SPACE_XL, t.SPACE_LG, t.SPACE_XL)};
    margin-bottom: {scale(t.SPACE_MD)}px;
}}

QLabel.proSectionHeading {{
    color: {p["primary"]};
    font-size: {font_size(t.TYPE_HEADING_MD)};
    font-weight: {t.WEIGHT_SEMIBOLD};
    padding-bottom: {scale(t.SPACE_SM)}px;
}}

/* ---------- Download row ---------- */
QFrame.proRow {{
    background: {p["surface"]};
    border: 1px solid {p["border"]};
    border-radius: {t.border_radius(t.RADIUS_LG)};
    padding: {t.padding(t.SPACE_MD, t.SPACE_LG, t.SPACE_MD, t.SPACE_LG)};
    min-height: {scale(t.ROW_HEIGHT)}px;
}}

QFrame.proRow:hover {{ background: {p["surface_raised"]}; border-color: {p["border_strong"]}; }}

QFrame.proRow[state="running"] {{ border-left: {t.BORDER_STANDARD}px solid {p["primary"]}; }}
QFrame.proRow[state="complete"] {{ border-left: {t.BORDER_STANDARD}px solid {p["success"]}; }}
QFrame.proRow[state="error"] {{ border-left: {t.BORDER_STANDARD}px solid {p["error"]}; }}
QFrame.proRow[state="paused"] {{ border-left: {t.BORDER_STANDARD}px solid {p["warning"]}; }}

QLabel.proName {{
    color: {p["text_primary"]};
    font-size: {font_size(t.TYPE_BODY_MD)};
    font-weight: {t.WEIGHT_SEMIBOLD};
}}

QLabel.proUrl {{
    color: {p["text_muted"]};
    font-size: {font_size(t.TYPE_CAPTION)};
    font-weight: {t.WEIGHT_REGULAR};
}}

QLabel.proMeta {{
    color: {p["text_secondary"]};
    font-size: {font_size(t.TYPE_CAPTION)};
    font-weight: {t.WEIGHT_MEDIUM};
}}

QLabel.proActionButton {{ color: {p["text_muted"]}; }}

/* ---------- Details panel ---------- */
QFrame.proDetails {{
    background: {p["surface"]};
    border: 1px solid {p["border"]};
    border-radius: {t.border_radius(t.RADIUS_XL)};
}}

QLabel.proDetailsHeading {{
    color: {p["text_primary"]};
    font-size: {font_size(t.TYPE_HEADING_LG)};
    font-weight: {t.WEIGHT_EXTRA_BOLD};
    letter-spacing: -0.01em;
}}

QLabel.proDetailsSection {{
    color: {p["primary"]};
    font-size: {font_size(t.TYPE_OVERLINE)};
    font-weight: {t.WEIGHT_BOLD};
    text-transform: uppercase;
    letter-spacing: 0.1em;
    padding-top: {scale(t.SPACE_LG)}px;
    padding-bottom: {scale(t.SPACE_SM)}px;
}}

QLabel.proDetailsField {{
    color: {p["text_secondary"]};
    font-size: {font_size(t.TYPE_OVERLINE)};
    font-weight: {t.WEIGHT_MEDIUM};
}}

QLabel.proDetailsValue {{
    color: {p["text_primary"]};
    font-size: {font_size(t.TYPE_BODY_MD)};
    font-weight: {t.WEIGHT_MEDIUM};
}}

QFrame.proDivider {{
    background: {p["border"]};
    border: 0;
    height: {t.BORDER_HAIRLINE}px;
    max-height: {t.BORDER_HAIRLINE}px;
    margin: {scale(t.SPACE_MD)}px 0;
}}

/* ---------- Header ---------- */
QFrame.proHeader {{
    background: transparent;
    border: 0;
    padding: {t.padding(t.SPACE_MD, t.SPACE_XL, t.SPACE_MD, t.SPACE_XL)};
}}

QLabel.proBrand {{
    color: {p["text_primary"]};
    font-size: {font_size(t.TYPE_HEADING_LG)};
    font-weight: {t.WEIGHT_EXTRA_BOLD};
    letter-spacing: -0.02em;
}}

QLabel.proBrandSub {{
    color: {p["primary"]};
    font-size: {font_size(t.TYPE_CAPTION)};
    font-weight: {t.WEIGHT_MEDIUM};
    text-transform: uppercase;
    letter-spacing: 0.12em;
}}

/* ---------- Empty state ---------- */
QLabel.proEmpty {{
    color: {p["text_muted"]};
    font-size: {font_size(t.TYPE_BODY_MD)};
    font-weight: {t.WEIGHT_MEDIUM};
    background: transparent;
    qproperty-alignment: AlignCenter;
    padding: {scale(t.SPACE_XXL)}px;
}}

QLabel.proEmptySub {{
    color: {p["text_secondary"]};
    font-size: {font_size(t.TYPE_CAPTION)};
    font-weight: {t.WEIGHT_REGULAR};
    background: transparent;
    qproperty-alignment: AlignCenter;
    padding-top: {scale(t.SPACE_SM)}px;
}}

/* ---------- Glass panel ---------- */
QFrame.glassPanel {{
    background: {p["glass_bg"]};
    border: 1px solid {p["glass_border"]};
    border-radius: {t.border_radius(t.RADIUS_XL)};
}}

QFrame.glassCard {{
    background: {p["glass_bg"]};
    border: 1px solid {p["glass_border"]};
    border-radius: {t.border_radius(t.RADIUS_LG)};
}}

/* ---------- Download popup (floating progress panel) ---------- */
QDialog#downloadPopup {{
    background: {p["surface"]};
    border: 1px solid {p["border"]};
    border-radius: {t.border_radius(t.RADIUS_XL)};
}}

QDialog#downloadPopup > QWidget {{ background: transparent; }}

QWidget#popupTopBar {{
    background: {p["surface"]};
    border-bottom: 1px solid {p["border"]};
    border-top-left-radius: {t.border_radius(t.RADIUS_XL)};
    border-top-right-radius: {t.border_radius(t.RADIUS_XL)};
    padding: {t.padding(t.SPACE_MD, t.SPACE_LG, t.SPACE_MD, t.SPACE_LG)};
}}

QWidget#popupBody {{
    background: transparent;
    padding: {t.padding(t.SPACE_LG, t.SPACE_LG, t.SPACE_LG, t.SPACE_LG)};
}}

QWidget#popupMetrics {{
    background: transparent;
}}

QWidget#popupFooter {{
    background: transparent;
    padding: {t.padding(t.SPACE_MD, t.SPACE_LG, t.SPACE_MD, t.SPACE_LG)};
}}

QWidget#completionActions {{
    background: transparent;
}}

QWidget#popupCompleteBadge {{
    background: {p["success_bg"]};
    border: 1px solid {p["success_border"]};
    border-radius: {t.border_radius(t.RADIUS_LG)};
    padding: {t.padding(t.SPACE_MD, t.SPACE_LG, t.SPACE_MD, t.SPACE_LG)};
}}

QLabel#popupState[state="running"] {{ color: {p["primary"]}; }}
QLabel#popupState[state="complete"] {{ color: {p["success"]}; }}
QLabel#popupState[state="paused"] {{ color: {p["warning"]}; }}
QLabel#popupState[state="error"] {{ color: {p["error"]}; }}

/* ---------- Scrollbars ---------- */
QScrollBar:vertical, QScrollBar:horizontal {{
    background: transparent; border: 0; width: 8px; height: 8px; margin: 0;
}}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{
    background: {p["scroll_handle"]}; border-radius: 4px; min-height: 24px; min-width: 24px;
}}
QScrollBar::handle:hover {{ background: {p["scroll_handle_hover"]}; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{
    background: transparent; border: 0;
}}
"""


def component_styles(theme: Theme | None = None) -> str:
    """Return enterprise component stylesheet rules for the active theme."""
    if theme is None:
        theme = Theme(mode=current_theme())
    return _component_styles(theme)


# ---------------------------------------------------------------------------
# Main stylesheet
# ---------------------------------------------------------------------------


_DARK_TO_LIGHT_COLOUR_MAP: dict[str, str] = {
    "#0B1220": "#F1F5F9",
    "#111827": "#F8FAFC",
    "#131C2E": "#FFFFFF",
    "#182236": "#F8FAFC",
    "#1A263D": "#F8FAFC",
    "#0F172A": "#E2E8F0",
    "#1E293B": "#EEF2F6",
    "#23324D": "#E2E8F0",
    "#2D3F5E": "#CBD5E1",
    "#33486B": "#94A3B8",
    "#334155": "#CBD5E1",
    "#F8FAFC": "#0F172A",
    "#CBD5E1": "#475569",
    "#94A3B8": "#64748B",
    "#08203E": "#0F294A",
    "#02569B": "#0369A1",
    "#0088FF": "#0284C7",
    "#38BDF8": "#0284C7",
    "#0C4A6E": "#E0F2FE",
    "#0369A1": "#0284C7",
    "#064E3B": "#DCFCE7",
    "#34D399": "#15803D",
    "#10B981": "#15803D",
    "#451A03": "#FEF3C7",
    "#F59E0B": "#B45309",
    "#FBBF24": "#B45309",
    "#450A0A": "#FEE2E2",
    "#F87171": "#B91C1C",
    "#EF4444": "#B91C1C",
    "rgba(14, 165, 233, 0.14)": "rgba(2, 132, 199, 0.12)",
}

_LIGHT_COLOUR_PATTERN = re.compile(
    "|".join(re.escape(k) for k in sorted(_DARK_TO_LIGHT_COLOUR_MAP, key=len, reverse=True)),
    re.IGNORECASE,
)
_LIGHT_LOOKUP = {k.lower(): v for k, v in _DARK_TO_LIGHT_COLOUR_MAP.items()}


def _apply_light_palette(stylesheet: str) -> str:
    """Translate canonical Midnight Navy tokens to the Enterprise Light palette."""
    return _LIGHT_COLOUR_PATTERN.sub(
        lambda m: _LIGHT_LOOKUP.get(m.group(0).lower(), m.group(0)),
        stylesheet,
    )


def build_stylesheet(mode: Mode | None = None, theme: Theme | None = None) -> str:
    """Render the complete Aurelia enterprise stylesheet for the active theme."""
    from download_manager.resources import resource_path

    qss_path = resource_path("download_manager", "ui", "styles.qss")
    try:
        stylesheet = qss_path.read_text(encoding="utf-8")
    except OSError as exc:
        logger.error("Failed to load styles.qss from %s: %s", qss_path, exc)
        return ""
    if not stylesheet.strip():
        logger.error(
            "styles.qss at %s is empty; the application will run with unstyled Qt widgets",
            qss_path,
        )
        return ""
    resolved = _resolve_mode(theme.mode if theme is not None else mode)
    if resolved == "light":
        stylesheet = _apply_light_palette(stylesheet)
    return re.sub(
        r"(?<![\w.])(\d+)px\b",
        lambda match: f"{scale(int(match.group(1)))}px",
        stylesheet,
    )


# ---------------------------------------------------------------------------
# Compatibility aliases (legacy names used elsewhere in the codebase)
# ---------------------------------------------------------------------------


# Aurelia "3uTools Midnight" palette: Deep Midnight Navy canvas, cobalt/azure
# accents, elevated slate cards, and bright semantic states. The legacy LIGHT_*
# names are kept so existing imports and the stylesheet traceability tests keep
# working, but their values now resolve to the dark mockup palette.
LIGHT_BG = "#0B1220"
LIGHT_SURFACE = "#131C2E"
LIGHT_TEXT = "#F8FAFC"
LIGHT_TEXT_SECONDARY = "#CBD5E1"
LIGHT_TEXT_MUTED = "#94A3B8"
LIGHT_BORDER = "#23324D"
LIGHT_BORDER_STRONG = "#2D3F5E"
LIGHT_INPUT_BG = "#1A263D"
LIGHT_ACCENT = "#0088FF"
LIGHT_ACCENT_HOVER = "#0369A1"
LIGHT_ACCENT_PRESSED = "#075985"
LIGHT_ACCENT_BRIGHT = "#38BDF8"
LIGHT_ACCENT_RGB = "0, 136, 255"
LIGHT_WHITE_RGB = "255, 255, 255"
LIGHT_SUCCESS = "#10B981"
LIGHT_SUCCESS_BG = "#064E3B"
LIGHT_WARNING = "#F59E0B"
LIGHT_WARNING_BG = "#451A03"
LIGHT_ERROR = "#F87171"
LIGHT_ERROR_BG = "#450A0A"
LIGHT_SELECTION = "#0369A1"
ENTERPRISE_CANVAS = "#0B1220"
ENTERPRISE_CARD_BORDER = "#23324D"
ENTERPRISE_DANGER = "#F87171"
ENTERPRISE_INFO_BG = "#0369A1"
ENTERPRISE_SUCCESS = "#10B981"
ENTERPRISE_HEADER_ACTIVE = "rgba(255, 255, 255, 0.22)"
ENTERPRISE_HEADER_HOVER = "rgba(255, 255, 255, 0.10)"
ENTERPRISE_WHITE = "#FFFFFF"
ENTERPRISE_SLATE = "#1E293B"
ENTERPRISE_INPUT_BORDER = "#2D3F5E"
ENTERPRISE_MUTED_BORDER = "#94A3B8"
ENTERPRISE_CANVAS_RAISED = "#0F172A"
ENTERPRISE_FOCUSED_BORDER = "#38BDF8"

ACCENT = LIGHT_ACCENT
ACCENT_LIGHT = LIGHT_ACCENT_BRIGHT
ACCENT_DARK = LIGHT_ACCENT_HOVER
ACCENT_RGB = LIGHT_ACCENT_RGB
TEXT_PRIMARY = LIGHT_TEXT
TEXT_SECONDARY = LIGHT_TEXT_SECONDARY
TEXT_MUTED = LIGHT_TEXT_MUTED
SUCCESS = LIGHT_SUCCESS
WARNING = LIGHT_WARNING
ERROR = LIGHT_ERROR
INPUT_BG = LIGHT_INPUT_BG
INPUT_BORDER = LIGHT_BORDER_STRONG
PROGRESS_BG = LIGHT_BORDER

SCROLL_HANDLE = "rgba(71, 85, 105, 0.34)"
SCROLL_HANDLE_HOVER = "rgba(71, 85, 105, 0.65)"

TYPE_HEADING_LG = 20
TYPE_HEADING_MD = 16
TYPE_HEADING_SM = 13
TYPE_BODY_LG = 14
TYPE_BODY_MD = 13
TYPE_BODY_SM = 12
TYPE_CAPTION = 11
TYPE_OVERLINE = 9

SPACE_XS = 4
SPACE_SM = 8
SPACE_MD = 12
SPACE_LG = 16
SPACE_XL = 20
SPACE_XXL = 24

RADIUS_SM = 6
RADIUS_MD = 10
RADIUS_LG = 14
RADIUS_XL = 20

BORDER_HAIRLINE = 1
BORDER_STANDARD = 2

INPUT_HEIGHT = 40
BUTTON_HEIGHT = 40
BUTTON_LG_HEIGHT = 48
ROW_HEIGHT = 46

SHADOW_LIGHT = "rgba(0, 0, 0, 0.25)"
SHADOW_MEDIUM = "rgba(0, 0, 0, 0.35)"
SHADOW_HEAVY = "rgba(0, 0, 0, 0.45)"

DASH_CANVAS = LIGHT_BG
DASH_INK = LIGHT_TEXT
DASH_SECONDARY = LIGHT_TEXT_SECONDARY
DASH_BORDER = LIGHT_BORDER
DASH_BORDER_HOVER = LIGHT_BORDER_STRONG
DASH_DISABLED = LIGHT_TEXT_MUTED
DASH_FIELD = "#F1F5F9"
DASH_FOREST = "#0D3B2E"
DASH_HEADER_END = "#092821"
DASH_MINT = "#A7C4BC"
DASH_SIDEBAR_ACTIVE = "rgba(255, 255, 255, 0.14)"
DASH_SIDEBAR_DIVIDER = "rgba(255, 255, 255, 0.12)"
DASH_EMERALD = "#10B981"
DASH_EMERALD_HOVER = "#047857"
DASH_EMERALD_SOFT = "#DCFCE7"
DASH_TEAL_SOFT = "#F0FDFA"
DASH_SKY_SOFT = "#E0F2FE"
DASH_SLATE_SOFT = "#F8FAFC"

LIGHT_SURFACE_ALT = "#FAFAFA"
LIGHT_CANVAS = "#EEF2F6"
LIGHT_SELECTION_STRONG = "#DDEEFF"
LIGHT_SURFACE_DARK = "#1E293B"
LIGHT_BORDER_DARK = "#334155"
LIGHT_TEXT_MID = "#64748B"
LIGHT_SUCCESS_BRIGHT = "#34D399"
LIGHT_SUCCESS_DEEP = "#15803D"
LIGHT_SUCCESS_TEXT = "#059669"
LIGHT_WARNING_BRIGHT = "#FBBF24"
LIGHT_WARNING_TEXT = "#B45309"
LIGHT_WARNING_BORDER = "#FCD34D"
LIGHT_ERROR_BRIGHT = "#F87171"
LIGHT_ERROR_TEXT = "#B91C1C"
LIGHT_ERROR_BORDER = "#FECACA"
LIGHT_ERROR_BORDER_HOVER = "#FCA5A5"
LIGHT_ERROR_SURFACE = "#FEF2F2"

# Card background alias expected by tests and legacy callers.
CARD_BG = LIGHT_SURFACE

# Additional compatibility aliases used by other modules.
SURFACE_SUNKEN = LIGHT_BG
SURFACE_RAISED = LIGHT_SURFACE
SURFACE_HOVER = "#F1F5F9"
LIGHT_SURFACE_RAISED = "#F1F5F9"
CARD_BORDER = LIGHT_BORDER
CARD_BORDER_NESTED = LIGHT_BORDER
SURFACE_ELEVATED = LIGHT_SURFACE
ACCENT_GRADIENT = "qlineargradient(x: 0, y: 0, x1: 1, y1: 0, stop: 0 #0284C7, stop: 1 #0369A1)"
ON_ACCENT = "#FFFFFF"
TEXT_SECONDARY_RGB = "71, 85, 105"
SUCCESS_RGB = "16, 185, 129"
WARNING_RGB = "245, 158, 11"
ERROR_RGB = "239, 68, 68"
INPUT_FOCUS_BORDER = "rgba(2, 132, 199, 0.75)"
INPUT_DISABLED_BG = "#F1F5F9"
PROGRESS_RUNNING = "qlineargradient(x: 0, y: 0, x1: 1, y1: 0, stop: 0 #0EA5E9, stop: 1 #0284C7)"
PROGRESS_COMPLETE = "qlineargradient(x: 0, y: 0, x1: 1, y1: 0, stop: 0 #34D399, stop: 1 #10B981)"
PROGRESS_ERROR = "qlineargradient(x: 0, y: 0, x1: 1, y1: 0, stop: 0 #F87171, stop: 1 #EF4444)"
PROGRESS_PAUSED = "qlineargradient(x: 0, y: 0, x1: 1, y1: 0, stop: 0 #FBBF24, stop: 1 #F59E0B)"
EMPTY_TEXT = LIGHT_TEXT_MUTED

# Glassmorphism compatibility aliases.
GLASS_BG = "rgba(255, 255, 255, 0.65)"
GLASS_BG_DEEP = "#F1F5F9"
GLASS_BORDER = "rgba(255, 255, 255, 0.4)"
GLASS_BORDER_HOVER = "rgba(2, 132, 199, 0.45)"
GLASS_BORDER_FOCUS = "rgba(2, 132, 199, 0.65)"
GLASS_SHADOW = "rgba(0, 0, 0, 0.25)"
GLASS_INPUT_BG = "#FFFFFF"
GLASS_INPUT_BORDER = "rgba(255, 255, 255, 0.12)"
GLASS_INPUT_BORDER_FOCUS = "rgba(2, 132, 199, 0.6)"
GLASS_INPUT_FOCUS_BG = "#FFFFFF"
GLASS_BUTTON_PRIMARY = "rgba(2, 132, 199, 0.85)"
GLASS_BUTTON_PRIMARY_HOVER = "rgba(2, 132, 199, 0.9)"
GLASS_BUTTON_SECONDARY = "rgba(255, 255, 255, 0.08)"
GLASS_BUTTON_SECONDARY_HOVER = "rgba(255, 255, 255, 0.16)"
GLASS_BUTTON_TEXT = "#ffffff"
GLASS_BUTTON_TEXT_MUTED = "rgba(255, 255, 255, 0.7)"
GLASS_HEADER_GRADIENT = (
    "qlineargradient(x: 0, y: 0, x1: 0, y1: 1, "
    "stop: 0 rgba(255, 255, 255, 0.16), stop: 1 rgba(255, 255, 255, 0.04))"
)
GLASS_OVERLAY_GRADIENT = (
    "qlineargradient(x: 0, y: 0, x1: 1, y1: 1, stop: 0 #0284C7, stop: 0.5 #0284C7, stop: 1 #0369A1)"
)

# Popup compatibility aliases.
POPUP_BG = "#FFFFFF"
POPUP_BORDER = "rgba(2, 132, 199, 0.5)"
POPUP_BORDER_HOVER = "rgba(2, 132, 199, 0.75)"
POPUP_SHADOW = "rgba(0, 0, 0, 0.6)"
POPUP_RADIUS = 16
POPUP_ACCENT_STOP = "rgba(2, 132, 199, 0.2)"
POPUP_HEADER_GRADIENT = (
    "qlineargradient(x: 0, y: 0, x1: 1, y1: 0, "
    "stop: 0 rgba(2, 132, 199, 0.25), stop: 1 rgba(2, 132, 199, 0.12))"
)

# Menu/toolbar/tab/tooltip compatibility aliases.
MENU_BG = "#FFFFFF"
MENU_BORDER = "#E2E8F0"
MENU_ITEM_HOVER = "rgba(2, 132, 199, 0.14)"
MENU_ITEM_DISABLED = "#94A3B8"
MENU_SEPARATOR = "#E2E8F0"
MENUBAR_BG = "#FFFFFF"
TAB_PANEL_BG = "#F1F5F9"
TAB_INACTIVE_BG = "#F1F5F9"
TAB_INACTIVE_TEXT = "#475569"
INDICATOR_BG = "#FFFFFF"
INDICATOR_BORDER = "#CBD5E1"
INDICATOR_BORDER_DISABLED = "rgba(71, 85, 105, 0.3)"
TOOLTIP_BG = "#1E293B"
TOOLTIP_BORDER = "rgba(2, 132, 199, 0.45)"
TOOLBAR_SEPARATOR = "#E2E8F0"
TOOLTIP_TEXT = "#FFFFFF"

# ---------------------------------------------------------------------------
# 3uTools Midnight dark palette — canonical mockup tokens
# ---------------------------------------------------------------------------
# Every colour the dark stylesheet emits is declared here so the stylesheet
# traceability test (every literal must come from a module constant) keeps
# passing. Names are grouped by the surface they paint.

# Canvas & header gradient
MIDNIGHT_NAVY = "#0B1220"
HEADER_GRADIENT_START = "#08203E"
HEADER_GRADIENT_MID = "#02569B"
HEADER_GRADIENT_END = "#0088FF"
COBALT_BLUE = "#0088FF"
AZURE_SKY = "#38BDF8"
DEEP_BLUE = "#2563EB"
HOVER_BLUE = "#0369A1"
PRESSED_BLUE = "#075985"

# Elevated surfaces & inputs
CARD_SURFACE = "#131C2E"
INPUT_SURFACE = "#1A263D"
SUNKEN_SURFACE = "#0F172A"
SLATE_900 = "#0F172A"
SLATE_800 = "#1E293B"
SLATE_700 = "#334155"
DEEP_PANEL = "#111827"
METADATA_CARD = "#182236"
DROPZONE_INNER = "#0F172A"

# Borders & dividers
BORDER_SOFT = "#23324D"
BORDER_MID = "#2D3F5E"
BORDER_BLUE = "#33486B"
BORDER_DASH_BLUE = "#2563EB"
DIVIDER_SLATE = "#1E293B"

# Text
TEXT_BRIGHT = "#F8FAFC"
TEXT_WHITE = "#FFFFFF"
TEXT_SECONDARY_DARK = "#CBD5E1"
TEXT_MUTED_DARK = "#94A3B8"
TEXT_CYAN = "#38BDF8"

# Semantic states
EMERALD_GREEN = "#10B981"
EMERALD_BRIGHT = "#34D399"
EMERALD_DEEP = "#059669"
EMERALD_SOFT_BG = "#064E3B"
SOFT_RED = "#F87171"
RED_DEEP = "#B91C1C"
RED_SOFT_BG = "#450A0A"
AMBER_WARN = "#F59E0B"
AMBER_SOFT_BG = "#451A03"
PALE_RED_BORDER = "#FECACA"
MINT_SOFT_BG = "#DCFCE7"
AMBER_PALE_BG = "#FEF3C7"
SKY_PALE_BG = "#E0F2FE"

# Translucent overlays (composed from *_RGB tokens above)
GLASS_WHITE_22 = "rgba(255, 255, 255, 0.22)"
GLASS_WHITE_10 = "rgba(255, 255, 255, 0.10)"
TELEMETRY_CARD_BG = "rgba(11, 18, 32, 0.45)"
TELEMETRY_CARD_BORDER = "rgba(56, 189, 248, 0.35)"
ROW_SELECTED_HIGHLIGHT = "rgba(14, 165, 233, 0.14)"

# RGB triples for the translucent overlays above
NAVY_RGB = "11, 18, 32"
AZURE_RGB = "56, 189, 248"
SKY_RGB = "14, 165, 233"

# Additional Midnight & Enterprise Light tokens
DARK_BADGE_RUNNING_BG = "#0C4A6E"
LIGHT_MODE_HEADER_START = "#0F294A"
LIGHT_MODE_ERROR_BG = "#FEE2E2"
LIGHT_MODE_SELECTED_BG = "rgba(2, 132, 199, 0.12)"
LIGHT_MODE_PRIMARY_HOVER = "#0EA5E9"
LIGHT_MODE_SUCCESS_BORDER = "#86EFAC"
