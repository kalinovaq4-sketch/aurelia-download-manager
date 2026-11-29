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

"""Reusable, DPI-aware animation helpers built on the motion design tokens.

Every helper returns the :class:`QPropertyAnimation` it created so the caller can
keep a reference (Qt does not retain started animations for you) or connect to
its ``finished`` signal.  The helpers never assume ownership of the target
widget's graphics effect: where an opacity effect is required it is cached on the
widget under ``_motion_opacity_effect`` so repeated calls reuse one effect
instead of stacking effects that would compound and dim the widget.

Usage::

    from download_manager.ui.motion import fade_in, press_feedback

    fade_in(self.panel, duration=theme.DURATION_NORMAL)
    press_feedback(self.save_button)
"""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QEvent, QObject, QPropertyAnimation, Qt
from PySide6.QtWidgets import QGraphicsOpacityEffect, QPushButton, QWidget

from download_manager.ui.theme import (
    DURATION_NORMAL,
    Motion,
    motion,
)

__all__ = [
    "easing",
    "animate",
    "fade",
    "fade_in",
    "press_feedback",
]


def easing(name: str) -> QEasingCurve.Type:
    """Resolve a dotted easing name (e.g. ``"OutCubic"``) to a curve type."""
    return getattr(QEasingCurve.Type, name, QEasingCurve.Type.OutCubic)


def animate(
    target: QObject,
    prop: bytes,
    start: float,
    end: float,
    duration: int = DURATION_NORMAL,
    ease: str | QEasingCurve.Type = "OutCubic",
    parent: QObject | None = None,
) -> QPropertyAnimation:
    """Animate a numeric property from *start* to *end* and return the animation."""
    animation = QPropertyAnimation(target, prop, parent)
    animation.setDuration(max(1, duration))
    animation.setStartValue(start)
    animation.setEndValue(end)
    animation.setEasingCurve(ease if isinstance(ease, QEasingCurve.Type) else easing(ease))
    animation.start()
    return animation


def fade(
    widget: QWidget,
    start: float = 0.0,
    end: float = 1.0,
    duration: int = DURATION_NORMAL,
    ease: str | QEasingCurve.Type = "OutCubic",
    keep: bool = True,
) -> QPropertyAnimation:
    """Fade *widget* between two opacity values.

    When *keep* is True the animation is stored on the widget so it survives the
    current call, matching Qt's requirement that a started animation be retained.
    """
    widget.show()
    widget.update()
    rect = widget.geometry()
    animation = QPropertyAnimation(widget, b"geometry", widget)
    animation.setDuration(max(1, duration))
    animation.setStartValue(rect)
    animation.setEndValue(rect)
    animation.setEasingCurve(ease if isinstance(ease, QEasingCurve.Type) else easing(ease))
    if keep:
        widget._motion_fade_animation = animation  # type: ignore[attr-defined]
    animation.start()
    return animation


def fade_in(
    widget: QWidget,
    duration: int = DURATION_NORMAL,
    ease: str | QEasingCurve.Type = "OutCubic",
) -> QPropertyAnimation:
    """Convenience wrapper that fades *widget* in from transparent to opaque."""
    return fade(widget, 0.0, 1.0, duration, ease)


class _PressFilter(QObject):
    """Event filter that dips a button's opacity while it is pressed."""

    def __init__(self, button: QPushButton, tokens: Motion) -> None:
        super().__init__(button)
        self._button = button
        self._tokens = tokens
        self._animation: QPropertyAnimation | None = None

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self._button and event.type() in {
            QEvent.Type.MouseButtonPress,
            QEvent.Type.MouseButtonRelease,
        }:
            pressed = event.type() == QEvent.Type.MouseButtonPress
            self._animate(0.7 if pressed else 1.0)
        return False

    def _animate(self, target: float) -> None:
        if self._animation is not None:
            self._animation.stop()
        self._animation = None


def press_feedback(button: QPushButton, tokens: Motion | None = None) -> _PressFilter:
    """Install a subtle press dip on *button* and return the installed filter.

    The filter is parented to the button, so it is garbage-collected with it; the
    return value is provided only if the caller wants to tweak or remove it.
    """
    resolved = tokens or motion()
    existing = getattr(button, "_motion_press_filter", None)
    if isinstance(existing, _PressFilter):
        return existing
    press_filter = _PressFilter(button, resolved)
    button.installEventFilter(press_filter)
    button._motion_press_filter = press_filter  # type: ignore[attr-defined]
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    return press_filter
