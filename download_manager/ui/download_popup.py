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

"""Compact download progress panel.

A nonmodal companion window that tracks one download. It shows the file name,
progress, live speed/ETA/size metrics, and transport controls.

Everything here is presentation; the panel never touches the queue itself and
reports intent through signals, so the pause/resume rules in ``DownloadQueue``
stay in one place.
"""

from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QMouseEvent, QResizeEvent
from PySide6.QtWidgets import (
    QBoxLayout,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from download_manager.filename import filename_from_url
from download_manager.i18n import tr
from download_manager.models import DownloadStatus
from download_manager.progress import format_bytes, format_eta, format_speed_full
from download_manager.ui.theme import asset_path, fit_dialog_to_screen, scale


class DownloadPopup(QDialog):
    """Progress panel for one download.

    Shown once a rendition has been chosen, so it tracks a single item rather
    than the queue: the panel's job is the immediate next action, and a list
    would only move the attention it is meant to give.
    """

    start_requested = Signal()
    pause_requested = Signal()
    resume_requested = Signal()
    cancel_requested = Signal()
    dismissed = Signal()
    open_file_requested = Signal()
    open_folder_requested = Signal()
    completion_action_changed = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("popup.title"))
        self.setObjectName("downloadPopup")
        # Keep the panel nonmodal and owned by the main window, but let other
        # applications cover it when they become active.
        self.setWindowFlag(Qt.WindowType.Tool, True)
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        self.setModal(False)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Scrollable content for small screens
        scroll = QScrollArea(self)
        scroll.setObjectName("popupScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        card = QWidget(scroll)
        card.setObjectName("popupCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._drag_pos: tuple[int, int] | None = None
        self._full_url = ""

        self._status: DownloadStatus | None = None
        self._started_at: float | None = None

        # ----- header: state badge + file name + window controls -----
        top = QWidget(card)
        top.setObjectName("popupTopBar")
        top_layout = QHBoxLayout(top)
        top_layout.setContentsMargins(scale(16), scale(14), scale(12), scale(14))
        top_layout.setSpacing(scale(12))

        self.state_badge = QLabel(tr("row.state.queued"))
        self.state_badge.setObjectName("popupState")
        self.state_badge.setProperty("state", "queued")
        self.state_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.state_badge.setMinimumWidth(scale(76))
        self.state_badge.setFixedHeight(scale(26))
        self.state_badge.setAccessibleName(tr("popup.title"))
        top_layout.addWidget(self.state_badge, alignment=Qt.AlignmentFlag.AlignTop)

        title_col = QVBoxLayout()
        title_col.setSpacing(scale(2))
        self.heading = QLabel()
        self.heading.setObjectName("panelHeading")
        self.heading.setWordWrap(True)
        self.heading.setAccessibleName(tr("popup.title"))
        title_col.addWidget(self.heading)

        self.version_label = QLabel()
        self.version_label.setObjectName("panelSubheading")
        self.version_label.setWordWrap(True)
        self.version_label.setAccessibleName(tr("popup.version"))
        title_col.addWidget(self.version_label)

        self.url_label = QLabel()
        self.url_label.setObjectName("popupUrl")
        self.url_label.setWordWrap(False)
        self.url_label.setAccessibleName(tr("popup.url"))
        self.url_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        title_col.addWidget(self.url_label)
        top_layout.addLayout(title_col, 1)

        self.minimize_button = QPushButton()
        self.minimize_button.setObjectName("popupMinimizeButton")
        self.minimize_button.setFixedSize(scale(28), scale(28))
        self.minimize_button.setIcon(
            self.style().standardIcon(QStyle.StandardPixmap.SP_TitleBarMinButton)
        )
        self.minimize_button.setIconSize(QSize(scale(12), scale(12)))
        self.minimize_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.minimize_button.setToolTip(tr("popup.minimize"))
        self.minimize_button.setAccessibleName(tr("popup.minimize"))
        self.minimize_button.clicked.connect(self.showMinimized)
        top_layout.addWidget(self.minimize_button)

        self.close_button = QPushButton()
        self.close_button.setObjectName("popupCloseButton")
        self.close_button.setFixedSize(scale(28), scale(28))
        self.close_button.setIcon(QIcon(asset_path("close.svg")))
        self.close_button.setIconSize(QSize(scale(12), scale(12)))
        self.close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_button.setToolTip(tr("popup.hide"))
        self.close_button.setAccessibleName(tr("popup.hide"))
        self.close_button.clicked.connect(self._dismiss)
        top_layout.addWidget(self.close_button)

        layout.addWidget(top)

        # ----- body: progress bar, detail, metrics -----
        body = QWidget(card)
        body.setObjectName("popupBody")
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(scale(16), scale(12), scale(16), scale(12))
        body_layout.setSpacing(scale(10))

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setTextVisible(True)
        self.progress.setFixedHeight(scale(6))
        self.progress.setAccessibleName(tr("popup.progress"))
        body_layout.addWidget(self.progress)

        self.detail_label = QLabel()
        self.detail_label.setObjectName("popupDetail")
        self.detail_label.setAccessibleName(tr("popup.progress"))
        body_layout.addWidget(self.detail_label)

        # Metrics grid: Speed / ETA on top row, Size / Elapsed on bottom row.
        self.metrics = QWidget(body)
        self.metrics.setObjectName("popupMetrics")
        metrics_layout = QGridLayout(self.metrics)
        metrics_layout.setContentsMargins(0, 0, 0, 0)
        metrics_layout.setHorizontalSpacing(scale(16))
        metrics_layout.setVerticalSpacing(scale(6))

        self._metric_speed = self._build_metric(tr("popup.metric_speed"), "0 B/s")
        self._metric_eta = self._build_metric(tr("popup.metric_eta"), tr("popup.eta_unknown"))
        self._metric_size = self._build_metric(tr("popup.metric_size"), tr("popup.size_unknown"))
        self._metric_elapsed = self._build_metric(tr("popup.elapsed"), "0:00")
        self._metric_resume = self._build_metric(
            tr("popup.metric_resume"), tr("confirmation.unknown")
        )

        metrics_layout.addWidget(self._metric_speed[0], 0, 0)
        metrics_layout.addWidget(self._metric_eta[0], 0, 1)
        metrics_layout.addWidget(self._metric_size[0], 1, 0)
        metrics_layout.addWidget(self._metric_elapsed[0], 1, 1)
        metrics_layout.addWidget(self._metric_resume[0], 2, 0, 1, 2)
        body_layout.addWidget(self.metrics)

        self.completion_badge = QWidget(body)
        self.completion_badge.setObjectName("popupCompleteBadge")
        badge_layout = QHBoxLayout(self.completion_badge)
        badge_layout.setContentsMargins(0, 0, 0, 0)
        badge_layout.setSpacing(0)
        self.completion_badge_label = QLabel(tr("popup.complete_badge"))
        self.completion_badge_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge_layout.addWidget(self.completion_badge_label)
        self.completion_badge.setVisible(False)
        body_layout.addWidget(self.completion_badge)

        layout.addWidget(body, 1)

        # ----- footer: transport buttons -----
        footer = QWidget(card)
        footer.setObjectName("popupFooter")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(scale(16), scale(10), scale(16), scale(14))
        footer_layout.setSpacing(scale(8))
        self._footer_layout = footer_layout

        self.start_button = QPushButton(tr("button.start"))
        self.start_button.setObjectName("PrimaryBtn")
        self.start_button.setIcon(QIcon(asset_path("play.svg")))
        self.start_button.setIconSize(QSize(scale(15), scale(15)))
        self.start_button.setMinimumWidth(scale(96))
        self.start_button.setAccessibleName(tr("button.start"))
        self.start_button.clicked.connect(self.start_requested.emit)
        footer_layout.addWidget(self.start_button)

        self.pause_button = QPushButton(tr("button.pause"))
        self.pause_button.setObjectName("secondary")
        self.pause_button.setIcon(QIcon(asset_path("pause.svg")))
        self.pause_button.setIconSize(QSize(scale(15), scale(15)))
        self.pause_button.setMinimumWidth(scale(96))
        self.pause_button.setAccessibleName(tr("button.pause"))
        self.pause_button.clicked.connect(self._on_pause_clicked)
        footer_layout.addWidget(self.pause_button)

        self.stop_button = QPushButton(tr("button.stop"))
        self.stop_button.setObjectName("danger")
        self.stop_button.setIcon(QIcon(asset_path("stop.svg")))
        self.stop_button.setIconSize(QSize(scale(15), scale(15)))
        self.stop_button.setMinimumWidth(scale(96))
        self.stop_button.setAccessibleName(tr("button.stop"))
        self.stop_button.clicked.connect(self.cancel_requested.emit)
        footer_layout.addWidget(self.stop_button)

        # Backward-compatible alias: Stop and Cancel are the same action.
        self.cancel_button = self.stop_button

        # Completion actions replace transport buttons when the transfer ends.
        self.completion_actions = QWidget(footer)
        self.completion_actions.setObjectName("completionActions")
        completion_layout = QHBoxLayout(self.completion_actions)
        completion_layout.setContentsMargins(0, 0, 0, 0)
        completion_layout.setSpacing(0)
        self._completion_layout = completion_layout

        self.open_file_button = QPushButton(tr("popup.open_file"))
        self.open_file_button.setObjectName("PrimaryBtn")
        self.open_file_button.setIcon(QIcon(asset_path("download.svg")))
        self.open_file_button.setIconSize(QSize(scale(15), scale(15)))
        self.open_file_button.setMinimumWidth(scale(120))
        self.open_file_button.clicked.connect(self.open_file_requested.emit)
        completion_layout.addWidget(self.open_file_button)

        self.open_folder_button = QPushButton(tr("popup.open_folder"))
        self.open_folder_button.setObjectName("secondary")
        self.open_folder_button.setIcon(QIcon(asset_path("folder.svg")))
        self.open_folder_button.setIconSize(QSize(scale(15), scale(15)))
        self.open_folder_button.setMinimumWidth(scale(120))
        self.open_folder_button.clicked.connect(self.open_folder_requested.emit)
        completion_layout.addWidget(self.open_folder_button)

        self.close_completed_button = QPushButton(tr("popup.close"))
        self.close_completed_button.setObjectName("secondary")
        self.close_completed_button.setIcon(QIcon(asset_path("close.svg")))
        self.close_completed_button.setMinimumWidth(scale(96))
        self.close_completed_button.setToolTip(tr("popup.close"))
        self.close_completed_button.setAccessibleName(tr("popup.close"))
        self.close_completed_button.clicked.connect(self._dismiss)
        completion_layout.addWidget(self.close_completed_button)

        footer_layout.addWidget(self.completion_actions)
        footer_layout.addStretch(1)

        self.completion_action_combo = QComboBox()
        for value, key in (
            ("none", "completion.none"),
            ("exit", "completion.exit"),
            ("sleep", "completion.sleep"),
            ("shutdown", "completion.shutdown"),
        ):
            self.completion_action_combo.addItem(tr(key), value)
        self.completion_action_combo.currentIndexChanged.connect(
            lambda _index: self.completion_action_changed.emit(
                str(self.completion_action_combo.currentData() or "none")
            )
        )
        footer_layout.addWidget(self.completion_action_combo)

        layout.addWidget(footer)
        scroll.setWidget(card)
        outer.addWidget(scroll)

        fit_dialog_to_screen(self, preferred_width=520, preferred_height=560)

        self._pulse = QPropertyAnimation(self)
        self._pulse.setTargetObject(self)
        self._pulse.setPropertyName(b"windowOpacity")
        self._pulse.setStartValue(0.0)
        self._pulse.setEndValue(1.0)
        self._pulse.setDuration(180)
        self._pulse.setEasingCurve(QEasingCurve.Type.OutCubic)

        # The panel refreshes itself every 250 ms so a download that finishes
        # while the main window is hidden does not show a stale percentage.
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setInterval(250)
        self._refresh_timer.timeout.connect(self.refresh)
        self._update_compact_controls()

    # ------------------------------------------------------------------
    # State
    # ------------------------------------------------------------------

    _note = ""

    def track(self, status: DownloadStatus) -> None:
        """Follow *status*, starting from whatever it is doing right now."""
        self._status = status
        self._note = ""
        self._started_at = time.monotonic() if status.is_running else None
        self.refresh()

    def tracked_item(self) -> DownloadStatus | None:
        """The item currently being followed, or None when nothing is."""
        return self._status

    def show_message(self, text: str) -> None:
        """Say something the queue state cannot express, without losing detail.

        The note is held rather than painted straight onto the label, because
        the panel is refreshed every tick and would otherwise erase it.
        """
        self._note = text
        self._apply_detail()

    def _apply_detail(self) -> None:
        status = self._status
        detail = self._detail(status) if status is not None else ""
        if self._note:
            detail = f"{self._note} — {detail}" if detail else self._note
        self.detail_label.setText(detail)

    def _build_metric(self, caption: str, value: str) -> tuple[QFrame, QLabel, QLabel]:
        """A caption/value pair wrapped in a metric card.

        The card is returned alongside its labels so the caller keeps a
        reference: a widget handed straight to a layout and nothing else is
        garbage collected by CPython while Qt still owns it, which leaves the
        layout holding a deleted C++ object.
        """
        card = QFrame()
        card.setObjectName("popupMetric")
        col = QVBoxLayout(card)
        col.setContentsMargins(scale(8), scale(8), scale(8), scale(8))
        col.setSpacing(0)
        cap = QLabel(caption)
        cap.setObjectName("metricCaption")
        col.addWidget(cap)
        val = QLabel(value)
        val.setObjectName("metricValue")
        col.addWidget(val)
        return card, cap, val

    def _metric_state(self, status: DownloadStatus) -> str:
        if status.conversion_state in {"pending", "running", "converting"}:
            return "running"
        if status.is_complete:
            return "complete"
        if status.error:
            return "error"
        if status.is_paused:
            return "paused"
        if status.is_running:
            return "running"
        return "queued"

    def _on_pause_clicked(self) -> None:
        """Pause and resume share one button; the label says which it does.

        Two buttons that swap places under the pointer is a reliable way to pause
        the wrong thing, so the control keeps its position and changes its
        meaning instead.
        """
        status = self._status
        if status is not None and status.is_paused:
            self.resume_requested.emit()
        else:
            self.pause_requested.emit()

    def refresh(self) -> None:
        """Re-read the tracked item and update every control."""
        status = self._status
        if status is None:
            self.hide()
            return

        state = self._metric_state(status)
        state_key = "failed" if state == "error" else state
        self.state_badge.setText(tr(f"row.state.{state_key}"))
        self.state_badge.setAccessibleName(self.state_badge.text())
        self.state_badge.setProperty("state", state)
        self.state_badge.style().unpolish(self.state_badge)
        self.state_badge.style().polish(self.state_badge)

        self.heading.setText(_display_name(status))
        self._full_url = status.url
        self.url_label.setToolTip(status.url)
        self.url_label.setAccessibleDescription(status.url)
        self._update_url_text()
        if status.media_format:
            self.version_label.setText(tr("popup.version") + ": " + status.media_format)
        else:
            self.version_label.setText(tr("popup.version_automatic"))

        percent = self._percent(status)
        self.progress.setValue(percent)
        self.progress.setFormat(f"{percent}%")
        self.progress.setProperty("state", state)
        self.progress.style().unpolish(self.progress)
        self.progress.style().polish(self.progress)

        if status.is_running and self._note:
            self._note = ""
        self._apply_detail()

        self._metric_speed[2].setText(format_speed_full(status.speed))
        eta = status.eta_seconds or 0
        self._metric_eta[2].setText(format_eta(eta) if eta > 0 else tr("popup.eta_unknown"))
        self._metric_size[2].setText(self._size_detail(status))
        self._metric_elapsed[2].setText(self._elapsed_detail(status))
        resume_supported = status.metadata.get("resume_supported")
        resume_text = (
            tr("confirmation.resume_yes")
            if resume_supported is True
            else tr("confirmation.resume_no")
            if resume_supported is False
            else tr("confirmation.unknown")
        )
        self._metric_resume[2].setText(resume_text)

        self.pause_button.setText(tr("button.resume") if status.is_paused else tr("button.pause"))
        self.pause_button.setIcon(
            QIcon(asset_path("play.svg" if status.is_paused else "pause.svg"))
        )
        # Start is only meaningful while the item is waiting. It is hidden once
        # a transfer is under way, because the same button would then be a
        # duplicate of Pause and Resume. A failed download keeps it, relabelled,
        # because retrying is the only useful thing left to do.
        self.start_button.setText(tr("button.retry") if status.error else tr("button.start"))
        self.start_button.setIcon(QIcon(asset_path("download.svg" if status.error else "play.svg")))
        self.start_button.setAccessibleName(self.start_button.text())
        self.start_button.setVisible(self._can_start(status))
        self.pause_button.setVisible(self._can_pause(status))
        self.stop_button.setVisible(self._can_stop(status))
        self.pause_button.setAccessibleName(self.pause_button.text())
        self.minimize_button.setToolTip(tr("popup.minimize"))
        self.minimize_button.setAccessibleName(tr("popup.minimize"))
        self.close_button.setToolTip(tr("popup.hide"))
        self.close_button.setAccessibleName(tr("popup.hide"))

        # A finished download is no longer a transfer to watch; it is a file on
        # disk. The panel swaps its controls for the two things left to do with
        # it -- open it, or open the folder holding it -- and keeps itself on
        # screen until the user dismisses it.
        complete = status.is_complete
        self.completion_badge.setVisible(complete)
        self.completion_actions.setVisible(complete)
        self.metrics.setVisible(not complete)
        self.progress.setVisible(not complete)
        has_detail = bool(
            self._note
            or status.error
            or status.conversion_state in {"pending", "running", "converting"}
            or status.is_paused
        )
        self.detail_label.setVisible(not complete and has_detail)
        if complete:
            self.completion_badge_label.setText(tr("popup.complete_badge"))
            self.open_file_button.setToolTip(tr("popup.open_file"))
            self.open_folder_button.setToolTip(tr("popup.open_folder"))
        self._update_compact_controls()

    def _update_compact_controls(self) -> None:
        compact = self.width() <= scale(360)
        direction = (
            QBoxLayout.Direction.TopToBottom if compact else QBoxLayout.Direction.LeftToRight
        )
        self._footer_layout.setDirection(direction)
        self._completion_layout.setDirection(direction)
        self._metric_elapsed[0].setVisible(self.height() >= scale(420))
        status = self._status
        if status is None:
            return
        if compact:
            self.start_button.setText("")
            self.pause_button.setText("")
            self.stop_button.setText("")
            self.start_button.setAccessibleName(
                tr("button.retry") if status.error else tr("button.start")
            )
            self.pause_button.setAccessibleName(
                tr("button.resume") if status.is_paused else tr("button.pause")
            )
            self.stop_button.setAccessibleName(tr("button.stop"))
            for button in (self.start_button, self.pause_button, self.stop_button):
                button.setMinimumWidth(scale(40))
                button.setMaximumWidth(scale(44))
                button.setFixedHeight(scale(40))
        else:
            self.start_button.setText(tr("button.retry") if status.error else tr("button.start"))
            self.pause_button.setText(
                tr("button.resume") if status.is_paused else tr("button.pause")
            )
            self.stop_button.setText(tr("button.stop"))
            for button in (self.start_button, self.pause_button, self.stop_button):
                button.setMinimumWidth(scale(96))
                button.setMaximumWidth(16777215)
                button.setMinimumHeight(0)
                button.setMaximumHeight(16777215)

    def _update_url_text(self) -> None:
        self.url_label.setText(
            self.url_label.fontMetrics().elidedText(
                self._full_url,
                Qt.TextElideMode.ElideMiddle,
                max(1, self.url_label.width()),
            )
        )

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._update_url_text()
        self._update_compact_controls()

    def _size_detail(self, status: DownloadStatus) -> str:
        if status.total_size > 0:
            return tr("popup.transferred").format(
                done=format_bytes(status.downloaded), total=format_bytes(status.total_size)
            )
        return tr("popup.size_unknown").format(done=format_bytes(status.downloaded))

    def _elapsed_detail(self, status: DownloadStatus) -> str:
        if self._started_at is None:
            return "0:00"
        seconds = int(time.monotonic() - self._started_at)
        minutes, secs = divmod(seconds, 60)
        return f"{minutes}:{secs:02d}"

    def _percent(self, status: DownloadStatus) -> int:
        if status.is_complete:
            return 100
        if status.percent_complete > 0:
            return max(0, min(100, int(status.percent_complete)))
        if status.total_size > 0:
            ratio = status.downloaded * 100 / status.total_size
            return max(0, min(100, int(ratio)))
        return 0

    def _detail(self, status: DownloadStatus) -> str:
        if status.error:
            return tr("popup.failed") + ": " + status.error
        if status.conversion_state in {"pending", "running", "converting"}:
            return tr("popup.converting")
        if status.is_complete:
            return tr("popup.complete")
        if status.is_paused:
            return self._size_detail(status)

        # Speed and an estimate are only worth showing while bytes are moving;
        # a stalled transfer reads as zero, which is better than a stale figure.
        if status.is_running and status.speed > 0:
            parts = [format_speed_full(status.speed)]
            eta = status.eta_seconds or 0
            if eta > 0:
                parts.append(tr("popup.remaining") + ": " + format_eta(eta))
            return " — ".join(parts)
        return self._size_detail(status)

    def _can_start(self, status: DownloadStatus) -> bool:
        # A failed download still needs a way forward, so it keeps the button and
        # the button changes its label. Hiding both Start and Pause here is what
        # left a failed capture with nothing but Cancel.
        return not (status.is_running or status.is_complete)

    def _can_pause(self, status: DownloadStatus) -> bool:
        return status.is_running or status.is_paused

    def _can_stop(self, status: DownloadStatus) -> bool:
        return status.is_running or status.is_paused

    def _dismiss(self) -> None:
        self.dismissed.emit()
        self.hide()

    def showEvent(self, event: object) -> None:
        super().showEvent(event)  # type: ignore[arg-type]
        # A quick fade-in reads as a notification appearing, not a window
        # popping into existence.
        self._pulse.stop()
        self.setWindowOpacity(0.0)
        self._pulse.start()
        # The panel is the one thing a user walks away from: a download that
        # finishes while the main window is hidden has to keep updating here, or
        # it would show a stale percentage forever.
        self._refresh_timer.start()

    def hideEvent(self, event: object) -> None:
        super().hideEvent(event)  # type: ignore[arg-type]
        self._refresh_timer.stop()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        # The frameless card is draggable by its top bar. Anything below the bar
        # is a control and stays where it is.
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.globalPosition().toPoint()
            self._drag_pos = (pos.x() - self.x(), pos.y() - self.y())
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_pos is not None:
            pos = event.globalPosition().toPoint()
            self.move(pos.x() - self._drag_pos[0], pos.y() - self._drag_pos[1])
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._drag_pos = None
        super().mouseReleaseEvent(event)

    def closeEvent(self, event: object) -> None:
        # Closing the panel is not cancelling the download, so the item is left
        # running and only the panel is reported as gone.
        self.dismissed.emit()
        super().closeEvent(event)  # type: ignore[arg-type]


def _display_name(status: DownloadStatus) -> str:
    """A short, readable name for the item being followed.

    Before a transfer there is no file to name, so this falls back to the same
    guess the queue rows use. Showing a raw URL tail instead puts
    ``watch?v=...`` in front of the user, which reads like an error.
    """
    if status.destination:
        return Path(status.destination).name
    try:
        return filename_from_url(status.url)
    except ValueError:
        tail = status.url.rsplit("/", 1)[-1]
        return tail or status.url
