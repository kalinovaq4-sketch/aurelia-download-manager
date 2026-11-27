from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Property, QObject, Signal, Slot

from download_manager.config_manager import ConfigManager
from download_manager.ui.viewmodels.base import BaseViewModel


@dataclass
class BandwidthWindow:
    start: str
    end: str
    limit_kibps: int


class SchedulerViewModel(BaseViewModel):
    """View model for download scheduler and bandwidth scheduling."""

    schedule_changed = Signal()
    bandwidth_changed = Signal()
    smart_queue_changed = Signal()

    def __init__(self, config_manager: ConfigManager, parent: QObject | None = None):
        super().__init__(parent)
        self._config = config_manager

        # Main schedule
        self._enabled = config_manager.get("scheduler.enabled", False)
        self._start_time = config_manager.get("scheduler.start_time", "01:00")
        self._stop_time = config_manager.get("scheduler.stop_time", "06:00")

        # Bandwidth schedule
        self._bandwidth_windows: list[BandwidthWindow] = self._load_bandwidth_schedule()

        # Smart queue
        self._smart_queue_enabled = config_manager.get("download.smart_queue", True)
        self._priority_boost_active = config_manager.get("scheduler.priority_boost", True)
        self._max_concurrent_active = config_manager.get("scheduler.max_concurrent", 3)

    def _load_bandwidth_schedule(self) -> list[BandwidthWindow]:
        schedule_str = self._config.get("download.bandwidth_schedule", "")
        windows = []
        if schedule_str:
            for part in schedule_str.split(";"):
                part = part.strip()
                if not part:
                    continue
                try:
                    time_range, limit = part.split("=", 1)
                    start_str, end_str = time_range.split("-")
                    windows.append(
                        BandwidthWindow(
                            start=start_str.strip(),
                            end=end_str.strip(),
                            limit_kibps=max(0, int(limit.strip()) * 1024),
                        )
                    )
                except (ValueError, IndexError):
                    pass
        return windows

    def _save_bandwidth_schedule(self) -> None:
        parts = []
        for w in self._bandwidth_windows:
            parts.append(f"{w.start}-{w.end}={w.limit_kibps // 1024}")
        self._config.set("download.bandwidth_schedule", ";".join(parts))

    @Property(bool, notify=schedule_changed)
    def enabled(self) -> bool:
        return self._enabled

    @Slot(bool)
    def set_enabled(self, enabled: bool) -> None:
        if enabled != self._enabled:
            self._enabled = enabled
            self._config.set("scheduler.enabled", enabled)
            self.schedule_changed.emit()

    @Property(str, notify=schedule_changed)
    def start_time(self) -> str:
        return self._start_time

    @Slot(str)
    def set_start_time(self, time: str) -> None:
        if time != self._start_time:
            self._start_time = time
            self._config.set("scheduler.start_time", time)
            self.schedule_changed.emit()

    @Property(str, notify=schedule_changed)
    def stop_time(self) -> str:
        return self._stop_time

    @Slot(str)
    def set_stop_time(self, time: str) -> None:
        if time != self._stop_time:
            self._stop_time = time
            self._config.set("scheduler.stop_time", time)
            self.schedule_changed.emit()

    @Property(list, notify=bandwidth_changed)
    def bandwidth_windows(self) -> list[BandwidthWindow]:
        return self._bandwidth_windows

    @Slot(str, str, int)
    def add_bandwidth_window(self, start: str, end: str, limit_kibps: int) -> None:
        self._bandwidth_windows.append(BandwidthWindow(start, end, max(0, limit_kibps)))
        self._save_bandwidth_schedule()
        self.bandwidth_changed.emit()

    @Slot(int)
    def remove_bandwidth_window(self, index: int) -> None:
        if 0 <= index < len(self._bandwidth_windows):
            self._bandwidth_windows.pop(index)
            self._save_bandwidth_schedule()
            self.bandwidth_changed.emit()

    @Property(bool, notify=smart_queue_changed)
    def smart_queue_enabled(self) -> bool:
        return self._smart_queue_enabled

    @Slot(bool)
    def set_smart_queue_enabled(self, enabled: bool) -> None:
        if enabled != self._smart_queue_enabled:
            self._smart_queue_enabled = enabled
            self._config.set("download.smart_queue", enabled)
            self.smart_queue_changed.emit()

    @Property(bool, notify=smart_queue_changed)
    def priority_boost_active(self) -> bool:
        return self._priority_boost_active

    @Slot(bool)
    def set_priority_boost_active(self, enabled: bool) -> None:
        if enabled != self._priority_boost_active:
            self._priority_boost_active = enabled
            self._config.set("scheduler.priority_boost", enabled)
            self.smart_queue_changed.emit()

    @Property(int, notify=smart_queue_changed)
    def max_concurrent_active(self) -> int:
        return self._max_concurrent_active

    @Slot(int)
    def set_max_concurrent_active(self, value: int) -> None:
        if value != self._max_concurrent_active:
            self._max_concurrent_active = max(1, min(10, value))
            self._config.set("scheduler.max_concurrent", self._max_concurrent_active)
            self.smart_queue_changed.emit()

    @Slot()
    def save(self) -> None:
        self._config.save()

    @Property(str, notify=schedule_changed)
    def next_run(self) -> str:
        # Calculate next scheduled run time
        from datetime import datetime, timedelta

        try:
            start = datetime.strptime(self._start_time, "%H:%M").time()
            now = datetime.now()
            next_run = datetime.combine(now.date(), start)
            if next_run <= now:
                next_run += timedelta(days=1)
            return next_run.strftime("%Y-%m-%d %H:%M")
        except ValueError:
            return "Invalid time"
