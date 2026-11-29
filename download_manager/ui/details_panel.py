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

"""Enterprise download details panel — rich metadata for the selected download.

This panel is kept for backward compatibility with tests and legacy code.
The new SaaS Dashboard uses an integrated inspector in the DetailsCard.
"""

from __future__ import annotations

import contextlib
import mimetypes
from datetime import datetime
from pathlib import Path

import qtawesome as qta  # type: ignore[import-untyped]
from PySide6.QtCore import QPropertyAnimation, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPixmap, QResizeEvent
from PySide6.QtWidgets import (
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from download_manager.i18n import tr
from download_manager.models import DownloadStatus
from download_manager.progress import format_bytes, format_eta, format_speed_full
from download_manager.ui.motion import fade_in
from download_manager.ui.theme import DURATION_NORMAL, scale


class DownloadDetailsPanel(QWidget):
    """A rich details panel showing full metadata for the selected download."""

    open_folder_requested = Signal()
    open_file_requested = Signal()
    pause_resume_requested = Signal()
    remove_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("detailsPanel")
        self.setProperty("class", "proDetails")
        self.setAutoFillBackground(True)

        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        header = QFrame(self)
        header.setObjectName("detailsHeader")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(scale(16), scale(8), scale(12), scale(8))
        header_layout.setSpacing(scale(8))
        header_label = QLabel(tr("details.file_inspector"))
        header_label.setObjectName("detailsHeaderTitle")
        header_layout.addWidget(header_label)
        header_layout.addStretch()

        self.menu_button = QPushButton()
        self.menu_button.setObjectName("detailsMenuButton")
        self.menu_button.setFixedSize(scale(28), scale(28))
        self.menu_button.setIcon(qta.icon("fa5s.ellipsis-h", color="#526172"))
        self.menu_button.setToolTip(tr("button.more_actions"))
        self.menu_button.setAccessibleName(tr("button.more_actions"))
        self._menu = QMenu(self.menu_button)
        self._open_folder_action = self._menu.addAction(tr("context.open_folder"))
        self._pause_resume_action = self._menu.addAction(tr("row.pause"))
        self._delete_action = self._menu.addAction(tr("details.delete"))
        self._open_folder_action.triggered.connect(self.open_folder_requested.emit)
        self._pause_resume_action.triggered.connect(self.pause_resume_requested.emit)
        self._delete_action.triggered.connect(self.remove_requested.emit)
        self.menu_button.setMenu(self._menu)
        header_layout.addWidget(self.menu_button)
        outer_layout.addWidget(header)

        self._scroll_area = QScrollArea(self)
        self._scroll_area.setObjectName("detailsScrollArea")
        self._scroll_area.setWidgetResizable(True)
        self._scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        content_widget = QWidget()
        content_widget.setObjectName("detailsContainer")
        self._content_widget = content_widget
        self._last_status_id: int | None = None
        self._selection_anim: QPropertyAnimation | None = None
        layout = QVBoxLayout(content_widget)
        self._content_layout = layout
        layout.setContentsMargins(scale(16), scale(16), scale(16), scale(16))
        layout.setSpacing(scale(14))

        summary = QFrame()
        summary.setObjectName("inspectorSummary")
        summary_layout = QHBoxLayout(summary)
        summary_layout.setContentsMargins(0, 0, 0, 0)
        summary_layout.setSpacing(scale(12))

        self._preview_button = QPushButton()
        self._preview_button.setObjectName("inspectorPreview")
        self._preview_button.setFixedSize(scale(96), scale(96))
        self._preview_button.setIconSize(QSize(scale(96), scale(96)))
        self._preview_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._preview_button.setAccessibleName("Preview")
        self._preview_button.clicked.connect(self.open_file_requested.emit)
        summary_layout.addWidget(self._preview_button, 0, Qt.AlignmentFlag.AlignTop)

        summary_text = QWidget()
        summary_text.setObjectName("inspectorSummaryText")
        summary_text_layout = QVBoxLayout(summary_text)
        summary_text_layout.setContentsMargins(0, 0, 0, 0)
        summary_text_layout.setSpacing(scale(3))

        self._filename_label = QLabel(tr("details.no_selection"))
        self._filename_label.setObjectName("panelHeading")
        self._filename_label.setProperty("class", "proDetailsHeading")
        self._filename_label.setWordWrap(False)
        summary_text_layout.addWidget(self._filename_label)

        self._version_label = QLabel("—")
        self._version_label.setObjectName("inspectorVersion")
        self._version_label.setWordWrap(False)
        summary_text_layout.addWidget(self._version_label)

        self._format_label = QLabel("—")
        self._format_label.setObjectName("inspectorFormat")
        summary_text_layout.addWidget(self._format_label)

        self._modified_label = QLabel("—")
        self._modified_label.setObjectName("inspectorModified")
        summary_text_layout.addWidget(self._modified_label)

        self._status_badge = QLabel()
        self._status_badge.setObjectName("statusBadge")
        self._status_badge.setProperty("class", "proStateBadge")
        self._status_badge.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        summary_text_layout.addWidget(self._status_badge)
        summary_text_layout.addStretch()

        summary_layout.addWidget(summary_text, 1)
        layout.addWidget(summary)

        # Metadata form
        form = QFormLayout()
        form.setVerticalSpacing(scale(10))
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        form.setContentsMargins(0, scale(12), 0, 0)

        self._url_label = QLabel("—")
        self._url_label.setWordWrap(True)
        self._url_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._destination_label = QLabel("—")
        self._destination_label.setWordWrap(True)
        self._destination_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self._size_label = QLabel("—")
        self._speed_label = QLabel("—")
        self._connections_label = QLabel("—")
        self._eta_label = QLabel("—")
        self._elapsed_label = QLabel("—")
        self._progress_label = QLabel("—")
        self._retries_label = QLabel("—")
        self._attempts_label = QLabel("—")
        self._priority_label = QLabel("—")
        self._scheduled_label = QLabel("—")

        for label in (
            self._url_label,
            self._destination_label,
            self._size_label,
            self._speed_label,
            self._connections_label,
            self._eta_label,
            self._elapsed_label,
            self._progress_label,
            self._retries_label,
            self._attempts_label,
            self._priority_label,
            self._scheduled_label,
        ):
            label.setObjectName("panelValue")
            label.setProperty("class", "proDetailsValue")

        form.addRow(self._row_field(tr("details.url")), self._url_label)
        form.addRow(self._row_field(tr("details.destination")), self._destination_label)
        form.addRow(self._row_field(tr("details.size")), self._size_label)
        form.addRow(self._row_field(tr("details.connections")), self._connections_label)
        form.addRow(self._row_field(tr("details.speed")), self._speed_label)
        form.addRow(self._row_field(tr("details.eta")), self._eta_label)
        form.addRow(self._row_field(tr("details.elapsed_time")), self._elapsed_label)
        progress_field = self._row_field(tr("details.progress"))
        progress_field.setContentsMargins(0, 0, 0, scale(4))
        self._progress_label.setContentsMargins(0, 0, 0, scale(4))
        form.addRow(progress_field, self._progress_label)
        form.addRow(self._row_field(tr("details.retries")), self._retries_label)
        form.addRow(self._row_field(tr("details.attempts")), self._attempts_label)
        form.addRow(self._row_field(tr("details.priority")), self._priority_label)
        form.addRow(self._row_field(tr("details.start_time")), self._scheduled_label)

        form_container = QWidget()
        form_container.setObjectName("inspectorTelemetry")
        form_container_layout = QVBoxLayout(form_container)
        form_container_layout.setContentsMargins(0, 0, 0, 0)
        form_container_layout.addLayout(form)
        form_container.hide()
        layout.addWidget(form_container)

        # Progress bar
        self.progress_bar = QProgressBar()
        self.progress_bar.setAccessibleName(tr("details.progress"))
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFixedHeight(scale(8))
        self.progress_bar.setFormat("%v%")
        self.progress_bar.setProperty("class", "proProgress")
        self.progress_bar.hide()
        layout.addWidget(self.progress_bar)
        layout.addStretch()

        self._scroll_area.setWidget(content_widget)
        outer_layout.addWidget(self._scroll_area, 1)

        actions = QFrame(self)
        actions.setObjectName("detailsActions")
        actions_layout = QHBoxLayout(actions)
        actions_layout.setContentsMargins(scale(12), scale(10), scale(12), scale(12))
        actions_layout.setSpacing(scale(6))

        self.open_folder_button = QPushButton(tr("context.open_folder"))
        self.open_folder_button.setObjectName("inspectorOpenFolder")
        self.open_folder_button.setAccessibleName(tr("context.open_folder"))
        self.open_folder_button.clicked.connect(self.open_folder_requested.emit)
        actions_layout.addWidget(self.open_folder_button, 1)

        self.pause_resume_button = QPushButton(tr("row.pause"))
        self.pause_resume_button.setObjectName("inspectorPauseResume")
        self.pause_resume_button.setAccessibleName(tr("row.pause"))
        self.pause_resume_button.clicked.connect(self.pause_resume_requested.emit)
        actions_layout.addWidget(self.pause_resume_button, 1)

        self.delete_button = QPushButton(tr("details.delete"))
        self.delete_button.setObjectName("inspectorDelete")
        self.delete_button.setAccessibleName(tr("details.delete"))
        self.delete_button.clicked.connect(self.remove_requested.emit)
        actions_layout.addWidget(self.delete_button, 1)
        outer_layout.addWidget(actions)

        self.set_status(None)

    def refresh_theme(self) -> None:
        """Re-polish dynamic inspector widgets after the application theme changes."""
        for widget in (
            self._preview_button,
            self._status_badge,
            self.open_folder_button,
            self.pause_resume_button,
            self.delete_button,
        ):
            widget.style().unpolish(widget)
            widget.style().polish(widget)

    def resizeEvent(self, event: QResizeEvent) -> None:
        height = event.size().height()
        compact_height = height < scale(640)
        margin_v = scale(12 if compact_height else 16)
        margin_h = scale(18 if compact_height else 24)
        self._content_layout.setContentsMargins(margin_h, margin_v, margin_h, margin_v)
        super().resizeEvent(event)

    @staticmethod
    def _row_field(label: str) -> QLabel:
        field = QLabel(label)
        field.setObjectName("panelSubheading")
        field.setProperty("class", "proDetailsSection")
        return field

    def set_status(self, status: DownloadStatus | None) -> None:
        if status is None:
            self._filename_label.setText(tr("details.no_selection"))
            self._filename_label.setToolTip(tr("details.no_selection"))
            self._preview_button.setIcon(QIcon())
            self._preview_button.setEnabled(False)
            self._version_label.setText("—")
            self._format_label.setText("—")
            self._modified_label.setText("—")
            self._status_badge.setText("—")
            self._status_badge.setProperty("state", "queued")
            self._url_label.setText("—")
            self._destination_label.setText("—")
            self._size_label.setText("—")
            self._speed_label.setText("—")
            self._connections_label.setText("—")
            self._eta_label.setText("—")
            self._elapsed_label.setText("—")
            self._progress_label.setText("0%")
            self._retries_label.setText("—")
            self._attempts_label.setText("—")
            self._priority_label.setText("—")
            self._scheduled_label.setText("—")
            self.progress_bar.setValue(0)
            self.progress_bar.setFormat("0%")
            self.open_folder_button.setEnabled(False)
            self.pause_resume_button.setText(tr("row.pause"))
            self.pause_resume_button.setAccessibleName(tr("row.pause"))
            self._pause_resume_action.setText(tr("row.pause"))
            self._pause_resume_action.setEnabled(False)
            self.pause_resume_button.setEnabled(False)
            self.delete_button.setEnabled(False)
            self._open_folder_action.setEnabled(False)
            self._pause_resume_action.setEnabled(False)
            self._delete_action.setEnabled(False)
            self._last_status_id = None
            return

        from download_manager.filename import filename_from_url

        fname = filename_from_url(status.url) if status.url else "download"
        if status.destination:
            destination_name = Path(status.destination).name
            if destination_name:
                fname = destination_name
        self._filename_label.setText(fname)
        self._filename_label.setToolTip(fname)
        font_metrics = self._filename_label.fontMetrics()
        self._filename_label.setText(font_metrics.elidedText(fname, Qt.TextElideMode.ElideMiddle, scale(170)))

        suffix = Path(fname).suffix.lower().lstrip(".")
        mime_type = mimetypes.guess_type(fname)[0] or ""
        format_name = suffix.upper() or (mime_type.split("/", 1)[-1].upper() if mime_type else "File")
        self._version_label.setText("Version: 1")
        self._format_label.setText(f"Format: {format_name}")

        modified = "—"
        if status.destination:
            with contextlib.suppress(OSError):
                modified = datetime.fromtimestamp(
                    Path(status.destination).stat().st_mtime
                ).strftime("%Y-%m-%d")
        self._modified_label.setText(f"Date: {modified}")

        preview_path = Path(status.destination) if status.destination else None
        preview_available = preview_path is not None and preview_path.is_file()
        self._preview_button.setEnabled(preview_available)
        preview_icon = "fa5s.file-download"
        if preview_available:
            pixmap = QPixmap(str(preview_path))
            if not pixmap.isNull():
                pixmap = pixmap.scaled(
                    scale(96),
                    scale(96),
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
                self._preview_button.setIcon(QIcon(pixmap))
            else:
                if mime_type.startswith("audio/"):
                    preview_icon = "fa5s.music"
                elif mime_type.startswith("video/"):
                    preview_icon = "fa5s.play-circle"
                elif mime_type.startswith("image/"):
                    preview_icon = "fa5s.image"
                else:
                    preview_icon = "fa5s.file-alt"
                self._preview_button.setIcon(qta.icon(preview_icon, color="#176E68"))
        else:
            if mime_type.startswith("audio/"):
                preview_icon = "fa5s.music"
            elif mime_type.startswith("video/"):
                preview_icon = "fa5s.play-circle"
            elif mime_type.startswith("image/"):
                preview_icon = "fa5s.image"
            else:
                preview_icon = "fa5s.file-alt"
            self._preview_button.setIcon(qta.icon(preview_icon, color="#176E68"))
        self._preview_button.setAccessibleName(f"Open {fname}" if preview_available else fname)
        self._url_label.setText(status.url or "—")
        self._destination_label.setText(status.destination or tr("details.not_saved"))
        self._size_label.setText(
            f"{format_bytes(status.downloaded)} / {format_bytes(status.total_size)}"
        )
        connection_count = status.metadata.get("active_threads")
        self._connections_label.setText(
            f"{connection_count} Streams" if isinstance(connection_count, int) else "—"
        )
        self._speed_label.setText(format_speed_full(status.speed or 0))
        self._eta_label.setText(format_eta(status.eta_seconds or 0))
        elapsed = max(0, int(datetime.now().timestamp() - status.created_at))
        self._elapsed_label.setText(format_eta(elapsed))
        percent = int(status.percent_complete)
        self._progress_label.setText(f"{percent}%")
        self._retries_label.setText(f"{status.retry_count} / {status.max_retries}")
        self._attempts_label.setText(str(status.attempts))
        self._priority_label.setText(f"P{status.priority}")
        self._scheduled_label.setText(
            datetime.fromtimestamp(status.scheduled_at).strftime("%Y-%m-%d %H:%M")
            if status.scheduled_at > 0
            else tr("details.asap")
        )
        pause_label = tr("row.resume") if status.is_paused else tr("row.pause")
        can_pause = not status.is_complete and not status.error
        self.open_folder_button.setEnabled(bool(status.destination))
        self.pause_resume_button.setText(pause_label)
        self.pause_resume_button.setAccessibleName(pause_label)
        self.pause_resume_button.setEnabled(can_pause)
        self.delete_button.setEnabled(True)
        self._open_folder_action.setEnabled(bool(status.destination))
        self._pause_resume_action.setText(pause_label)
        self._pause_resume_action.setEnabled(can_pause)
        self._delete_action.setEnabled(True)

        self.progress_bar.setValue(percent)
        self.progress_bar.setFormat(
            f"{format_bytes(status.downloaded)} / {format_bytes(status.total_size)}"
        )

        if status.error:
            self._status_badge.setText(tr("row.state.failed"))
            self._status_badge.setProperty("state", "error")
        elif status.is_complete:
            self._status_badge.setText(tr("row.state.complete"))
            self._status_badge.setProperty("state", "complete")
        elif status.is_paused:
            self._status_badge.setText(tr("row.state.paused"))
            self._status_badge.setProperty("state", "paused")
        elif status.is_running:
            self._status_badge.setText(tr("row.state.running"))
            self._status_badge.setProperty("state", "running")
        elif status.is_scheduled:
            self._status_badge.setText(tr("row.state.scheduled"))
            self._status_badge.setProperty("state", "queued")
        else:
            self._status_badge.setText(tr("row.state.queued"))
            self._status_badge.setProperty("state", "queued")

        self._status_badge.style().unpolish(self._status_badge)
        self._status_badge.style().polish(self._status_badge)

        # Fade the refreshed content in only when the selection actually changes,
        # so the 400ms refresh loop does not cause a constant flicker.
        new_id = id(status)
        if new_id != self._last_status_id:
            self._last_status_id = new_id
            self._selection_anim = fade_in(self._content_widget, duration=DURATION_NORMAL)
