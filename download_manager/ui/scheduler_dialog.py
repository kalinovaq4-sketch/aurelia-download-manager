from __future__ import annotations

from PySide6.QtCore import QTime
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QRadioButton,
    QSpinBox,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from download_manager.i18n import tr


class SchedulerDialog(QDialog):
    """IDM-style Scheduler dialog with daily/weekly/monthly schedules."""

    def __init__(
        self,
        start_time: str = "01:00",
        stop_time: str = "06:00",
        enabled: bool = False,
        action: str = "none",
        schedule_type: str = "daily",
        schedule_days: int = 0,  # bitmask for weekly
        schedule_day: int = 1,  # day of month for monthly
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("scheduler.title"))
        self.setModal(True)
        self.setMinimumWidth(scale(480))
        self._schedule_type = schedule_type
        self._schedule_days = schedule_days
        self._schedule_day = schedule_day
        self._build_ui()
        self._load_values(start_time, stop_time, enabled, action)

    def _build_ui(self) -> None:
        from download_manager.ui.theme import scale

        root = QVBoxLayout(self)
        root.setContentsMargins(scale(16), scale(16), scale(16), scale(16))
        root.setSpacing(scale(12))

        # Schedule type selection
        type_group = QGroupBox(tr("scheduler.schedule_type"))
        type_layout = QVBoxLayout(type_group)
        type_layout.setSpacing(scale(8))

        self.type_group = QButtonGroup(self)
        self.type_group.setExclusive(True)

        self.daily_radio = QRadioButton(tr("scheduler.daily"))
        self.daily_radio.setChecked(True)
        self.daily_radio.toggled.connect(lambda: self._on_type_changed("daily"))
        self.type_group.addButton(self.daily_radio)
        type_layout.addWidget(self.daily_radio)

        self.weekly_radio = QRadioButton(tr("scheduler.weekly"))
        self.weekly_radio.toggled.connect(lambda: self._on_type_changed("weekly"))
        self.type_group.addButton(self.weekly_radio)
        type_layout.addWidget(self.weekly_radio)

        self.monthly_radio = QRadioButton(tr("scheduler.monthly"))
        self.monthly_radio.toggled.connect(lambda: self._on_type_changed("monthly"))
        self.type_group.addButton(self.monthly_radio)
        type_layout.addWidget(self.monthly_radio)

        self.once_radio = QRadioButton(tr("scheduler.once"))
        self.once_radio.toggled.connect(lambda: self._on_type_changed("once"))
        self.type_group.addButton(self.once_radio)
        type_layout.addWidget(self.once_radio)

        root.addWidget(type_group)

        # Time settings (dynamic based on type)
        self.time_stack = QWidget()
        self.time_layout = QVBoxLayout(self.time_stack)
        self.time_layout.setContentsMargins(0, 0, 0, 0)
        self.time_layout.setSpacing(scale(8))

        # Daily/Weekly time settings
        self.daily_widget = QWidget()
        daily_layout = QFormLayout(self.daily_widget)
        daily_layout.setVerticalSpacing(scale(8))

        self.start_time = QTimeEdit()
        self.start_time.setDisplayFormat("HH:mm")
        self.start_time.setTime(QTime(1, 0))
        daily_layout.addRow(tr("scheduler.start_time"), self.start_time)

        self.stop_time = QTimeEdit()
        self.stop_time.setDisplayFormat("HH:mm")
        self.stop_time.setTime(QTime(6, 0))
        daily_layout.addRow(tr("scheduler.stop_time"), self.stop_time)

        self.time_layout.addWidget(self.daily_widget)

        # Weekly days
        self.weekly_widget = QWidget()
        weekly_layout = QVBoxLayout(self.weekly_widget)
        weekly_layout.setContentsMargins(0, 0, 0, 0)
        weekly_layout.setSpacing(scale(6))

        days_layout = QHBoxLayout()
        days_layout.setSpacing(scale(4))
        self.day_checkboxes = {}
        for i, day_key in enumerate(
            [
                "scheduler.monday",
                "scheduler.tuesday",
                "scheduler.wednesday",
                "scheduler.thursday",
                "scheduler.friday",
                "scheduler.saturday",
                "scheduler.sunday",
            ]
        ):
            cb = QCheckBox(tr(day_key))
            cb.setProperty("day_index", i)
            self.day_checkboxes[i] = cb
            days_layout.addWidget(cb)
        weekly_layout.addLayout(days_layout)

        # Time for weekly
        weekly_time = QFormLayout()
        self.weekly_start = QTimeEdit()
        self.weekly_start.setDisplayFormat("HH:mm")
        self.weekly_start.setTime(QTime(1, 0))
        weekly_time.addRow(tr("scheduler.start_time"), self.weekly_start)

        self.weekly_stop = QTimeEdit()
        self.weekly_stop.setDisplayFormat("HH:mm")
        self.weekly_stop.setTime(QTime(6, 0))
        weekly_time.addRow(tr("scheduler.stop_time"), self.weekly_stop)
        weekly_layout.addLayout(weekly_time)

        self.time_layout.addWidget(self.weekly_widget)

        # Monthly
        self.monthly_widget = QWidget()
        monthly_layout = QFormLayout(self.monthly_widget)
        monthly_layout.setVerticalSpacing(scale(8))

        self.monthly_day = QSpinBox()
        self.monthly_day.setRange(1, 31)
        self.monthly_day.setValue(1)
        self.monthly_day.setSpecialValueText(tr("scheduler.last_day"))
        monthly_layout.addRow(tr("scheduler.day_of_month"), self.monthly_day)

        self.monthly_start = QTimeEdit()
        self.monthly_start.setDisplayFormat("HH:mm")
        self.monthly_start.setTime(QTime(1, 0))
        monthly_layout.addRow(tr("scheduler.start_time"), self.monthly_start)

        self.monthly_stop = QTimeEdit()
        self.monthly_stop.setDisplayFormat("HH:mm")
        self.monthly_stop.setTime(QTime(6, 0))
        monthly_layout.addRow(tr("scheduler.stop_time"), self.monthly_stop)

        self.time_layout.addWidget(self.monthly_widget)

        # Once
        self.once_widget = QWidget()
        once_layout = QFormLayout(self.once_widget)
        once_layout.setVerticalSpacing(scale(8))

        self.once_datetime = QDateTimeEdit()
        self.once_datetime.setDisplayFormat("yyyy-MM-dd HH:mm")
        self.once_datetime.setDateTime(
            self.once_datetime.dateTime().currentDateTime().addSecs(3600)
        )
        once_layout.addRow(tr("scheduler.date_time"), self.once_datetime)

        self.time_layout.addWidget(self.once_widget)

        root.addWidget(self.time_stack)

        # Options
        options_group = QGroupBox(tr("scheduler.options"))
        options_layout = QVBoxLayout(options_group)
        options_layout.setSpacing(scale(8))

        self.enabled_checkbox = QCheckBox(tr("scheduler.enabled"))
        options_layout.addWidget(self.enabled_checkbox)

        self.dialup_checkbox = QCheckBox(tr("scheduler.dialup"))
        self.dialup_checkbox.setToolTip(tr("scheduler.dialup_tooltip"))
        options_layout.addWidget(self.dialup_checkbox)

        self.hangup_checkbox = QCheckBox(tr("scheduler.hangup"))
        self.hangup_checkbox.setToolTip(tr("scheduler.hangup_tooltip"))
        options_layout.addWidget(self.hangup_checkbox)

        self.only_if_idle_checkbox = QCheckBox(tr("scheduler.only_if_idle"))
        options_layout.addWidget(self.only_if_idle_checkbox)

        root.addWidget(options_group)

        # Completion action
        action_group = QGroupBox(tr("scheduler.completion_action"))
        action_layout = QFormLayout(action_group)

        self.action_combo = QComboBox()
        for value, key in (
            ("none", "completion.none"),
            ("exit", "completion.exit"),
            ("sleep", "completion.sleep"),
            ("shutdown", "completion.shutdown"),
            ("hibernate", "completion.hibernate"),
        ):
            self.action_combo.addItem(tr(key), value)
        action_layout.addRow(tr("completion.action"), self.action_combo)

        root.addWidget(action_group)

        # Buttons
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        # Initialize visibility
        self._on_type_changed("daily")

    def _on_type_changed(self, schedule_type: str) -> None:
        self._schedule_type = schedule_type
        self.daily_widget.setVisible(schedule_type == "daily")
        self.weekly_widget.setVisible(schedule_type == "weekly")
        self.monthly_widget.setVisible(schedule_type == "monthly")
        self.once_widget.setVisible(schedule_type == "once")

    def _load_values(
        self,
        start_time: str,
        stop_time: str,
        enabled: bool,
        action: str,
    ) -> None:
        self.enabled_checkbox.setChecked(enabled)

        # Parse start/stop times
        start = QTime.fromString(start_time, "HH:mm")
        stop = QTime.fromString(stop_time, "HH:mm")
        if start.isValid():
            self.start_time.setTime(start)
            self.weekly_start.setTime(start)
            self.monthly_start.setTime(start)
        if stop.isValid():
            self.stop_time.setTime(stop)
            self.weekly_stop.setTime(stop)
            self.monthly_stop.setTime(stop)

        index = self.action_combo.findData(action)
        self.action_combo.setCurrentIndex(max(0, index))

    def values(self) -> tuple[bool, str, str, str, str, int, int]:
        """Return (enabled, start_time, stop_time, action, schedule_type, schedule_days, schedule_day)."""
        # Get times based on schedule type
        if self._schedule_type == "daily":
            start = self.start_time.time().toString("HH:mm")
            stop = self.stop_time.time().toString("HH:mm")
            schedule_days = 0
            schedule_day = 1
        elif self._schedule_type == "weekly":
            start = self.weekly_start.time().toString("HH:mm")
            stop = self.weekly_stop.time().toString("HH:mm")
            schedule_days = 0
            for i, cb in self.day_checkboxes.items():
                if cb.isChecked():
                    schedule_days |= 1 << i
            schedule_day = 1
        elif self._schedule_type == "monthly":
            start = self.monthly_start.time().toString("HH:mm")
            stop = self.monthly_stop.time().toString("HH:mm")
            schedule_days = 0
            schedule_day = self.monthly_day.value()
        else:  # once
            dt = self.once_datetime.dateTime()
            start = dt.toString("HH:mm")
            stop = dt.toString("HH:mm")
            schedule_days = 0
            schedule_day = 1

        return (
            self.enabled_checkbox.isChecked(),
            start,
            stop,
            str(self.action_combo.currentData() or "none"),
            self._schedule_type,
            schedule_days,
            schedule_day,
        )

    def get_dialup(self) -> bool:
        return self.dialup_checkbox.isChecked()

    def get_hangup(self) -> bool:
        return self.hangup_checkbox.isChecked()

    def get_only_if_idle(self) -> bool:
        return self.only_if_idle_checkbox.isChecked()


def scale(value: float) -> int:
    """Simple scale function for DPI awareness."""
    from download_manager.ui.theme import scale as theme_scale

    return theme_scale(value)
