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

"""Reusable enterprise widgets shared by the main window and dialogs.

Every widget here is built on the design tokens in :mod:`download_manager.ui.theme`
and carries the ``pro*`` CSS classes that the enterprise stylesheet styles.
"""

from __future__ import annotations

from PySide6.QtCore import QSize
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
)

from download_manager.ui.motion import press_feedback
from download_manager.ui.theme import (
    SHADOW_MEDIUM,
    css_color,
    icon_path,
    scale,
)

__all__ = ["elevated_card", "icon_button", "metric_card", "separator", "shadow"]


# ---------------------------------------------------------------------------
# Layout helpers
# ---------------------------------------------------------------------------


def separator(height: int = 22) -> QFrame:
    """A vertical hairline for dividing groups of related toolbar actions."""
    line = QFrame()
    line.setObjectName("toolbarSeparator")
    line.setFrameShape(QFrame.Shape.VLine)
    line.setFixedWidth(scale(1))
    line.setFixedHeight(scale(height))
    return line


def shadow(
    color: str = SHADOW_MEDIUM,
    blur: float = 20.0,
    offset_x: float = 0,
    offset_y: float = 4,
) -> QGraphicsDropShadowEffect:
    """Build a DPI-scaled drop shadow. The caller must keep a reference to it."""
    effect = QGraphicsDropShadowEffect()
    effect.setBlurRadius(scale(blur))
    effect.setOffset(scale(offset_x), scale(offset_y))
    effect.setColor(css_color(color))
    return effect


# ---------------------------------------------------------------------------
# Buttons
# ---------------------------------------------------------------------------


_BUTTON_CLASS_MAP = {
    "primaryAction": "Primary",
    "secondary": "Secondary",
    "danger": "Danger",
    "flat": "Ghost",
    "overflowButton": "Ghost",
    "outline": "Outline",
    "success": "Success",
}


def icon_button(
    text: str,
    icon_name: str = "",
    object_name: str = "",
    style_class: str = "",
) -> QPushButton:
    """Build a toolbar button, flagging it as iconic so the theme adds icon gutter."""
    btn = QPushButton()
    if text:
        btn.setText(text)
    if icon_name:
        btn.setIcon(QIcon(icon_path(icon_name)))
        btn.setIconSize(QSize(scale(16), scale(16)))
        btn.setProperty("iconic", "true")
    if object_name:
        btn.setObjectName(object_name)
    if style_class:
        btn.setProperty("class", f"proButton{_BUTTON_CLASS_MAP.get(style_class, style_class)}")
    press_feedback(btn)
    return btn


# ---------------------------------------------------------------------------
# Cards
# ---------------------------------------------------------------------------


def metric_card(
    caption: str, value: str, unit: str = "", icon_name: str = "download"
) -> tuple[QFrame, list[QLabel]]:
    """Build a stat card; the returned list holds the mutable value label."""
    card = QFrame()
    card.setObjectName("metricCard")
    card.setProperty("class", "proMetric")
    card.setMinimumWidth(scale(96))
    card.setMinimumHeight(scale(112))
    card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    layout = QVBoxLayout(card)
    layout.setContentsMargins(scale(16), scale(12), scale(16), scale(12))
    layout.setSpacing(scale(6))
    icon_label = QLabel()
    icon_label.setObjectName("metricIcon")
    resolved_icon = icon_path(icon_name) or icon_path("download")
    icon_label.setPixmap(QIcon(resolved_icon).pixmap(QSize(scale(16), scale(16))))
    icon_label.setFixedSize(scale(16), scale(16))
    caption_hbox = QHBoxLayout()
    caption_hbox.addWidget(icon_label)
    caption_label = QLabel(caption)
    caption_label.setObjectName("metricCaption")
    caption_label.setWordWrap(True)
    caption_label.setProperty("class", "proMetricLabel")
    caption_hbox.addWidget(caption_label)
    caption_hbox.addStretch()
    value_label = QLabel(value)
    value_label.setObjectName("metricValue")
    value_label.setProperty("class", "proMetricValue")
    layout.addLayout(caption_hbox)
    layout.addWidget(value_label)
    if unit:
        unit_label = QLabel(unit)
        unit_label.setObjectName("metricUnit")
        unit_label.setProperty("class", "proMetricDelta")
        layout.addWidget(unit_label)
    return card, [value_label]


def elevated_card() -> QFrame:
    """Build a blank elevated surface card using :class:`proCard` styling."""
    card = QFrame()
    card.setObjectName("elevatedCard")
    card.setProperty("class", "proCard")
    card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    return card
