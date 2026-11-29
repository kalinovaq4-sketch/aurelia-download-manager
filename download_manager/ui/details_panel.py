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

"""Enterprise download details panel — rich metadata for the selected download."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import (
    QFormLayout,
    QFrame,
    QLabel,
    QProgressBar,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from download_manager.i18n import tr
from download_manager.models import DownloadStatus
from download_manager.progress import format_bytes, format_eta, format_speed_full
from download_manager.ui.theme import scale, tinted_icon_pixmap


class DownloadDetailsPanel(QWidget):
    """A rich details panel showing full metadata for the selected download."""

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("detailsPanel")
        self.setProperty("class", "proDetails")
        self.setAutoFillBackground(True)

        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        self._scroll_area = QScrollArea(self)
        self._scroll_area.setObjectName("detailsScrollArea")
        self._scroll_area.setWidgetResizable(True)
        self._scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        content_widget = QWidget()
        content_widget.setObjectName("detailsContainer")
        layout = QVBoxLayout(content_widget)
        self._content_layout = layout
        layout.setContentsMargins(
            scale(24), scale(20), scale(24), scale(28)
        )  # Extra bottom padding for Progress
        layout.setSpacing(scale(14))

        # Icon - 44x44 vector file icon on #EFF6FF rounded badge
        self._icon_label = QLabel()
        self._icon_label.setObjectName("detailIcon")
        self._icon_label.setProperty("class", "detailFileBadge")
        self._icon_label.setPixmap(tinted_icon_pixmap("download", 24, "#0284C7"))
        self._icon_label.setFixedSize(scale(44), scale(44))
        self._icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._icon_label, alignment=Qt.AlignmentFlag.AlignCenter)

        # Heading
        self._filename_label = QLabel(tr("details.no_selection"))
        self._filename_label.setObjectName("panelHeading")
        self._filename_label.setProperty("class", "proDetailsHeading")
        self._filename_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._filename_label.setWordWrap(True)
        layout.addWidget(self._filename_label)

        # Status badge
        self._status_badge = QLabel()
        self._status_badge.setObjectName("statusBadge")
        self._status_badge.setProperty("class", "proStateBadge")
        self._status_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._status_badge, alignment=Qt.AlignmentFlag.AlignCenter)

        # Divider
        divider = QFrame()
        divider.setObjectName("detailsDivider")
        divider.setProperty("class", "proDivider")
        layout.addWidget(divider)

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
        self._eta_label = QLabel("—")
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
            self._eta_label,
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
        form.addRow(self._row_field(tr("details.speed")), self._speed_label)
        form.addRow(self._row_field(tr("details.eta")), self._eta_label)
        progress_field = self._row_field(tr("details.progress"))
        progress_field.setContentsMargins(0, 0, 0, scale(4))
        self._progress_label.setContentsMargins(0, 0, 0, scale(4))
        form.addRow(progress_field, self._progress_label)
        form.addRow(self._row_field(tr("details.retries")), self._retries_label)
        form.addRow(self._row_field(tr("details.attempts")), self._attempts_label)
        form.addRow(self._row_field(tr("details.priority")), self._priority_label)
        form.addRow(self._row_field(tr("details.start_time")), self._scheduled_label)

        layout.addLayout(form)

        # Progress bar
        self.progress_bar = QProgressBar()
        self.progress_bar.setAccessibleName(tr("details.progress"))
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFixedHeight(scale(8))
        self.progress_bar.setFormat("%v%")
        self.progress_bar.setProperty("class", "proProgress")
        layout.addWidget(self.progress_bar)
        layout.addStretch()

        self._scroll_area.setWidget(content_widget)
        outer_layout.addWidget(self._scroll_area)

        self.set_status(None)

    def resizeEvent(self, event: QResizeEvent) -> None:
        height = event.size().height()
        compact_height = height < scale(640)
        icon_dim = scale(44)
        self._icon_label.setPixmap(tinted_icon_pixmap("download", 24, "#0284C7"))
        self._icon_label.setFixedSize(icon_dim, icon_dim)
        margin_v = scale(12 if compact_height else 20)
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
            self._status_badge.setText("—")
            self._status_badge.setProperty("state", "queued")
            self._url_label.setText("—")
            self._destination_label.setText("—")
            self._size_label.setText("—")
            self._speed_label.setText("—")
            self._eta_label.setText("—")
            self._progress_label.setText("0%")
            self._retries_label.setText("—")
            self._attempts_label.setText("—")
            self._priority_label.setText("—")
            self._scheduled_label.setText("—")
            self.progress_bar.setValue(0)
            self.progress_bar.setFormat("0%")
            return

        from download_manager.filename import filename_from_url

        fname = filename_from_url(status.url) if status.url else "download"
        self._filename_label.setText(fname)
        self._url_label.setText(status.url or "—")
        self._destination_label.setText(status.destination or tr("details.not_saved"))
        self._size_label.setText(
            f"{format_bytes(status.downloaded)} / {format_bytes(status.total_size)}"
        )
        self._speed_label.setText(format_speed_full(status.speed or 0))
        self._eta_label.setText(format_eta(status.eta_seconds or 0))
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
