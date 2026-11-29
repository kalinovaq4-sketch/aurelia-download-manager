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

"""Enterprise download row — a self-contained widget for one queue item.

The row adapts its layout to the available width and uses the enterprise design
tokens from :mod:`download_manager.ui.theme`.  All interactive states (running,
paused, complete, error, queued) are communicated through colour, borders and
subtle animation rather than text alone.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from urllib.parse import urlsplit

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QSize, Qt, QTimer
from PySide6.QtGui import QFontMetrics, QIcon, QResizeEvent
from PySide6.QtWidgets import (
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLayout,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from download_manager.i18n import tr
from download_manager.models import DownloadStatus
from download_manager.progress import format_bytes, format_speed_full
from download_manager.ui.theme import icon_path, scale


def _filename_from_url(url: str) -> str:
    """Extract a human-readable filename from a download URL."""
    parsed = urlsplit(url.strip())
    if parsed.path:
        raw = parsed.path.rsplit("/", 1)[-1]
        if raw:
            return raw
    return parsed.netloc or url


class DownloadRow(QWidget):
    """A professional, self-contained widget representing a single download item."""

    def __init__(
        self,
        status: DownloadStatus,
        on_pause: Callable[..., None] | None = None,
        on_resume: Callable[..., None] | None = None,
        on_cancel: Callable[..., None] | None = None,
        on_remove: Callable[..., None] | None = None,
    ) -> None:
        super().__init__()
        self.status = status
        self._on_pause = on_pause
        self._on_resume = on_resume
        self._on_cancel = on_cancel
        self._on_remove = on_remove

        self._progress_anim: QPropertyAnimation | None = None
        self._pulse_timer: QTimer | None = None
        self._pulse_values = [0.4, 0.6, 0.8, 1.0, 0.8, 0.6, 0.4]
        self._pulse_index = 0
        self._pulse_direction = 1
        self._full_filename = _filename_from_url(status.url)
        self._full_url = status.url

        self.setObjectName("downloadRow")
        self.setProperty("class", "proRow")
        self.setAutoFillBackground(True)
        main_layout = QHBoxLayout(self)
        main_layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self._main_layout = main_layout
        main_layout.setContentsMargins(scale(12), scale(10), scale(12), scale(10))
        main_layout.setSpacing(scale(12))

        self.priority_label = QLabel(f"P{status.priority}")
        self.priority_label.setObjectName("priorityBadge")
        self.priority_label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        main_layout.addWidget(self.priority_label)

        content_layout = QVBoxLayout()
        content_layout.setSpacing(scale(2))
        content_layout.setContentsMargins(0, 0, 0, 0)
        self.name_label = QLabel(self._full_filename)
        self.name_label.setObjectName("rowName")
        self.name_label.setProperty("class", "proName")
        self.name_label.setWordWrap(False)
        self.name_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.url_label = QLabel(self._full_url)
        self.url_label.setObjectName("rowUrl")
        self.url_label.setProperty("class", "proUrl")
        self.url_label.setWordWrap(False)
        self.url_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.name_label.setToolTip(status.url)
        content_layout.addWidget(self.name_label)
        content_layout.addWidget(self.url_label)
        main_layout.addLayout(content_layout, 3)

        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setAccessibleName(tr("row.progress"))
        self.progress_bar.setFixedHeight(scale(8))
        self.progress_bar.setMinimumWidth(scale(150))
        self.progress_bar.setMaximumHeight(scale(8))
        self.progress_bar.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.progress_bar.setProperty("class", "proProgress")
        main_layout.addWidget(self.progress_bar, 2, Qt.AlignmentFlag.AlignVCenter)

        stats_layout = QVBoxLayout()
        self._stats_layout = stats_layout
        stats_layout.setSpacing(scale(2))
        stats_layout.setContentsMargins(0, 0, 0, 0)
        self.speed_label = QLabel("—")
        self.speed_label.setObjectName("rowSpeed")
        self.speed_label.setProperty("class", "proMeta")
        self.speed_label.setAccessibleName(tr("row.speed"))
        self.speed_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.eta_label = QLabel("—")
        self.eta_label.setObjectName("rowEta")
        self.eta_label.setProperty("class", "proMeta")
        self.eta_label.setAccessibleName(tr("row.eta"))
        self.eta_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        stats_layout.addWidget(self.speed_label)
        stats_layout.addWidget(self.eta_label)
        main_layout.addLayout(stats_layout)

        self.state_label = QLabel(status.state_label)
        self.state_label.setObjectName("rowState")
        self.state_label.setProperty("class", "proStateBadge")
        self.state_label.setMinimumWidth(scale(80))
        self.state_label.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignHCenter)
        main_layout.addWidget(self.state_label, 0, Qt.AlignmentFlag.AlignVCenter)

        self.action_btn = QPushButton()
        self.action_btn.setProperty("class", "proButtonGhost")
        self.action_btn.setFixedWidth(scale(32))
        self.action_btn.setFixedHeight(scale(32))
        self.action_btn.setIconSize(QSize(scale(14), scale(14)))
        self.action_btn.setToolTip(tr("row.pause"))
        if on_pause is not None:
            self.action_btn.clicked.connect(on_pause)
        main_layout.addWidget(self.action_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        self.remove_btn = QPushButton()
        self.remove_btn.setProperty("class", "proButtonGhost")
        self.remove_btn.setFixedWidth(scale(32))
        self.remove_btn.setFixedHeight(scale(32))
        self.remove_btn.setIconSize(QSize(scale(14), scale(14)))
        self.remove_btn.setIcon(QIcon(icon_path("trash")))
        self.remove_btn.setToolTip(tr("row.remove"))
        self.remove_btn.setAccessibleName(tr("row.remove"))
        if on_remove is not None:
            self.remove_btn.clicked.connect(on_remove)
        main_layout.addWidget(self.remove_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        main_layout.setStretch(1, 3)
        main_layout.setStretch(2, 2)
        main_layout.setStretch(3, 0)
        self.setMinimumSize(0, scale(64))
        self.update_from_status()

    def resizeEvent(self, event: QResizeEvent) -> None:
        width = event.size().width()
        compact = width < 600
        self._main_layout.setContentsMargins(
            scale(6) if compact else scale(12),
            scale(6) if compact else scale(10),
            scale(6) if compact else scale(12),
            scale(6) if compact else scale(10),
        )
        self._main_layout.setSpacing(scale(6) if compact else scale(12))
        self.priority_label.setVisible(width >= 400)
        self.url_label.setVisible(width >= 540)
        self.speed_label.setVisible(width >= 480)
        self.eta_label.setVisible(width >= 620)
        self.state_label.setVisible(width >= 440)
        percent = int(self.status.percent_complete)
        if width < 600:
            self.progress_bar.setFormat(f"{percent}%")
        else:
            self.progress_bar.setFormat(
                f"{format_bytes(self.status.downloaded)} / {format_bytes(self.status.total_size)}"
            )
        super().resizeEvent(event)
        self._update_elided_labels()

    def _update_elided_labels(self) -> None:
        for label, text in (
            (self.name_label, self._full_filename),
            (self.url_label, self._full_url),
        ):
            width = label.contentsRect().width()
            if width > 0:
                label.setText(
                    QFontMetrics(label.font()).elidedText(text, Qt.TextElideMode.ElideMiddle, width)
                )

    def update_from_status(self) -> None:
        percent = int(self.status.percent_complete)
        self._animate_progress(percent)
        self.progress_bar.setTextVisible(True)
        converting = self.status.conversion_state in ("pending", "running")
        conversion_percent = self.status.metadata.get("conversion_percent")
        if converting and isinstance(conversion_percent, (int, float)):
            self.progress_bar.setFormat(
                tr("row.converting_percent", percent=int(conversion_percent))
            )
        elif self.width() < 600:
            self.progress_bar.setFormat(f"{percent}%")
        else:
            self.progress_bar.setFormat(
                f"{format_bytes(self.status.downloaded)} / {format_bytes(self.status.total_size)}"
            )

        if self.status.speed > 0 and (self.status.is_running or self.status.downloaded > 0):
            self.speed_label.setText(format_speed_full(self.status.speed))
        else:
            self.speed_label.setText("—")

        if self.status.eta_seconds > 0 and self.status.total_size > 0:
            self.eta_label.setText(f"{int(self.status.eta_seconds)} s")
        else:
            self.eta_label.setText("—")

        if self.status.error:
            self.state_label.setText(tr("row.state.failed"))
            self.state_label.setProperty("state", "error")
            self._stop_pulse()
        elif self.status.conversion_state in ("pending", "running"):
            self.state_label.setText(tr("row.state.converting"))
            self.state_label.setProperty("state", "running")
            self._start_pulse()
        elif self.status.conversion_state == "failed":
            self.state_label.setText(tr("row.state.convert_failed"))
            self.state_label.setProperty("state", "error")
            self._stop_pulse()
        elif self.status.is_complete:
            self.state_label.setText(tr("row.state.complete"))
            self.state_label.setProperty("state", "complete")
            self._stop_pulse()
        elif self.status.is_paused:
            self.state_label.setText(tr("row.state.paused"))
            self.state_label.setProperty("state", "paused")
            self._stop_pulse()
        elif self.status.is_running:
            self.state_label.setText(tr("row.state.running"))
            self.state_label.setProperty("state", "running")
            self._start_pulse()
        elif self.status.is_scheduled:
            self.state_label.setText(tr("row.state.scheduled"))
            self.state_label.setProperty("state", "queued")
            self._stop_pulse()
        else:
            self.state_label.setText(tr("row.state.queued"))
            self.state_label.setProperty("state", "queued")
            self._stop_pulse()

        self._full_filename = _filename_from_url(self.status.url)
        self._full_url = self.status.url
        self._update_elided_labels()
        self.name_label.setToolTip(self.status.url)
        self.url_label.setText(self.status.url)
        self.action_btn.setAccessibleDescription(self.name_label.text())
        self.remove_btn.setAccessibleDescription(self.name_label.text())
        self.progress_bar.setAccessibleDescription(self.name_label.text())
        self.priority_label.setText(f"P{self.status.priority}")
        if self.status.priority >= 50:
            self.priority_label.setProperty("level", "3")
        elif self.status.priority >= 20:
            self.priority_label.setProperty("level", "2")
        else:
            self.priority_label.setProperty("level", "1")

        self._update_action_button()

        self.priority_label.style().unpolish(self.priority_label)
        self.priority_label.style().polish(self.priority_label)
        self.state_label.style().unpolish(self.state_label)
        self.state_label.style().polish(self.state_label)

    def _update_action_button(self) -> None:
        """Switch the left action button between pause, resume, and stop based on state."""
        if self.status.is_complete:
            self.action_btn.hide()
            self.remove_btn.show()
            return
        self.action_btn.show()
        self.remove_btn.show()

        if self.status.is_paused or self.status.error:
            self._set_action(icon="play", tooltip=tr("row.resume"), handler=self._on_resume)
        elif self.status.is_running:
            self._set_action(icon="pause", tooltip=tr("row.pause"), handler=self._on_pause)
        else:
            self._set_action(icon="play", tooltip=tr("row.start"), handler=self._on_resume)

    def _set_action(self, icon: str, tooltip: str, handler: Callable[..., None] | None) -> None:
        """Point the action button at ``handler``, replacing any previous connection."""
        self.action_btn.setIcon(QIcon(icon_path(icon)))
        self.action_btn.setToolTip(tooltip)
        self.action_btn.setAccessibleName(tooltip)
        if handler is None:
            return
        with contextlib.suppress(TypeError, RuntimeError):
            self.action_btn.clicked.disconnect()
        self.action_btn.clicked.connect(handler)

    def _animate_progress(self, target_value: int) -> None:
        """Smoothly animate the progress bar to the target value."""
        if self._progress_anim is not None:
            self._progress_anim.stop()
        self._progress_anim = QPropertyAnimation(self.progress_bar, b"value")
        self._progress_anim.setDuration(400)
        self._progress_anim.setStartValue(self.progress_bar.value())
        self._progress_anim.setEndValue(target_value)
        self._progress_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._progress_anim.start()

    def _start_pulse(self) -> None:
        """Start a subtle pulse effect on the state label for running downloads."""
        self._stop_pulse()
        effect = QGraphicsOpacityEffect(self.state_label)
        self.state_label.setGraphicsEffect(effect)
        self._pulse_index = 0
        self._pulse_direction = 1
        self._pulse_timer = QTimer(self)
        self._pulse_timer.setInterval(120)

        def _tick() -> None:
            value = self._pulse_values[self._pulse_index]
            effect.setOpacity(value)
            self._pulse_index += self._pulse_direction
            if self._pulse_index >= len(self._pulse_values):
                self._pulse_index = len(self._pulse_values) - 2
                self._pulse_direction = -1
            elif self._pulse_index <= 0:
                self._pulse_index = 1
                self._pulse_direction = 1

        self._pulse_timer.timeout.connect(_tick)
        self._pulse_timer.start()

    def _stop_pulse(self) -> None:
        """Stop any active pulse animation and reset opacity."""
        if self._pulse_timer is not None:
            self._pulse_timer.stop()
            self._pulse_timer = None
        self.state_label.setGraphicsEffect(None)  # type: ignore[arg-type]
