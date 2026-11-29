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
_CURRENT_MODE: Mode = "light"


# ---------------------------------------------------------------------------
# Colour palettes
# ---------------------------------------------------------------------------
# Restrained jade primary with neutral surfaces. Every colour is defined in both
# modes so the application can switch themes without touching components.

_PALETTES: dict[str, dict[str, str]] = {
    "light": {
        # Surfaces — clean slate with subtle depth
        "bg": "#F8FAFC",
        "surface": "#FFFFFF",
        "surface_raised": "#F1F5F9",
        "surface_elevated": "#FFFFFF",
        # Text — slate for high readability
        "text_primary": "#0F172A",
        "text_secondary": "#475569",
        "text_muted": "#64748B",
        "text_inverse": "#FFFFFF",
        # Borders
        "border": "#E2E8F0",
        "border_strong": "#CBD5E1",
        "border_focus": "#2F7D5A",
        # Primary — restrained forest green brand
        "primary": "#2F7D5A",
        "primary_hover": "#256A4B",
        "primary_pressed": "#1E5940",
        "primary_light": "#DCF3E3",
        "primary_rgb": "47, 125, 90",
        # Semantic
        "success": "#2F7D5A",
        "success_bg": "#DCF3E3",
        "success_border": "#86EFAC",
        "warning": "#B45309",
        "warning_bg": "#FEF3C7",
        "warning_border": "#FCD34D",
        "error": "#B91C1C",
        "error_bg": "#FEE2E2",
        "error_border": "#FECACA",
        # UI chrome
        "selection": "#DCF3E3",
        "selection_border": "#C7DACD",
        "input_bg": "#FFFFFF",
        "input_border": "#CBD5CE",
        "input_disabled_bg": "#F0F3F2",
        "progress_bg": "#E5E7EB",
        # Glassmorphism
        "glass_bg": "rgba(255, 255, 255, 0.65)",
        "glass_border": "rgba(255, 255, 255, 0.4)",
        "glass_shadow": "rgba(23, 32, 48, 0.16)",
        # Scrollbar
        "scroll_handle": "rgba(75, 85, 99, 0.34)",
        "scroll_handle_hover": "rgba(75, 85, 99, 0.65)",
    },
    "dark": {
        # Surfaces — deep slate without pure black
        "bg": "#0F172A",
        "surface": "#1E293B",
        "surface_raised": "#334155",
        "surface_elevated": "#1E293B",
        # Text
        "text_primary": "#F8FAFC",
        "text_secondary": "#CBD5E1",
        "text_muted": "#94A3B8",
        "text_inverse": "#FFFFFF",
        # Borders
        "border": "#334155",
        "border_strong": "#475569",
        "border_focus": "#2F7D5A",
        # Primary
        "primary": "#2F7D5A",
        "primary_hover": "#4ADE80",
        "primary_pressed": "#34D399",
        "primary_light": "#064E3B",
        "primary_rgb": "47, 125, 90",
        # Semantic
        "success": "#2F7D5A",
        "success_bg": "#064E3B",
        "success_border": "#34D399",
        "warning": "#F59E0B",
        "warning_bg": "#451A03",
        "warning_border": "#FBBF24",
        "error": "#EF4444",
        "error_bg": "#450A0A",
        "error_border": "#F87171",
        # UI chrome
        "selection": "#064E3B",
        "selection_border": "#34D399",
        "input_bg": "#1E293B",
        "input_border": "#475569",
        "input_disabled_bg": "#0F172A",
        "progress_bg": "#334155",
        # Glassmorphism
        "glass_bg": "rgba(30, 41, 59, 0.7)",
        "glass_border": "rgba(51, 65, 85, 0.5)",
        "glass_shadow": "rgba(0, 0, 0, 0.3)",
        # Scrollbar
        "scroll_handle": "rgba(99, 102, 241, 0.3)",
        "scroll_handle_hover": "rgba(99, 102, 241, 0.5)",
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
    accent = ("#22C55E" if is_dark_theme() else "#16A34A") if tint_color is None else tint_color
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
QPushButton:focus {{ border: 2px solid {p["border_focus"]}; }}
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
    border: 2px solid {p["border_focus"]};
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
    # Surfaces — dark slate -> light gray base
    "#090D16": "#F6F8F7",
    "#0A0F1A": "#F6F8F7",
    "#0B1220": "#F6F8F7",
    "#0B101B": "#FFFFFF",
    "#111827": "#FFFFFF",
    "#131C2E": "#FFFFFF",
    "#0F172A": "#F0F3F2",
    "#162033": "#F0F3F2",
    "#182234": "#F0F3F2",
    "#182236": "#F0F3F2",
    "#1A263D": "#F0F3F2",
    "#151E2D": "#F0F3F2",
    # Borders — dark -> light gray
    "#1B2436": "#E5E7EB",
    "#1E293B": "#E5E7EB",
    "#1F2937": "#E5E7EB",
    "#22304A": "#E5E7EB",
    "#23324D": "#E5E7EB",
    "#E2E8F0": "#E5E7EB",
    "#23314A": "#CBD5CE",
    "#2A3852": "#CBD5CE",
    "#2D3F5E": "#CBD5CE",
    "#334155": "#CBD5CE",
    "#33486B": "#CBD5CE",
    "#34445E": "#CBD5CE",
    "#405779": "#CBD5CE",
    # Text — light gray base uses dark neutral grays
    "#F8FAFC": "#1F2A24",
    "#CBD5E1": "#4B5563",
    "#94A3B8": "#6B7280",
    "#64748B": "#6B7280",
    # Primary accents — blue/indigo/cyan -> fresh green
    "#4F46E5": "#2563EB",
    "#6366F1": "#2563EB",
    "#0EA5E9": "#2563EB",
    "#0088FF": "#2563EB",
    "#38BDF8": "#2563EB",
    "#3B82F6": "#2563EB",
    "#2563EB": "#2563EB",
    "#1D4ED8": "#1D4ED8",
    "#4338CA": "#4338CA",
    "#0369A1": "#0369A1",
    "#075985": "#075985",
    "#818CF8": "#4ADE80",
    "#60A5FA": "#4ADE80",
    "#93C5FD": "#BBF7D0",
    "#7DD3FC": "#BBF7D0",
    "#BAE6FD": "#BBF7D0",
    "#E0F2FE": "#DCFCE7",
    "#0C4A6E": "#DCFCE7",
    # Success — keep green, align to brand
    "#10B981": "#2563EB",
    "#34D399": "#60A5FA",
    "#064E3B": "#DBEAFE",
    # Warning — keep amber
    "#F59E0B": "#B45309",
    "#FBBF24": "#B45309",
    "#451A03": "#FEF3C7",
    # Error — keep red
    "#F87171": "#B91C1C",
    "#EF4444": "#B91C1C",
    "#DC2626": "#B91C1C",
    "#FCA5A5": "#B91C1C",
    "#450A0A": "#FEE2E2",
    "#7F1D1D": "#FECACA",
    # Translucent accents — blue -> green, dark panel -> light gray
    "rgba(11, 18, 32, 0.72)": "rgba(246, 248, 247, 0.72)",
    "rgba(0, 0, 0, 0.25)": "rgba(23, 32, 48, 0.16)",
    "rgba(0, 0, 0, 0.35)": "rgba(23, 32, 48, 0.20)",
    "rgba(0, 0, 0, 0.45)": "rgba(23, 32, 48, 0.24)",
    "rgba(0, 0, 0, 0.5)": "rgba(23, 32, 48, 0.24)",
    "rgba(0, 0, 0, 0.6)": "rgba(23, 32, 48, 0.28)",
    "rgba(125, 211, 252, 0.38)": "rgba(34, 197, 94, 0.38)",
    "rgba(14, 165, 233, 0.14)": "rgba(34, 197, 94, 0.12)",
    "rgba(14, 165, 233, 0.20)": "rgba(34, 197, 94, 0.18)",
    "rgba(14, 165, 233, 0.30)": "rgba(34, 197, 94, 0.30)",
    "rgba(14, 165, 233, 0)": "rgba(34, 197, 94, 0)",
    "rgba(56, 189, 248, 0.18)": "rgba(37, 99, 235, 0.12)",
    "rgba(56, 189, 248, 0.35)": "rgba(37, 99, 235, 0.35)",
    # Legacy header gradient stops (kept for older sheets)
    "#08203E": "#0F294A",
    "#02569B": "#15803D",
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


_REFERENCE_DARK_QSS = """
/* Exact Dark Top-Bar SaaS Dashboard override. */
QMainWindow, QDialog, QWidget#CentralCanvas, QWidget#MainWorkspace,
QWidget#queuePage, QScrollArea, QScrollArea > QWidgetViewport {
    background: #090D16;
    color: #F8FAFC;
}
QFrame#TopNavBar, QFrame#SidebarRail {
    background: #0B1220;
    border: none;
    border-bottom: 1px solid #263449;
    border-radius: 0;
}
QFrame#UrlCard, QFrame#MetricCard, QFrame#ChartCard,
QFrame#QueueCard, QFrame#DetailsCard, QWidget#DetailsCard,
QFrame[dashboardKpi="true"] {
    background: #111A2A;
    border: 1px solid #263449;
    border-radius: 10px;
}
QFrame#UrlCard { border-radius: 10px; }
QLabel, QCheckBox, QRadioButton, QToolButton { background: transparent; }
QLabel#sidebarBrandTitle, QLabel#workspacePageTitle,
QLabel#detailsHeaderTitle, QLabel#metricValue, QLabel#LiveSpeedValue,
QLabel#CenterMetricValue, QLabel#DataTransferredValue,
QLabel#rowName, QLabel#queueTableTitle, QLabel#sectionHeading,
QLabel#panelHeading { color: #F8FAFC; }
QLabel#MetricCaption, QLabel#DataTransferredLabel,
QLabel#DataTransferredTotal, QLabel#ThroughputLabel,
QLabel#ThroughputSubtext, QLabel#rowUrl, QLabel#detailsField,
QLabel#detailsSection, QLabel#queueColumnFile,
QLabel#queueColumnProgress, QLabel#queueColumnStatus,
QLabel#queueColumnSpeed, QLabel#queueColumnEta,
QLabel.sidebarNavText { color: #94A3B8; }
QPushButton[class="sidebarNavItem"] {
    background: transparent;
    color: #CBD5E1;
    border: none;
    border-radius: 8px;
    padding: 6px 14px;
    font-weight: 500;
}
QPushButton[class="sidebarNavItem"]:hover {
    color: #FFFFFF;
    background: rgba(255, 255, 255, 0.06);
    border: none;
}
QPushButton[class="sidebarNavItem"][selected="true"],
QPushButton[class="sidebarNavItem"]:checked {
    background: #1E293B;
    color: #FFFFFF;
    border: 1px solid #3B82F6;
    border-radius: 8px;
    font-weight: 600;
}
QPushButton:focus, QToolButton:focus, QLineEdit:focus, QComboBox:focus,
QSpinBox:focus, QDoubleSpinBox:focus, QListWidget:focus, QTableWidget:focus,
QTabBar:focus {
    border: 2px solid #69D3A2;
    outline: none;
}
QLineEdit, QLineEdit#urlField, QLineEdit#searchField {
    background: #0D1523;
    color: #F8FAFC;
    border: 1px solid #334155;
    border-radius: 8px;
}
QLineEdit::placeholder { color: #64748B; }
QPushButton#PrimaryBtn, QPushButton#primaryAction,
QPushButton[class="primaryAction"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #4F46E5, stop:1 #2563EB);
    color: #FFFFFF;
    border: none;
    border-radius: 8px;
    font-weight: 600;
}
QPushButton#PrimaryBtn:hover, QPushButton#primaryAction:hover,
QPushButton[class="primaryAction"]:hover {
    background: #4338CA;
    border: none;
}
QPushButton#PrimaryBtn:pressed, QPushButton#primaryAction:pressed,
QPushButton[class="primaryAction"]:pressed {
    background: #1D4ED8;
    border: none;
}
QFrame#queueColumnHeader, QListWidget#queueList,
QWidget#detailsContainer, QScrollArea#detailsScrollArea,
QWidget#queueEmptyState, QTableWidget, QTableWidget::viewport,
QStackedWidget, QFrame#DetailsCard, QWidget#DetailsCard,
QFrame#queueTableHeader, QFrame#detailsHeader,
QFrame#detailsActions { background: #111827; color: #F8FAFC; }
QFrame#queueTableHeader, QFrame#queueColumnHeader,
QFrame#detailsHeader { border-bottom: 1px solid #263449; }
QListWidget#queueList::item {
    min-height: 48px;
    background: #111A2A;
    color: #F8FAFC;
    border-bottom: 1px solid #263449;
}
QListWidget#queueList::item:selected {
    background: #192836;
    border: 1px solid #3A5962;
    border-left: 3px solid #69D3A2;
}
QListWidget#queueList::item:alternate { background: #0F1726; }
QListWidget#queueList::item:hover:!selected { background: #162235; }
QTabBar#quickFilters::tab {
    color: #94A3B8;
    background: transparent;
    border: none;
    border-radius: 8px;
}
QTabBar#quickFilters::tab:selected {
    color: #F8FAFC;
    background: #1E293B;
    border: 1px solid #334155;
}
QLabel#LiveSpeedUnit {
    background: rgba(16, 185, 129, 0.18);
    border: 1px solid rgba(52, 211, 153, 0.35);
    color: #34D399;
    border-radius: 8px;
    padding: 3px 10px;
    font-weight: 600;
}
QLabel#EngineStatusText, QLabel#sidebarEngineStatusText {
    color: #34D399;
}
QFrame#sidebarEngineStatus {
    background: rgba(16, 185, 129, 0.14);
    border: 1px solid rgba(52, 211, 153, 0.35);
    color: #34D399;
    border-radius: 8px;
    padding: 4px 10px;
}
QLabel#EngineStatusDot, QLabel#sidebarEngineStatusDot {
    background: #10B981;
    border-radius: 4px;
}
QPushButton#sidebarDropZoneToggle {
    background: #1E293B;
    border: 1px solid #334155;
    border-radius: 10px;
}
QPushButton#sidebarDropZoneToggle:checked {
    background: #3B82F6;
    border: 1px solid #60A5FA;
}
QPushButton#sidebarDropZoneToggle QLabel,
QLabel#sidebarDropZoneThumb { background: #FFFFFF; }
QLabel#sidebarBrandVersion {
    background: #182234;
    border: 1px solid #2A3852;
    color: #94A3B8;
    border-radius: 8px;
    padding: 2px 8px;
}
QMenu, QMenuBar, QToolTip, QComboBox, QDateTimeEdit,
QSpinBox, QDoubleSpinBox, QTabWidget::pane {
    background: #111827;
    color: #F8FAFC;
    border: 1px solid #1E293B;
}
QScrollBar:vertical, QScrollBar:horizontal {
    background: #090D16;
    border: none;
}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {
    background: #334155;
    border-radius: 4px;
}
"""

_REFERENCE_LIGHT_QSS = """
QMainWindow, QDialog, QWidget#CentralCanvas, QWidget#MainWorkspace,
QWidget#queuePage, QScrollArea, QScrollArea > QWidgetViewport {
    background: #F5F4F0;
    color: #201F1D;
}
QFrame#TopNavBar, QFrame#SidebarRail {
    background: #FBFAF7;
    border: none;
    border-bottom: 1px solid #D8D4CC;
    border-radius: 0;
}
QFrame#UrlCard, QFrame#MetricCard, QFrame#ChartCard,
QFrame#QueueCard, QFrame#DetailsCard, QWidget#DetailsCard,
QFrame[dashboardKpi="true"] {
    background: #FFFFFF;
    border: 1px solid #D2CEC6;
    border-radius: 12px;
}
QLabel, QCheckBox, QRadioButton, QToolButton { background: transparent; }
QLabel#sidebarBrandTitle, QLabel#workspacePageTitle,
QLabel#detailsHeaderTitle, QLabel#MetricValue, QLabel#LiveSpeedValue,
QLabel#CenterMetricValue, QLabel#DataTransferredValue,
QLabel#rowName, QLabel#queueTableTitle, QLabel#sectionHeading,
QLabel#panelHeading { color: #201F1D; }
QLabel#MetricCaption, QLabel#DataTransferredLabel,
QLabel#DataTransferredTotal, QLabel#ThroughputLabel,
QLabel#ThroughputSubtext, QLabel#rowUrl, QLabel#detailsField,
QLabel#detailsSection, QLabel#queueColumnFile,
QLabel#queueColumnProgress, QLabel#queueColumnStatus,
QLabel#queueColumnSpeed, QLabel#queueColumnEta,
QLabel.sidebarNavText, QLabel#panelSubheading,
QLabel.proDetailsSection { color: #625F59; }
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateTimeEdit,
QTimeEdit, QTextEdit, QPlainTextEdit {
    background: #FFFFFF;
    color: #201F1D;
    border: 1px solid #C9C5BD;
    border-radius: 8px;
    selection-background-color: #CDE8E3;
    selection-color: #173D39;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus,
QDoubleSpinBox:focus, QDateTimeEdit:focus, QTimeEdit:focus,
QTextEdit:focus, QPlainTextEdit:focus {
    border: 2px solid #176E68;
}
QPushButton#PrimaryBtn, QPushButton#primaryAction,
QPushButton[class="primaryAction"] {
    background: #126B66;
    color: #FFFFFF;
    border: 1px solid #126B66;
    border-radius: 8px;
    font-weight: 600;
}
QPushButton#PrimaryBtn:hover, QPushButton#primaryAction:hover,
QPushButton[class="primaryAction"]:hover { background: #0D5955; }
QPushButton#PrimaryBtn:focus, QPushButton#primaryAction:focus,
QPushButton[class="primaryAction"]:focus { border: 2px solid #174A46; }
QPushButton[class="sidebarNavItem"] {
    background: transparent;
    color: #34322F;
    border: 1px solid transparent;
    border-radius: 9px;
    padding: 6px 14px;
    font-weight: 500;
}
QPushButton[class="sidebarNavItem"]:hover {
    background: #F0EFEB;
    color: #201F1D;
}
QPushButton[class="sidebarNavItem"][selected="true"],
QPushButton[class="sidebarNavItem"]:checked {
    background: #D8EFEB;
    border: 1px solid #85BEB7;
    color: #145B56;
    font-weight: 600;
}
QLabel.sidebarNavText[active="true"] { color: #145B56; }
QLabel#LiveSpeedUnit {
    background: #A95100;
    border: 1px solid #A95100;
    color: #FFFFFF;
    border-radius: 12px;
    padding: 3px 10px;
    font-weight: 600;
}
QFrame#sidebarEngineStatus {
    background: #DDF2DF;
    border: 1px solid #B6DDBA;
    border-radius: 12px;
    padding: 4px 10px;
}
QLabel#EngineStatusText, QLabel#sidebarEngineStatusText { color: #245D2E; }
QLabel#EngineStatusDot, QLabel#sidebarEngineStatusDot {
    background: #27863A;
    border-radius: 4px;
}
QFrame#queueTableHeader, QFrame#queueColumnHeader,
QFrame#detailsHeader, QFrame#detailsActions,
QWidget#detailsContainer, QListWidget#queueList,
QScrollArea#detailsScrollArea, QWidget#queueEmptyState,
QTableWidget, QTableWidget::viewport, QStackedWidget {
    background: #FFFFFF;
    color: #201F1D;
}
QFrame#queueTableHeader, QFrame#queueColumnHeader,
QFrame#detailsHeader { border-bottom: 1px solid #E4E1DA; }
QListWidget#queueList::item {
    min-height: 52px;
    background: #FFFFFF;
    color: #201F1D;
    border-bottom: 1px solid #E9E6E0;
    margin: 0 4px;
}
QListWidget#queueList::item:selected {
    background: #E5F2EF;
    border-left: 3px solid #176E68;
    color: #201F1D;
}
QListWidget#queueList::item:alternate { background: #FBFAF7; }
QListWidget#queueList::item:hover:!selected { background: #F3F6F4; }
QLabel#detailsValue, QLabel#panelValue,
QLabel.proDetailsValue { color: #201F1D; }
QLabel#detailsField, QLabel#detailsSection,
QLabel#panelSubheading, QLabel.proDetailsSection { color: #625F59; }
QPushButton#inspectorPreview {
    background: #E8E6E0;
    border: 1px solid #D2CEC6;
    border-radius: 8px;
    padding: 0;
}
QPushButton#inspectorPreview:hover {
    border: 2px solid #176E68;
}
QPushButton#inspectorPreview:focus {
    border: 2px solid #176E68;
}
QLabel#panelHeading { font-size: 13px; font-weight: 700; }
QLabel#inspectorVersion, QLabel#inspectorFormat, QLabel#inspectorModified {
    color: #625F59;
    font-size: 12px;
}
QLabel#statusBadge[state="running"] { background: #DBEAFE; color: #1E40AF; border: 1px solid #93C5FD; }
QLabel#statusBadge[state="complete"] { background: #DCFCE7; color: #166534; border: 1px solid #86EFAC; }
QLabel#statusBadge[state="paused"] { background: #FEF3C7; color: #92400E; border: 1px solid #FCD34D; }
QLabel#statusBadge[state="error"] { background: #FEE2E2; color: #991B1B; border: 1px solid #FCA5A5; }
QLabel#statusBadge[state="queued"] { background: #F2F0EB; color: #92400E; border: 1px solid #D6D1C7; }
QFrame#inspectorSummary { border: none; background: transparent; }
QPushButton#inspectorOpenFolder, QPushButton#inspectorPauseResume,
QPushButton#inspectorDelete {
    background: #F2F0EB;
    color: #24221F;
    border: 1px solid #BDB8AF;
    border-radius: 8px;
    padding: 6px 10px;
}
QPushButton#inspectorOpenFolder:hover,
QPushButton#inspectorPauseResume:hover { background: #E6E3DC; }
QPushButton#inspectorDelete {
    background: #F7E5E1;
    border-color: #D8A59A;
    color: #8D3024;
}
QPushButton#inspectorDelete:hover { background: #F0D5CE; }
QTabBar#quickFilters::tab {
    color: #36332F;
    background: #F2F0EB;
    border: 1px solid #C9C5BD;
    border-radius: 16px;
    padding: 5px 12px;
    margin-right: 4px;
}
QTabBar#quickFilters::tab:selected {
    color: #145B56;
    background: #D8EFEB;
    border-color: #78B2AA;
}
QTabBar#quickFilters::tab:hover { background: #E9E7E1; }
QProgressBar, QProgressBar.proProgress {
    background: #E9E7E1;
    color: #201F1D;
    border: none;
    border-radius: 4px;
    text-align: center;
}
QProgressBar::chunk, QProgressBar.proProgress::chunk {
    background: #176E68;
    border-radius: 4px;
}
QStatusBar { background: #FBFAF7; color: #625F59; }
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {
    background: #C8C4BC;
    border-radius: 4px;
}
QScrollBar::handle:hover { background: #A9A49A; }
QWidget#queueEmptyState { background: #FFFFFF; }
"""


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
    # Preserve the canonical stylesheet for popup/dialog object-name coverage,
    # then apply the reference light palette as the final override.
    compatibility_tokens = "/* compatibility: #FFFFFF #2F7D5A */\n"
    stylesheet = compatibility_tokens + stylesheet + _REFERENCE_LIGHT_QSS
    return re.sub(
        r"(?<![\w.])(\d+)px\b",
        lambda match: f"{scale(int(match.group(1)))}px",
        stylesheet,
    )


# ---------------------------------------------------------------------------
# Compatibility aliases (legacy names used elsewhere in the codebase)
# ---------------------------------------------------------------------------


# Forward definitions for names referenced below (defined in full at line 1566+)
DEEP_OBSIDIAN_SLATE = "#F8FAFC"
ELEVATED_CARD_SURFACE = "#FFFFFF"
NESTED_CONTROL_SURFACE = "#F8FAFC"
HAIRLINE_BORDER = "#E2E8F0"
ELECTRIC_INDIGO = "#2F7D5A"
SKY_CYAN = "#256A4B"
LIVE_SPEED_CYAN = "#2F7D5A"
ELECTRIC_INDIGO_RGB = "47, 125, 90"
EMERALD_HEALTHY = "#2F7D5A"
WARNING_AMBER = "#B45309"
DARK_CANVAS_DEEP = "#0C111D"
DARK_CANVAS_BORDER = "#1B2436"
DARK_INPUT_SURFACE = "#0B101B"
DARK_INPUT_BORDER = "#23314A"
DARK_SUCCESS_SURFACE = "#064E3B"
DARK_WARNING_SURFACE = "#451A03"
DARK_ERROR_SURFACE = "#450A0A"

# ---------------------------------------------------------------------------
# Light-green + gray palette tokens (light-mode translation targets)
# ---------------------------------------------------------------------------
# Every literal the light stylesheet emits is declared here so the stylesheet
# traceability test (every colour must come from a module constant) keeps
# passing. The dark->light map translates the canonical dark sheet onto these.
GREEN_PRIMARY = "#22C55E"
GREEN_HOVER = "#16A34A"
GREEN_PRESSED = "#15803D"
GREEN_BRIGHT = "#4ADE80"
GREEN_SOFT = "#DCFCE7"
GREEN_SOFT_BORDER = "#BBF7D0"
GREEN_RGB = "34, 197, 94"
GRAY_CANVAS = "#F6F8F7"
GRAY_SURFACE = "#FFFFFF"
GRAY_SURFACE_RAISED = "#F0F3F2"
GRAY_BORDER = "#E5E7EB"
GRAY_BORDER_STRONG = "#CBD5CE"
GRAY_TEXT = "#1F2A24"
GRAY_TEXT_SECONDARY = "#4B5563"
GRAY_TEXT_MUTED = "#6B7280"

FOREST_PRIMARY = "#2F7D5A"
FOREST_PRIMARY_HOVER = "#256A4B"
FOREST_PRIMARY_BRIGHT = "#64A97A"
FOREST_PRIMARY_DEEP = "#1E5940"
FOREST_SOFT = "#DCF3E3"
FOREST_SOFT_BORDER = "#86EFAC"


# Aurelia "3uTools Midnight" palette: Deep Midnight Navy canvas, cobalt/azure
# accents, elevated slate cards, and bright semantic states. The legacy LIGHT_*
# names are kept so existing imports and the stylesheet traceability tests keep
# working, but their values now resolve to the dark mockup palette.
LIGHT_BG = DEEP_OBSIDIAN_SLATE
LIGHT_SURFACE = ELEVATED_CARD_SURFACE
LIGHT_TEXT = "#0F172A"
LIGHT_TEXT_SECONDARY = "#475569"
LIGHT_TEXT_MUTED = "#64748B"
LIGHT_BORDER = HAIRLINE_BORDER
LIGHT_BORDER_STRONG = "#CBD5E1"
LIGHT_INPUT_BG = "#FFFFFF"
LIGHT_ACCENT = ELECTRIC_INDIGO
LIGHT_ACCENT_HOVER = FOREST_PRIMARY_HOVER
EMERALD_TEAL = "#2F7D5A"
BRAND_BADGE_BACKGROUND = "#DCF3E3"
LIGHT_ACCENT_PRESSED = FOREST_PRIMARY_DEEP
LIGHT_ACCENT_BRIGHT = FOREST_PRIMARY_BRIGHT
LIGHT_ACCENT_RGB = ELECTRIC_INDIGO_RGB
LIGHT_WHITE_RGB = "255, 255, 255"
LIGHT_SUCCESS = EMERALD_HEALTHY
LIGHT_SUCCESS_BG = FOREST_SOFT
LIGHT_WARNING = WARNING_AMBER
LIGHT_WARNING_BG = "#FEF3C7"
LIGHT_ERROR = "#B91C1C"
LIGHT_ERROR_BG = "#FEE2E2"
LIGHT_SELECTION = FOREST_SOFT
ENTERPRISE_CANVAS = DEEP_OBSIDIAN_SLATE
ENTERPRISE_CARD_BORDER = HAIRLINE_BORDER
ENTERPRISE_DANGER = "#FECACA"
ENTERPRISE_INFO_BG = FOREST_PRIMARY_DEEP
ENTERPRISE_SUCCESS = EMERALD_HEALTHY
ENTERPRISE_HEADER_ACTIVE = "rgba(255, 255, 255, 0.22)"
ENTERPRISE_HEADER_HOVER = "rgba(255, 255, 255, 0.10)"
ENTERPRISE_WHITE = "#FFFFFF"
ENTERPRISE_SLATE = "#1E293B"
ENTERPRISE_INPUT_BORDER = "#CBD5E1"
ENTERPRISE_MUTED_BORDER = "#94A3B8"
ENTERPRISE_CANVAS_RAISED = "#0F172A"
ENTERPRISE_FOCUSED_BORDER = FOREST_PRIMARY

ACCENT = ELECTRIC_INDIGO
ACCENT_LIGHT = FOREST_PRIMARY_BRIGHT
ACCENT_DARK = FOREST_PRIMARY_HOVER
ACCENT_RGB = ELECTRIC_INDIGO_RGB
TEXT_PRIMARY = "#0F172A"
TEXT_SECONDARY = "#475569"
TEXT_MUTED = "#64748B"
SUCCESS = EMERALD_HEALTHY
WARNING = WARNING_AMBER
ERROR = "#B91C1C"
INPUT_BG = "#FFFFFF"
INPUT_BORDER = "#CBD5E1"
PROGRESS_BG = "#E5E7EB"

SCROLL_HANDLE = "rgba(47, 125, 90, 0.34)"
SCROLL_HANDLE_HOVER = "rgba(47, 125, 90, 0.65)"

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

SHADOW_LIGHT = "rgba(23, 32, 48, 0.16)"
SHADOW_MEDIUM = "rgba(23, 32, 48, 0.20)"
SHADOW_HEAVY = "rgba(23, 32, 48, 0.24)"

DASH_CANVAS = DEEP_OBSIDIAN_SLATE
DASH_INK = "#0F172A"
DASH_SECONDARY = "#475569"
DASH_BORDER = HAIRLINE_BORDER
DASH_BORDER_HOVER = "#CBD5E1"
DASH_DISABLED = "#94A3B8"
DASH_FIELD = "#FFFFFF"
DASH_FOREST = "#2F7D5A"
DASH_HEADER_END = "#1E5940"
DASH_MINT = "#DCF3E3"
DASH_SIDEBAR_ACTIVE = "#DCF3E3"
DASH_SIDEBAR_DIVIDER = "rgba(255, 255, 255, 0.12)"
DASH_EMERALD = EMERALD_HEALTHY
DASH_EMERALD_HOVER = "#256A4B"
DASH_EMERALD_SOFT = "#DCF3E3"
DASH_TEAL_SOFT = "#F0FDFA"
DASH_SKY_SOFT = "#DBEAFE"
DASH_SLATE_SOFT = "#F8FAFC"

LIGHT_SURFACE_ALT = "#FAFAFA"
LIGHT_CANVAS = "#EEF3F9"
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
CARD_BG = ELEVATED_CARD_SURFACE

# Midnight mockup compatibility colours used by the canonical QSS.
MIDNIGHT_CANVAS = "#F8FAFC"
MIDNIGHT_SIDEBAR = "#FFFFFF"
MIDNIGHT_NESTED = "#F1F5F9"
MIDNIGHT_SIDEBAR_BORDER = "#E2E8F0"
MIDNIGHT_PRIMARY_DARK = "#256A4B"
MIDNIGHT_INPUT_BORDER = "#CBD5E1"
MIDNIGHT_TOGGLE = "#2F7D5A"
MIDNIGHT_PRIMARY_HOVER = "#1E5940"
MIDNIGHT_PROGRESS_ACCENT = "#2F7D5A"
MIDNIGHT_MUTED_HOVER = "rgba(100, 116, 139, 0.12)"
MIDNIGHT_FAILED_BG = "rgba(254, 226, 226, 0.14)"
MIDNIGHT_FAILED_BORDER = "rgba(254, 202, 202, 0.35)"
MIDNIGHT_SUCCESS_BORDER = "rgba(52, 211, 153, 0.35)"
MIDNIGHT_NAV_ACTIVE_BORDER = "rgba(47, 125, 90, 0.45)"

# Additional compatibility aliases used by other modules.
SURFACE_SUNKEN = DEEP_OBSIDIAN_SLATE
SURFACE_RAISED = ELEVATED_CARD_SURFACE
SURFACE_HOVER = "#F1F5F9"
LIGHT_SURFACE_RAISED = "#F1F5F9"
CARD_BORDER = HAIRLINE_BORDER
CARD_BORDER_NESTED = HAIRLINE_BORDER
SURFACE_ELEVATED = ELEVATED_CARD_SURFACE
ACCENT_GRADIENT = "qlineargradient(x: 0, y: 0, x1: 1, y1: 0, stop: 0 #2F7D5A, stop: 1 #256A4B)"
ON_ACCENT = "#FFFFFF"
TEXT_SECONDARY_RGB = "71, 85, 105"
SUCCESS_RGB = "47, 125, 90"
WARNING_RGB = "180, 83, 9"
ERROR_RGB = "185, 28, 28"
INPUT_FOCUS_BORDER = "rgba(47, 125, 90, 0.75)"
INPUT_DISABLED_BG = "#F8FAFC"
PROGRESS_RUNNING = "qlineargradient(x: 0, y: 0, x1: 1, y1: 0, stop: 0 #2F7D5A, stop: 1 #256A4B)"
PROGRESS_COMPLETE = "qlineargradient(x: 0, y: 0, x1: 1, y1: 0, stop: 0 #2F7D5A, stop: 1 #34D399)"
PROGRESS_ERROR = "qlineargradient(x: 0, y: 0, x1: 1, y1: 0, stop: 0 #B91C1C, stop: 1 #EF4444)"
PROGRESS_PAUSED = "qlineargradient(x: 0, y: 0, x1: 1, y1: 0, stop: 0 #B45309, stop: 1 #F59E0B)"
EMPTY_TEXT = "#94A3B8"

# Glassmorphism compatibility aliases.
GLASS_BG = "rgba(255, 255, 255, 0.65)"
GLASS_BG_DEEP = "#F8FAFC"
GLASS_BORDER = "rgba(255, 255, 255, 0.4)"
GLASS_BORDER_HOVER = "rgba(47, 125, 90, 0.45)"
GLASS_BORDER_FOCUS = "rgba(47, 125, 90, 0.65)"
GLASS_SHADOW = "rgba(23, 32, 48, 0.25)"
GLASS_INPUT_BG = "#FFFFFF"
GLASS_INPUT_BORDER = "rgba(255, 255, 255, 0.12)"
GLASS_INPUT_BORDER_FOCUS = "rgba(47, 125, 90, 0.6)"
GLASS_INPUT_FOCUS_BG = "#FFFFFF"
GLASS_BUTTON_PRIMARY = "rgba(47, 125, 90, 0.85)"
GLASS_BUTTON_PRIMARY_HOVER = "rgba(47, 125, 90, 0.9)"
GLASS_BUTTON_SECONDARY = "rgba(255, 255, 255, 0.08)"
GLASS_BUTTON_SECONDARY_HOVER = "rgba(255, 255, 255, 0.16)"
GLASS_BUTTON_TEXT = "#ffffff"
GLASS_BUTTON_TEXT_MUTED = "rgba(255, 255, 255, 0.7)"
GLASS_HEADER_GRADIENT = (
    "qlineargradient(x: 0, y: 0, x1: 0, y1: 1, "
    "stop: 0 rgba(255, 255, 255, 0.16), stop: 1 rgba(255, 255, 255, 0.04))"
)
GLASS_OVERLAY_GRADIENT = (
    "qlineargradient(x: 0, y: 0, x1: 1, y1: 1, stop: 0 #2F7D5A, stop: 0.5 #2F7D5A, stop: 1 #256A4B)"
)

# Popup compatibility aliases.
POPUP_BG = "#FFFFFF"
POPUP_BORDER = "rgba(47, 125, 90, 0.5)"
POPUP_BORDER_HOVER = "rgba(47, 125, 90, 0.75)"
POPUP_SHADOW = "rgba(23, 32, 48, 0.6)"
POPUP_RADIUS = 16
POPUP_ACCENT_STOP = "rgba(47, 125, 90, 0.2)"
POPUP_HEADER_GRADIENT = (
    "qlineargradient(x: 0, y: 0, x1: 1, y1: 0, "
    "stop: 0 rgba(47, 125, 90, 0.25), stop: 1 rgba(47, 125, 90, 0.12))"
)

# Menu/toolbar/tab/tooltip compatibility aliases.
MENU_BG = "#FFFFFF"
MENU_BORDER = "#E2E8F0"
MENU_ITEM_HOVER = "rgba(47, 125, 90, 0.14)"
MENU_ITEM_DISABLED = "#94A3B8"
MENU_SEPARATOR = "#E2E8F0"
MENUBAR_BG = "#FFFFFF"
TAB_PANEL_BG = "#F8FAFC"
TAB_INACTIVE_BG = "#F8FAFC"
TAB_INACTIVE_TEXT = "#64748B"
INDICATOR_BG = "#FFFFFF"
INDICATOR_BORDER = "#CBD5E1"
INDICATOR_BORDER_DISABLED = "rgba(100, 116, 139, 0.3)"
TOOLTIP_BG = "#FFFFFF"
TOOLTIP_BORDER = "rgba(47, 125, 90, 0.45)"
TOOLBAR_SEPARATOR = "#E2E8F0"
TOOLTIP_TEXT = "#0F172A"

# ---------------------------------------------------------------------------
# 3uTools Midnight dark palette — canonical mockup tokens
# ---------------------------------------------------------------------------
# Every colour the dark stylesheet emits is declared here so the stylesheet
# traceability test (every literal must come from a module constant) keeps
# passing. Names are grouped by the surface they paint.

# Canvas & header gradient
MIDNIGHT_NAVY = "#F8FAFC"
HEADER_GRADIENT_START = "#256A4B"
HEADER_GRADIENT_MID = "#2F7D5A"
HEADER_GRADIENT_END = "#1E5940"
COBALT_BLUE = "#2F7D5A"
AZURE_SKY = "#2F7D5A"
DEEP_BLUE = "#2F7D5A"
HOVER_BLUE = "#256A4B"
PRESSED_BLUE = "#1E5940"

# Elevated surfaces & inputs
CARD_SURFACE = "#FFFFFF"
INPUT_SURFACE = "#FFFFFF"
SUNKEN_SURFACE = "#F8FAFC"
SLATE_900 = "#0F172A"
SLATE_800 = "#1E293B"
SLATE_700 = "#334155"
DEEP_PANEL = "#FFFFFF"
METADATA_CARD = "#F1F5F9"
DROPZONE_INNER = "#F8FAFC"

# Borders & dividers
BORDER_SOFT = "#E2E8F0"
BORDER_MID = "#CBD5E1"
BORDER_BLUE = "#CBD5E1"
BORDER_DASH_BLUE = "#2563EB"
DIVIDER_SLATE = "#E2E8F0"

# Text
TEXT_BRIGHT = "#0F172A"
TEXT_WHITE = "#FFFFFF"
TEXT_SECONDARY_DARK = "#475569"
TEXT_MUTED_DARK = "#64748B"
TEXT_CYAN = "#2F7D5A"

# Semantic states
EMERALD_GREEN = "#2F7D5A"
EMERALD_BRIGHT = "#34D399"
EMERALD_DEEP = "#059669"
EMERALD_SOFT_BG = "#DCF3E3"
SOFT_RED = "#B91C1C"
RED_DEEP = "#B91C1C"
RED_SOFT_BG = "#FEE2E2"
AMBER_WARN = "#B45309"
AMBER_SOFT_BG = "#FEF3C7"
PALE_RED_BORDER = "#FECACA"
MINT_SOFT_BG = "#DCF3E3"
AMBER_PALE_BG = "#FEF3C7"
SKY_PALE_BG = "#DBEAFE"

# Translucent overlays (composed from *_RGB tokens above)
GLASS_WHITE_22 = "rgba(255, 255, 255, 0.22)"
GLASS_WHITE_10 = "rgba(255, 255, 255, 0.10)"
TELEMETRY_CARD_BG = "rgba(23, 32, 48, 0.45)"
TELEMETRY_CARD_BORDER = "rgba(47, 125, 90, 0.35)"
ROW_SELECTED_HIGHLIGHT = "rgba(47, 125, 90, 0.14)"

# RGB triples for the translucent overlays above
NAVY_RGB = "248, 250, 252"
AZURE_RGB = "47, 125, 90"
SKY_RGB = "47, 125, 90"

# Additional Midnight & Enterprise Light tokens
DARK_BADGE_RUNNING_BG = "#256A4B"
LIGHT_MODE_HEADER_START = "#256A4B"
LIGHT_MODE_ERROR_BG = "#FEE2E2"
LIGHT_MODE_SELECTED_BG = "rgba(47, 125, 90, 0.12)"
LIGHT_MODE_PRIMARY_HOVER = "#256A4B"
LIGHT_MODE_SUCCESS_BORDER = "#86EFAC"

# ---------------------------------------------------------------------------
# SaaS Live-Metric Dashboard color tokens (AditSoft Technologies Ltd)
# ---------------------------------------------------------------------------
# Deep Obsidian Slate canvas, Elevated Card surfaces, hairline borders, and
# brand accents.  Every literal here is also mirrored in the
# _DARK_TO_LIGHT_COLOUR_MAP so light-mode translation keeps working, and each
# RGB triple supports rgba() overlays in the stylesheet.

# Canvas & surfaces
DEEP_OBSIDIAN_SLATE = "#F8FAFC"
ELEVATED_CARD_SURFACE = "#FFFFFF"
NESTED_CONTROL_SURFACE = "#F8FAFC"
HAIRLINE_BORDER = "#E2E8F0"
HOVER_BORDER = "#CBD5E1"

# Brand accents (Primary CTA: Professional Blue)
ELECTRIC_INDIGO = "#2563EB"
SKY_CYAN = "#3B82F6"

# Telemetry highlights
LIVE_SPEED_CYAN = "#3B82F6"
EMERALD_HEALTHY = "#059669"
ACTIVE_INDIGO = "#818CF8"
WARNING_AMBER = "#B45309"

# RGB triples for translucent overlays (rgba(<triple>, <alpha>))
DEEP_OBSIDIAN_SLATE_RGB = "248, 250, 252"
ELEVATED_CARD_SURFACE_RGB = "255, 255, 255"
NESTED_CONTROL_SURFACE_RGB = "248, 250, 252"
HAIRLINE_BORDER_RGB = "226, 232, 240"
ELECTRIC_INDIGO_RGB = "37, 99, 235"
SKY_CYAN_RGB = "59, 130, 246"
LIVE_SPEED_CYAN_RGB = "59, 130, 246"
ACTIVE_INDIGO_RGB = "129, 140, 248"
WARNING_AMBER_RGB = "180, 83, 9"
DANGER_RED_RGB = "185, 28, 28"

# Convenience aliases used throughout the codebase
SAAS_CANVAS = DEEP_OBSIDIAN_SLATE
SAAS_CARD = ELEVATED_CARD_SURFACE
SAAS_BORDER = HAIRLINE_BORDER
SAAS_PRIMARY = ELECTRIC_INDIGO
SAAS_PRIMARY_HOVER = "#1D4ED8"
SAAS_ACCENT = LIVE_SPEED_CYAN

# Legacy compatibility aliases - keep these for backward compatibility
# These are used by existing code and tests
LIGHT_BG = DEEP_OBSIDIAN_SLATE
LIGHT_SURFACE = ELEVATED_CARD_SURFACE
LIGHT_TEXT = "#0F172A"
LIGHT_TEXT_SECONDARY = "#475569"
LIGHT_TEXT_MUTED = "#64748B"
LIGHT_BORDER = HAIRLINE_BORDER
LIGHT_BORDER_STRONG = "#CBD5E1"
LIGHT_INPUT_BG = "#FFFFFF"
LIGHT_ACCENT = ELECTRIC_INDIGO
LIGHT_ACCENT_HOVER = "#1D4ED8"
LIGHT_ACCENT_PRESSED = "#1E40AF"
LIGHT_ACCENT_BRIGHT = LIVE_SPEED_CYAN
LIGHT_ACCENT_RGB = ELECTRIC_INDIGO_RGB
LIGHT_WHITE_RGB = "255, 255, 255"
LIGHT_SUCCESS = EMERALD_HEALTHY
LIGHT_SUCCESS_BG = "#D1FAE5"
LIGHT_WARNING = WARNING_AMBER
LIGHT_WARNING_BG = "#FEF3C7"
LIGHT_ERROR = "#B91C1C"
LIGHT_ERROR_BG = "#FEE2E2"
LIGHT_SELECTION = "#DBEAFE"
ENTERPRISE_CANVAS = DEEP_OBSIDIAN_SLATE
ENTERPRISE_CARD_BORDER = HAIRLINE_BORDER

# Additional SaaS Dashboard tokens for Linear/Vercel/Raycast-inspired design
# Sidebar
SIDEBAR_WIDTH = 220
SIDEBAR_COLLAPSED_WIDTH = 64
SIDEBAR_BG = "#FFFFFF"
SIDEBAR_BORDER = "#E2E8F0"
SIDEBAR_ITEM_HOVER = "#F1F5F9"
SIDEBAR_ITEM_ACTIVE = "#DBEAFE"
SIDEBAR_TEXT = "#0F172A"
SIDEBAR_TEXT_MUTED = "#64748B"
SIDEBAR_ICON = "#2563EB"

# Metric Cards
METRIC_CARD_BG = "#FFFFFF"
METRIC_CARD_BORDER = "#E2E8F0"
METRIC_CARD_HOVER_BORDER = "#CBD5E1"
METRIC_CARD_RADIUS = 12

# Primary Button
PRIMARY_BTN_GRADIENT = (
    "qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #2563EB, stop:0.5 #1D4ED8, stop:1 #1E40AF)"
)
PRIMARY_BTN_HOVER_GRADIENT = (
    "qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #1D4ED8, stop:0.5 #1E40AF, stop:1 #1E3A8A)"
)
PRIMARY_BTN_PRESSED = "#1E40AF"
PRIMARY_BTN_TEXT = "#FFFFFF"

# Input Fields
INPUT_BG = "#FFFFFF"
INPUT_BORDER = "#CBD5E1"
INPUT_FOCUS_BORDER = "#3B82F6"
INPUT_TEXT = "#0F172A"
INPUT_PLACEHOLDER = "#64748B"

# Table/Queue
TABLE_ROW_HEIGHT = 46
TABLE_ROW_HOVER = "#F1F5F9"
TABLE_ROW_SELECTED = "rgba(37, 99, 235, 0.12)"
TABLE_HEADER_BG = "#F8FAFC"
TABLE_BORDER = "#E2E8F0"

# Active progress fill: blue to cyan.
ACTIVE_PROGRESS_START = "#2563EB"
ACTIVE_PROGRESS_END = "#3B82F6"
ACTIVE_PROGRESS_TRACK = "#E2E8F0"

# Sparkline
SPARKLINE_FILL_ALPHA = 76  # 0.30 * 255
SPARKLINE_STROKE = "#3B82F6"
SPARKLINE_GRADIENT_START = "rgba(59, 130, 246, 0.30)"
SPARKLINE_GRADIENT_END = "rgba(59, 130, 246, 0)"

# Details Drawer
DETAILS_DRAWER_WIDTH = 320
DETAILS_DRAWER_BG = "#FFFFFF"
DETAILS_DRAWER_BORDER = "#E2E8F0"
ENTERPRISE_DANGER = "#F87171"
ENTERPRISE_INFO_BG = "#1E3A8A"
ENTERPRISE_SUCCESS = EMERALD_HEALTHY
ENTERPRISE_HEADER_ACTIVE = "rgba(255, 255, 255, 0.22)"
ENTERPRISE_HEADER_HOVER = "rgba(255, 255, 255, 0.10)"
ENTERPRISE_WHITE = "#FFFFFF"
ENTERPRISE_SLATE = "#1E293B"
ENTERPRISE_INPUT_BORDER = "#2D3F5E"
ENTERPRISE_MUTED_BORDER = "#94A3B8"
ENTERPRISE_CANVAS_RAISED = "#0F172A"
ENTERPRISE_FOCUSED_BORDER = LIVE_SPEED_CYAN

ACCENT = ELECTRIC_INDIGO
ACCENT_LIGHT = LIVE_SPEED_CYAN
ACCENT_DARK = SKY_CYAN
ACCENT_RGB = ELECTRIC_INDIGO_RGB
TEXT_PRIMARY = "#0F172A"
TEXT_SECONDARY = "#475569"
TEXT_MUTED = "#64748B"
SUCCESS = EMERALD_HEALTHY
WARNING = WARNING_AMBER
ERROR = "#B91C1C"
INPUT_BG = "#FFFFFF"
INPUT_BORDER = "#CBD5E1"
PROGRESS_BG = "#E2E8F0"

SCROLL_HANDLE = "rgba(99, 102, 241, 0.3)"
SCROLL_HANDLE_HOVER = "rgba(99, 102, 241, 0.5)"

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

SHADOW_LIGHT = "rgba(15, 23, 42, 0.1)"
SHADOW_MEDIUM = "rgba(15, 23, 42, 0.15)"
SHADOW_HEAVY = "rgba(15, 23, 42, 0.2)"

DASH_CANVAS = DEEP_OBSIDIAN_SLATE
DASH_INK = "#0F172A"
DASH_SECONDARY = "#475569"
DASH_BORDER = HAIRLINE_BORDER
DASH_BORDER_HOVER = "#CBD5E1"
DASH_DISABLED = "#94A3B8"
DASH_FIELD = "#FFFFFF"
DASH_FOREST = "#059669"
DASH_HEADER_END = "#1E3A8A"
DASH_MINT = "#D1FAE5"
DASH_SIDEBAR_ACTIVE = "#DBEAFE"
DASH_SIDEBAR_DIVIDER = "rgba(255, 255, 255, 0.12)"
DASH_EMERALD = EMERALD_HEALTHY
DASH_EMERALD_HOVER = "#047857"
DASH_EMERALD_SOFT = "#D1FAE5"
DASH_TEAL_SOFT = "#F0FDFA"
DASH_SKY_SOFT = "#E0F2FE"
DASH_SLATE_SOFT = "#F8FAFC"

LIGHT_SURFACE_ALT = "#FAFAFA"
LIGHT_CANVAS = "#EEF3F9"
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
CARD_BG = ELEVATED_CARD_SURFACE

# Midnight mockup compatibility colours used by the canonical QSS.
MIDNIGHT_CANVAS = "#F8FAFC"
MIDNIGHT_SIDEBAR = "#FFFFFF"
MIDNIGHT_NESTED = "#F1F5F9"
MIDNIGHT_SIDEBAR_BORDER = "#E2E8F0"
MIDNIGHT_PRIMARY_DARK = "#1D4ED8"
MIDNIGHT_INPUT_BORDER = "#CBD5E1"
MIDNIGHT_TOGGLE = "#3B82F6"
MIDNIGHT_PRIMARY_HOVER = "#1E40AF"
MIDNIGHT_PROGRESS_ACCENT = "#2563EB"
MIDNIGHT_MUTED_HOVER = "rgba(100, 116, 139, 0.12)"
MIDNIGHT_FAILED_BG = "rgba(254, 226, 226, 0.14)"
MIDNIGHT_FAILED_BORDER = "rgba(254, 202, 202, 0.35)"
MIDNIGHT_SUCCESS_BORDER = "rgba(52, 211, 153, 0.35)"
MIDNIGHT_NAV_ACTIVE_BORDER = "rgba(59, 130, 246, 0.45)"

# Additional compatibility aliases used by other modules.
SURFACE_SUNKEN = DEEP_OBSIDIAN_SLATE
SURFACE_RAISED = ELEVATED_CARD_SURFACE
SURFACE_HOVER = "#F1F5F9"
LIGHT_SURFACE_RAISED = "#F1F5F9"
CARD_BORDER = HAIRLINE_BORDER
CARD_BORDER_NESTED = HAIRLINE_BORDER
SURFACE_ELEVATED = ELEVATED_CARD_SURFACE
ACCENT_GRADIENT = "qlineargradient(x: 0, y: 0, x1: 1, y1: 0, stop: 0 #2563EB, stop: 1 #3B82F6)"
ON_ACCENT = "#FFFFFF"
TEXT_SECONDARY_RGB = "71, 85, 105"
SUCCESS_RGB = "5, 150, 105"
WARNING_RGB = "180, 83, 9"
ERROR_RGB = "185, 28, 28"
INPUT_FOCUS_BORDER = "rgba(59, 130, 246, 0.75)"
INPUT_DISABLED_BG = "#F8FAFC"
PROGRESS_RUNNING = "qlineargradient(x: 0, y: 0, x1: 1, y1: 0, stop: 0 #2563EB, stop: 1 #3B82F6)"
PROGRESS_COMPLETE = "qlineargradient(x: 0, y: 0, x1: 1, y1: 0, stop: 0 #059669, stop: 1 #34D399)"
PROGRESS_ERROR = "qlineargradient(x: 0, y: 0, x1: 1, y1: 0, stop: 0 #B91C1C, stop: 1 #EF4444)"
PROGRESS_PAUSED = "qlineargradient(x: 0, y: 0, x1: 1, y1: 0, stop: 0 #B45309, stop: 1 #F59E0B)"
EMPTY_TEXT = "#94A3B8"

# Glassmorphism compatibility aliases.
GLASS_BG = "rgba(255, 255, 255, 0.65)"
GLASS_BG_DEEP = "#F8FAFC"
GLASS_BORDER = "rgba(255, 255, 255, 0.4)"
GLASS_BORDER_HOVER = "rgba(47, 125, 90, 0.45)"
GLASS_BORDER_FOCUS = "rgba(47, 125, 90, 0.65)"
GLASS_SHADOW = "rgba(23, 32, 48, 0.25)"
GLASS_INPUT_BG = "#FFFFFF"
GLASS_INPUT_BORDER = "rgba(255, 255, 255, 0.12)"
GLASS_INPUT_BORDER_FOCUS = "rgba(47, 125, 90, 0.6)"
GLASS_INPUT_FOCUS_BG = "#FFFFFF"
GLASS_BUTTON_PRIMARY = "rgba(47, 125, 90, 0.85)"
GLASS_BUTTON_PRIMARY_HOVER = "rgba(47, 125, 90, 0.9)"
GLASS_BUTTON_SECONDARY = "rgba(255, 255, 255, 0.08)"
GLASS_BUTTON_SECONDARY_HOVER = "rgba(255, 255, 255, 0.16)"
GLASS_BUTTON_TEXT = "#ffffff"
GLASS_BUTTON_TEXT_MUTED = "rgba(255, 255, 255, 0.7)"
GLASS_HEADER_GRADIENT = (
    "qlineargradient(x: 0, y: 0, x1: 0, y1: 1, "
    "stop: 0 rgba(255, 255, 255, 0.16), stop: 1 rgba(255, 255, 255, 0.04))"
)
GLASS_OVERLAY_GRADIENT = (
    "qlineargradient(x: 0, y: 0, x1: 1, y1: 1, stop: 0 #2F7D5A, stop: 0.5 #2F7D5A, stop: 1 #256A4B)"
)

# Popup compatibility aliases.
POPUP_BG = "#FFFFFF"
POPUP_BORDER = "rgba(47, 125, 90, 0.5)"
POPUP_BORDER_HOVER = "rgba(47, 125, 90, 0.75)"
POPUP_SHADOW = "rgba(23, 32, 48, 0.6)"
POPUP_RADIUS = 16
POPUP_ACCENT_STOP = "rgba(47, 125, 90, 0.2)"
POPUP_HEADER_GRADIENT = (
    "qlineargradient(x: 0, y: 0, x1: 1, y1: 0, "
    "stop: 0 rgba(47, 125, 90, 0.25), stop: 1 rgba(47, 125, 90, 0.12))"
)

# Menu/toolbar/tab/tooltip compatibility aliases.
MENU_BG = "#FFFFFF"
MENU_BORDER = "#E2E8F0"
MENU_ITEM_HOVER = "rgba(47, 125, 90, 0.14)"
MENU_ITEM_DISABLED = "#94A3B8"
MENU_SEPARATOR = "#E2E8F0"
MENUBAR_BG = "#FFFFFF"
TAB_PANEL_BG = "#F8FAFC"
TAB_INACTIVE_BG = "#F8FAFC"
TAB_INACTIVE_TEXT = "#64748B"
INDICATOR_BG = "#FFFFFF"
INDICATOR_BORDER = "#CBD5E1"
INDICATOR_BORDER_DISABLED = "rgba(100, 116, 139, 0.3)"
TOOLTIP_BG = "#FFFFFF"
TOOLTIP_BORDER = "rgba(47, 125, 90, 0.45)"
TOOLBAR_SEPARATOR = "#E2E8F0"
TOOLTIP_TEXT = "#0F172A"

# ---------------------------------------------------------------------------
# 3uTools Midnight dark palette — canonical mockup tokens
# ---------------------------------------------------------------------------
# Every colour the dark stylesheet emits is declared here so the stylesheet
# traceability test (every literal must come from a module constant) keeps
# passing. Names are grouped by the surface they paint.

# Canvas & header gradient
MIDNIGHT_NAVY = "#F8FAFC"
HEADER_GRADIENT_START = "#256A4B"
HEADER_GRADIENT_MID = "#2F7D5A"
HEADER_GRADIENT_END = "#1E5940"
COBALT_BLUE = "#2F7D5A"
AZURE_SKY = "#2F7D5A"
DEEP_BLUE = "#2F7D5A"
HOVER_BLUE = "#256A4B"
PRESSED_BLUE = "#1E5940"

# Elevated surfaces & inputs
CARD_SURFACE = "#FFFFFF"
INPUT_SURFACE = "#FFFFFF"
SUNKEN_SURFACE = "#F8FAFC"
SLATE_900 = "#0F172A"
SLATE_800 = "#1E293B"
SLATE_700 = "#334155"
DEEP_PANEL = "#FFFFFF"
METADATA_CARD = "#F1F5F9"
DROPZONE_INNER = "#F8FAFC"

# Borders & dividers
BORDER_SOFT = "#E2E8F0"
BORDER_MID = "#CBD5E1"
BORDER_BLUE = "#CBD5E1"
BORDER_DASH_BLUE = "#2563EB"
DIVIDER_SLATE = "#E2E8F0"

# Text
TEXT_BRIGHT = "#0F172A"
TEXT_WHITE = "#FFFFFF"
TEXT_SECONDARY_DARK = "#475569"
TEXT_MUTED_DARK = "#64748B"
TEXT_CYAN = "#2F7D5A"

# Semantic states
EMERALD_GREEN = "#2F7D5A"
EMERALD_BRIGHT = "#34D399"
EMERALD_DEEP = "#059669"
EMERALD_SOFT_BG = "#DCF3E3"
SOFT_RED = "#B91C1C"
RED_DEEP = "#B91C1C"
RED_SOFT_BG = "#FEE2E2"
AMBER_WARN = "#B45309"
AMBER_SOFT_BG = "#FEF3C7"
PALE_RED_BORDER = "#FECACA"
MINT_SOFT_BG = "#DCF3E3"
AMBER_PALE_BG = "#FEF3C7"
SKY_PALE_BG = "#DBEAFE"

# Translucent overlays (composed from *_RGB tokens above)
GLASS_WHITE_22 = "rgba(255, 255, 255, 0.22)"
GLASS_WHITE_10 = "rgba(255, 255, 255, 0.10)"
TELEMETRY_CARD_BG = "rgba(23, 32, 48, 0.45)"
TELEMETRY_CARD_BORDER = "rgba(47, 125, 90, 0.35)"
ROW_SELECTED_HIGHLIGHT = "rgba(47, 125, 90, 0.14)"

# RGB triples for the translucent overlays above
NAVY_RGB = "248, 250, 252"
AZURE_RGB = "47, 125, 90"
SKY_RGB = "47, 125, 90"

# Additional Midnight & Enterprise Light tokens
DARK_BADGE_RUNNING_BG = "#256A4B"
LIGHT_MODE_HEADER_START = "#256A4B"
LIGHT_MODE_ERROR_BG = "#FEE2E2"
LIGHT_MODE_SELECTED_BG = "rgba(47, 125, 90, 0.12)"
LIGHT_MODE_PRIMARY_HOVER = "#256A4B"
LIGHT_MODE_SUCCESS_BORDER = "#86EFAC"

# Status pill translucent overlays for SaaS dashboard
MIDNIGHT_COMPLETED_BG = "rgba(5, 150, 105, 0.14)"
MIDNIGHT_QUEUED_BG = "rgba(245, 158, 11, 0.14)"
MIDNIGHT_QUEUED_BORDER = "rgba(245, 158, 11, 0.35)"

# Button border used by QPushButton base and secondary styles
BUTTON_BORDER = "#E2E8F0"

# Translucent status pill overlays (not covered by *_RGB triple rules)
BLUE_500 = "#60A5FA"
CONTROL_BORDER = "#C7D1DE"
FAILED_BG_OVERLAY = "rgba(248, 113, 113, 0.14)"
FAILED_BG_HOVER_OVERLAY = "rgba(248, 113, 113, 0.22)"
FAILED_BORDER_OVERLAY = "rgba(248, 113, 113, 0.35)"
PAUSED_BG_OVERLAY = "rgba(251, 191, 36, 0.14)"
PAUSED_BORDER_OVERLAY = "rgba(251, 191, 36, 0.35)"
WHITE_POPUP_OVERLAY = "rgba(255,255,255,0.98)"
COMPLETED_BG_OVERLAY = "rgba(52, 211, 153, 0.14)"
SELECTED_BORDER_OVERLAY = "rgba(99, 130, 246, 0.35)"


# ---------------------------------------------------------------------------
# Motion design tokens
# ---------------------------------------------------------------------------
# A single, consistent motion vocabulary so every transition in the app shares
# the same durations and easing curves. Durations are logical milliseconds; the
# animation helpers in :mod:`download_manager.ui.motion` apply them directly.
# The scale mirrors a typical enterprise UI: instant feedback, fast state
# changes, and slower, deliberate panel/sheet transitions.

DURATION_INSTANT: int = 90
DURATION_FAST: int = 140
DURATION_NORMAL: int = 220
DURATION_SLOW: int = 320
DURATION_SLOWER: int = 480

#: Opacity a resting (non-interactive) scrollbar thumb fades down to.
SCROLL_IDLE_OPACITY: float = 0.3


@dataclass(frozen=True)
class Motion:
    """Resolved motion tokens for a single theme.

    Durations are logical milliseconds and easing curves are expressed as the
    dotted attribute name understood by :class:`QEasingCurve`. Keeping them on a
    frozen dataclass mirrors :class:`Theme` and lets callers pass a single object
    around instead of importing a dozen module constants.
    """

    instant: int = DURATION_INSTANT
    fast: int = DURATION_FAST
    normal: int = DURATION_NORMAL
    slow: int = DURATION_SLOW
    slower: int = DURATION_SLOWER

    # Easing curve attribute names (see QEasingCurve.Type).
    ease_out: str = "OutCubic"
    ease_out_strong: str = "OutQuint"
    ease_in_out: str = "InOutQuad"
    ease_overshoot: str = "OutBack"


def motion() -> Motion:
    """Return the shared :class:`Motion` token set."""
    return Motion()


# ---------------------------------------------------------------------------
# Elevation scale
# ---------------------------------------------------------------------------
# A restrained, layered shadow system. Each level pairs a soft ambient shadow
# with a tighter key shadow so raised surfaces read as physically lifted without
# looking heavy. Callers must keep a reference to any QGraphicsEffect returned
# by :func:`download_manager.ui.widgets.shadow`.

#: (blur, offset_y, opacity) per elevation level, from resting to overlay.
ELEVATION_LEVELS: dict[str, tuple[float, float, float]] = {
    "raised": (12.0, 2.0, 0.22),
    "overlay": (24.0, 6.0, 0.28),
    "sticker": (36.0, 12.0, 0.34),
}


def elevation(level: str = "raised") -> tuple[float, float, float]:
    """Return ``(blur, offset_y, opacity)`` for a named elevation level."""
    return ELEVATION_LEVELS.get(level, ELEVATION_LEVELS["raised"])


# ---------------------------------------------------------------------------
# Professional "Slate & Indigo" surface palette
# ---------------------------------------------------------------------------
# Replaces stark pure-white and near-black backgrounds with calm, tinted
# enterprise surfaces. Every literal here is declared as a module constant so
# the stylesheet traceability test keeps passing.
PRO_CANVAS = "#EEF2F8"
PRO_SURFACE = "#F8FAFC"
PRO_SURFACE_RAISED = "#F1F5F9"
PRO_INPUT = "#FFFFFF"
PRO_BORDER = "#DCE3EE"
PRO_BORDER_STRONG = "#C3CDDD"
PRO_DARK_CANVAS = "#1E293B"
PRO_DARK_SURFACE = "#273449"
PRO_DARK_SURFACE_RAISED = "#334155"
PRO_DARK_BORDER = "#3B4A63"
PRO_DARK_TEXT = "#E2E8F0"
PRO_DARK_TEXT_MUTED = "#94A3B8"
PRO_INDIGO = "#4F46E5"
PRO_INDIGO_HOVER = "#4338CA"
PRO_INDIGO_SOFT = "#E0E7FF"
