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

"""SaaS Live-Metric Dashboard components for Aurelia Download Manager.

Provides metric cards, sparkline widgets, and telemetry displays matching
the exact design specification.
"""

from __future__ import annotations

import contextlib
from collections import deque
from collections.abc import Callable

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QFont,
    QHideEvent,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QShowEvent,
)
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from download_manager.progress import format_bytes
from download_manager.ui.theme import EMERALD_TEAL, scale

__all__ = [
    "ThroughputSparkline",
    "LiveBandwidthCard",
    "ActiveStreamsCard",
    "QueueHealthCard",
    "DataTransferredCard",
    "MetricBadge",
    "MetricCaption",
    "MetricValue",
]


#: Repaint interval in milliseconds.
REFRESH_INTERVAL_MS = 500

#: Keep one sample per repaint for a rolling 60-second window.
HISTORY_SECONDS = 60
HISTORY_SAMPLES = HISTORY_SECONDS * 1000 // REFRESH_INTERVAL_MS

#: Alpha for the area fill (0..255).
FILL_ALPHA = 46  # 0.18 * 255


class ThroughputSparkline(QWidget):
    """A live area-graph sparkline showing recent download throughput.

    The widget maintains a rolling 60-second history of bytes-per-second
    samples and paints them as a filled area graph with a cyan curve.
    ``set_sample`` is called by the parent window on each refresh tick.
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        get_sample: Callable[[], float] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ThroughputSparklineWidget")
        self.setAccessibleName("Throughput over the past 60 seconds")
        self.setAccessibleDescription("No download throughput recorded in the past 60 seconds.")
        self.setMinimumHeight(scale(52))
        self.setMinimumWidth(scale(200))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._samples: deque[float] = deque(maxlen=HISTORY_SAMPLES)
        self._max_sample = 1.0
        self._get_sample = get_sample

        self._timer = QTimer(self)
        self._timer.setInterval(REFRESH_INTERVAL_MS)
        self._timer.timeout.connect(self._tick)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def set_sample(self, bytes_per_second: float) -> None:
        """Push a new throughput sample and schedule a repaint."""
        self._samples.append(float(bytes_per_second))
        if bytes_per_second > self._max_sample:
            self._max_sample = float(bytes_per_second)
        # Slowly decay the max so old peaks don't pin the scale forever.
        self._max_sample *= 0.98
        values = tuple(self._samples)
        self.setAccessibleDescription(
            "Throughput over the past 60 seconds. "
            f"Current {values[-1] / 1_000_000:.1f} MB/s, "
            f"low {min(values) / 1_000_000:.1f} MB/s, "
            f"peak {max(values) / 1_000_000:.1f} MB/s."
        )
        self.update()

    def set_sample_provider(self, get_sample: Callable[[], float] | None) -> None:
        """Set the callback used to sample live throughput every 500 ms."""
        self._get_sample = get_sample
        if get_sample is not None and self.isVisible():
            self._timer.start()
        else:
            self._timer.stop()

    def showEvent(self, event: QShowEvent) -> None:
        if self._get_sample is not None:
            self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event: QHideEvent) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def sizeHint(self) -> QSize:
        return QSize(scale(300), scale(80))

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _tick(self) -> None:
        if self._get_sample is not None:
            with contextlib.suppress(Exception):
                self.set_sample(float(self._get_sample()))

    def paintEvent(self, _event: QPaintEvent) -> None:
        rect = self.rect()
        width = rect.width()
        height = rect.height()
        if width <= 0 or height <= 0:
            return

        samples = list(self._samples)
        count = len(samples)

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        if count < 2:
            painter.setPen(QColor("#94A3B8"))
            painter.setFont(QFont("Segoe UI", scale(9)))
            painter.drawText(
                rect.adjusted(0, 0, -scale(4), -scale(2)),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom,
                "60 sec",
            )
            painter.end()
            return

        max_val = max(self._max_sample, max(samples), 1.0)
        baseline = height - scale(16)
        scale_y = (baseline - scale(4)) / max_val
        step_x = width / max(count - 1, 1)

        points = [
            (index * step_x, baseline - value * scale_y) for index, value in enumerate(samples)
        ]
        curve = QPainterPath()
        curve.moveTo(*points[0])
        for index in range(1, len(points) - 1):
            x, y = points[index]
            next_x, next_y = points[index + 1]
            curve.quadTo(x, y, (x + next_x) / 2, (y + next_y) / 2)
        curve.lineTo(*points[-1])

        area = QPainterPath(curve)
        area.lineTo(width, baseline)
        area.lineTo(0, baseline)
        area.closeSubpath()

        gradient = QLinearGradient(0, 0, 0, baseline)
        gradient.setColorAt(0, QColor(56, 189, 248, FILL_ALPHA))
        gradient.setColorAt(1, QColor(16, 185, 129, 0))
        painter.fillPath(area, gradient)

        stroke_gradient = QLinearGradient(0, 0, width, 0)
        stroke_gradient.setColorAt(0, QColor("#38BDF8"))
        stroke_gradient.setColorAt(1, QColor(EMERALD_TEAL))
        stroke_pen = QPen(stroke_gradient, scale(2.5))
        stroke_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        stroke_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(stroke_pen)
        painter.drawPath(curve)

        tick_pen = QPen(QColor(100, 116, 139))
        tick_pen.setWidth(1)
        painter.setPen(tick_pen)
        painter.drawLine(0, baseline, 0, height - scale(12))
        painter.drawLine(width - 1, baseline, width - 1, height - scale(12))
        painter.setPen(QColor(100, 116, 139))
        painter.setFont(QFont("Segoe UI", scale(9)))
        painter.drawText(
            rect.adjusted(0, 0, -scale(4), -scale(2)),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom,
            "60 sec",
        )

        painter.end()


class MetricBadge(QLabel):
    """Small rounded badge (18x18) with a number, used in metric cards."""

    def __init__(self, number: str = "1", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("MetricBadge")
        self.setText(number)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFixedSize(scale(18), scale(18))
        self.setFont(QFont("Segoe UI", scale(11), QFont.Weight.DemiBold))


class MetricCaption(QLabel):
    """Caption label for metric cards (e.g., 'Live Bandwidth')."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setObjectName("MetricCaption")


class MetricValue(QLabel):
    """Large value label for metric cards (e.g., '14.8 MB/s')."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setObjectName("MetricValue")
        self.setFont(QFont("Segoe UI", scale(26), QFont.Weight.Bold))


class LiveBandwidthCard(QFrame):
    """Left metric card — Live Bandwidth display.

    Layout:
    - Top row: Badge + 'Live Bandwidth' caption
    - Middle row: Large speed value + inline cyan pill with Mbps
    - Bottom row: Green status dot + 'Engine Ready'
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("MetricCard")
        self.setProperty("dashboardKpi", "true")
        self.setProperty("metricSize", "large")
        self.setFixedHeight(scale(146))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(scale(16), scale(14), scale(16), scale(14))
        layout.setSpacing(scale(5))

        # Top row: Caption
        top_row = QHBoxLayout()
        top_row.setSpacing(0)
        self.caption = MetricCaption("Live Bandwidth")
        top_row.addWidget(self.caption)
        top_row.addStretch()
        layout.addLayout(top_row)

        # Middle row: Large speed value + Mbps pill
        middle_row = QHBoxLayout()
        middle_row.setSpacing(0)
        self.speed_value = MetricValue("0.0 MB/s")
        self.speed_value.setObjectName("LiveSpeedValue")
        self.mbps_pill = QLabel("0.0 Mbps")
        self.mbps_pill.setObjectName("LiveSpeedUnit")
        self.mbps_pill.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        middle_row.addWidget(self.speed_value)
        middle_row.addStretch()
        layout.addLayout(middle_row)

        unit_row = QHBoxLayout()
        unit_row.setSpacing(0)
        unit_row.addWidget(self.mbps_pill)
        unit_row.addStretch()
        layout.addLayout(unit_row)

        # Bottom row: Green dot + Engine Ready
        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(scale(6))
        self.status_dot = QLabel()
        self.status_dot.setObjectName("EngineStatusDot")
        self.status_dot.setFixedSize(scale(8), scale(8))
        self.status_text = QLabel("Engine Ready")
        self.status_text.setObjectName("EngineStatusText")
        bottom_row.addWidget(self.status_dot)
        bottom_row.addWidget(self.status_text)
        bottom_row.addStretch()
        layout.addLayout(bottom_row)

    def update_speed(self, mbps: float, mb_per_s: float) -> None:
        """Update the displayed speed values."""
        self.speed_value.setText(f"{mb_per_s:.1f} MB/s")
        self.mbps_pill.setText(f"{mbps:.1f} Mbps")

    def set_engine_ready(self, ready: bool) -> None:
        """Update engine status."""
        if ready:
            self.status_text.setText("Engine Ready")
            self.status_text.setProperty("state", "ready")
            self.status_dot.setProperty("state", "ready")
        else:
            self.status_text.setText("Engine Offline")
            self.status_text.setProperty("state", "offline")
            self.status_dot.setProperty("state", "offline")
        self.status_text.style().unpolish(self.status_text)
        self.status_text.style().polish(self.status_text)
        self.status_dot.style().unpolish(self.status_dot)
        self.status_dot.style().polish(self.status_dot)

    def set_compact(self, compact: bool) -> None:
        self.mbps_pill.setVisible(not compact)
        self.speed_value.setMinimumWidth(0)
        self.speed_value.setFont(QFont("Segoe UI", scale(20 if compact else 26), QFont.Weight.Bold))


class ActiveStreamsCard(QFrame):
    """Center top card — Active Streams.

    Shows the 'Active Streams' caption, then '3 Active • 48 Threads'.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("MetricCard")
        self.setProperty("dashboardKpi", "true")
        self.setFixedHeight(scale(67))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(scale(12), scale(10), scale(16), scale(10))
        layout.setSpacing(scale(4))

        # Top row: Caption
        top_row = QHBoxLayout()
        top_row.setSpacing(0)
        self.caption = MetricCaption("Active Streams")
        top_row.addWidget(self.caption)
        top_row.addStretch()
        layout.addLayout(top_row)

        # Value row
        self.value_label = QLabel("0 Active • 0 Threads")
        self.value_label.setObjectName("CenterMetricValue")
        self.value_label.setFont(QFont("Segoe UI", scale(13.5), QFont.Weight.Bold))
        layout.addWidget(self.value_label)

    def update_streams(self, active: int, threads: int) -> None:
        """Update the displayed stream counts."""
        self.value_label.setText(f"{active} Active • {threads} Threads")

    def set_compact(self, compact: bool) -> None:
        self.value_label.setMinimumWidth(0)
        self.value_label.setWordWrap(compact)
        self.value_label.setFont(
            QFont("Segoe UI", scale(12 if compact else 13.5), QFont.Weight.Bold)
        )
        self.setFixedHeight(scale(86 if compact else 67))


class QueueHealthCard(QFrame):
    """Center bottom card — Queue Health.

    Shows the 'Queue Health' caption, then '24 Completed • 3 Active'.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("MetricCard")
        self.setProperty("dashboardKpi", "true")
        self.setFixedHeight(scale(67))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(scale(12), scale(10), scale(16), scale(10))
        layout.setSpacing(scale(4))

        # Top row: Caption
        top_row = QHBoxLayout()
        top_row.setSpacing(0)
        self.caption = MetricCaption("Queue Health")
        top_row.addWidget(self.caption)
        top_row.addStretch()
        layout.addLayout(top_row)

        # Value row
        self.value_label = QLabel("0 Completed • 0 Active")
        self.value_label.setObjectName("CenterMetricValue")
        self.value_label.setFont(QFont("Segoe UI", scale(13.5), QFont.Weight.Bold))
        layout.addWidget(self.value_label)

    def update_health(self, completed: int, active: int) -> None:
        """Update the displayed health metrics."""
        self.value_label.setText(f"{completed} Completed • {active} Active")

    def set_compact(self, compact: bool) -> None:
        self.value_label.setMinimumWidth(0)
        self.value_label.setWordWrap(compact)
        self.value_label.setFont(
            QFont("Segoe UI", scale(12 if compact else 13.5), QFont.Weight.Bold)
        )
        self.setFixedHeight(scale(86 if compact else 67))


class DataTransferredCard(QFrame):
    """Right wide card — Data Transferred & Throughput (Past 60 seconds).

    Left half (46%): Text metrics
    Right half (54%): ThroughputSparkline
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ChartCard")
        self.setProperty("dashboardKpi", "true")
        self.setFixedHeight(scale(146))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(scale(14), scale(14), scale(18), scale(14))
        layout.setSpacing(scale(16))

        # Left Text Half (46%)
        left_widget = QWidget()
        left_widget.setObjectName("dataTransferredContent")
        self.left_widget = left_widget
        left_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        left_widget.setMinimumWidth(scale(170))
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(scale(4))

        # Data Transferred label
        top_row = QHBoxLayout()
        top_row.setSpacing(0)
        self.transferred_label = QLabel("Data Transferred")
        self.transferred_label.setObjectName("DataTransferredLabel")
        self.transferred_label.setWordWrap(True)
        self.transferred_label.setMinimumWidth(0)
        top_row.addWidget(self.transferred_label)
        top_row.addStretch()
        left_layout.addLayout(top_row)

        # 1.42 GB Today
        self.today_value = QLabel("0 B Today")
        self.today_value.setObjectName("DataTransferredValue")
        self.today_value.setFont(QFont("Segoe UI", scale(12.5), QFont.Weight.Bold))
        left_layout.addWidget(self.today_value)

        # • 48.6 GB Total
        self.total_value = QLabel("• 0 B Total")
        self.total_value.setObjectName("DataTransferredTotal")
        self.total_value.setFont(QFont("Segoe UI", scale(12.5)))
        left_layout.addWidget(self.total_value)

        left_layout.addStretch()

        # Throughput label
        self.throughput_label = QLabel("Throughput")
        self.throughput_label.setObjectName("ThroughputLabel")
        left_layout.addWidget(self.throughput_label)

        # Past 60 seconds
        self.throughput_subtext = QLabel("60 sec")
        self.throughput_subtext.setObjectName("ThroughputSubtext")
        self.throughput_subtext.setFont(QFont("Segoe UI", scale(11.5)))
        left_layout.addWidget(self.throughput_subtext)

        layout.addWidget(left_widget, 46)

        # Right Live Sparkline (54%)
        self.sparkline = ThroughputSparkline()
        self.sparkline.setObjectName("ThroughputSparklineWidget")
        layout.addWidget(self.sparkline, 54)

    def update_transferred(self, today_gb: float, total_gb: float) -> None:
        """Update transferred data values."""
        self.today_value.setText(f"{format_bytes(round(today_gb * 1_000_000_000))} Today")
        self.total_value.setText(f"• {format_bytes(round(total_gb * 1_000_000_000))} Total")

    def set_sparkline_sample(self, bytes_per_second: float) -> None:
        """Pass throughput sample to sparkline."""
        self.sparkline.set_sample(bytes_per_second)

    def set_sample_provider(self, get_sample: Callable[[], float] | None) -> None:
        """Set the source sampled by the embedded sparkline."""
        self.sparkline.set_sample_provider(get_sample)

    def set_compact(self, compact: bool) -> None:
        """Reduce chart pressure when the dashboard is narrower than a phone layout."""
        self.left_widget.setMinimumWidth(scale(120 if compact else 170))
        self.sparkline.setMinimumWidth(0 if compact else scale(190))
        self.sparkline.setVisible(not compact)


def create_metric_cards(
    parent: QWidget | None = None,
) -> tuple[LiveBandwidthCard, ActiveStreamsCard, QueueHealthCard, DataTransferredCard]:
    """Factory to create all four metric cards for the dashboard grid."""
    return (
        LiveBandwidthCard(parent),
        ActiveStreamsCard(parent),
        QueueHealthCard(parent),
        DataTransferredCard(parent),
    )
