from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import time as dt_time

from ..protocols import SchedulerProtocol

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class BandwidthWindow:
    start: str
    end: str
    limit_kibps: int


class SchedulerService(SchedulerProtocol):
    def __init__(
        self,
        enabled: bool = False,
        start_time: str = "01:00",
        stop_time: str = "06:00",
        bandwidth_schedule: list[BandwidthWindow] | None = None,
    ):
        self._enabled = enabled
        self._start_time = self._parse_time(start_time)
        self._stop_time = self._parse_time(stop_time)
        self._bandwidth_schedule = bandwidth_schedule or []
        self._inside_window = False

    def _parse_time(self, time_str: str) -> dt_time:
        parts = time_str.split(":")
        hour = int(parts[0])
        minute = int(parts[1]) if len(parts) > 1 else 0
        return dt_time(hour, minute)

    @property
    def enabled(self) -> bool:
        return self._enabled

    @enabled.setter
    def enabled(self, value: bool) -> None:
        self._enabled = value

    @property
    def start_time(self) -> str:
        return self._start_time.strftime("%H:%M")

    @property
    def stop_time(self) -> str:
        return self._stop_time.strftime("%H:%M")

    def is_in_window(self) -> bool:
        if not self._enabled:
            return True
        from datetime import datetime

        now = datetime.now().time()
        if self._start_time <= self._stop_time:
            return self._start_time <= now < self._stop_time
        else:
            # Overnight window
            return now >= self._start_time or now < self._stop_time

    def get_current_limit(self) -> int | None:
        """Get current bandwidth limit in KiB/s, or None if unlimited."""
        if not self._bandwidth_schedule:
            return None
        from datetime import datetime

        now = datetime.now().time()
        for window in self._bandwidth_schedule:
            start = self._parse_time(window.start)
            end = self._parse_time(window.end)
            if start <= end:
                if start <= now < end:
                    return window.limit_kibps
            else:
                if now >= start or now < end:
                    return window.limit_kibps
        return None

    def get_next_window(self) -> tuple[str, str] | None:
        """Get next scheduled window as (start, end) strings."""
        if not self._enabled:
            return None
        return (self.start_time, self.stop_time)

    def check_window_change(self) -> bool:
        """Check if window state changed since last call. Returns True if changed."""
        new_state = self.is_in_window()
        if new_state != self._inside_window:
            self._inside_window = new_state
            logger.info("Scheduler window state changed: inside=%s", new_state)
            return True
        return False
