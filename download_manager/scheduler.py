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

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .config import DEFAULT_BANDWIDTH_SCHEDULE, parse_bandwidth_schedule
from .models import DownloadQueue

logger = logging.getLogger(__name__)


@dataclass
class ScheduledDownload:
    """A download scheduled with a cron expression."""

    url: str
    cron_expression: str
    destination: str = ""
    media_format: str = ""
    convert_profile: str = ""
    convert_quality: str = ""
    priority: int = 0
    max_retries: int = 3
    category: str = "Scheduled"
    enabled: bool = True
    last_run: float = 0.0
    next_run: float = 0.0
    run_count: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        try:
            import croniter  # type: ignore[import-untyped]
        except ImportError as exc:
            raise RuntimeError(
                "croniter package required for scheduled downloads. Install with: pip install croniter"
            ) from exc
        self._cron = croniter.croniter(self.cron_expression, datetime.now())
        self.next_run = self._cron.get_next(float)

    def should_run(self, now: float | None = None) -> bool:
        if not self.enabled:
            return False
        check_time = time.time() if now is None else now
        return check_time >= self.next_run

    def advance(self) -> None:
        self.last_run = self.next_run
        self.next_run = self._cron.get_next(float)
        self.run_count += 1


class BandwidthScheduler:
    """Time-based bandwidth scheduling."""

    def __init__(self, schedule_str: str = DEFAULT_BANDWIDTH_SCHEDULE):
        self.schedule = parse_bandwidth_schedule(schedule_str)
        self._current_limit = 0
        self._lock = threading.Lock()

    def get_current_limit(self) -> int:
        now = datetime.now().time()
        with self._lock:
            for entry in self.schedule:
                start = datetime.strptime(entry["start"], "%H:%M").time()
                end = datetime.strptime(entry["end"], "%H:%M").time()
                if start <= end:
                    if start <= now < end:
                        return int(entry["limit_bytes_per_sec"])
                else:  # Overnight schedule
                    if now >= start or now < end:
                        return int(entry["limit_bytes_per_sec"])
            return 0

    def update_schedule(self, schedule_str: str) -> None:
        with self._lock:
            self.schedule = parse_bandwidth_schedule(schedule_str)


class SmartQueueManager:
    """Manages smart queue behavior based on system conditions."""

    def __init__(self, queue: DownloadQueue, enabled: bool = True):
        self.queue = queue
        self.enabled = enabled
        self._monitor_thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._last_battery_check = 0.0
        self._last_network_check = 0.0
        self._battery_low = False
        self._network_metered = False

    def start(self) -> None:
        if not self.enabled or self._monitor_thread is not None:
            return
        self._stop_event.clear()
        self._monitor_thread = threading.Thread(target=self._monitor_loop, daemon=True)
        self._monitor_thread.start()
        logger.info("Smart queue manager started")

    def stop(self) -> None:
        self._stop_event.set()
        if self._monitor_thread is not None:
            self._monitor_thread.join(timeout=5.0)
            self._monitor_thread = None
        logger.info("Smart queue manager stopped")

    def _monitor_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self._check_conditions()
            except Exception as exc:
                logger.warning("Smart queue check failed: %s", exc)
            time.sleep(30)

    def _check_conditions(self) -> None:
        now = time.time()
        # Check battery every 5 minutes
        if now - self._last_battery_check > 300:
            self._check_battery()
            self._last_battery_check = now

        # Check network every 2 minutes
        if now - self._last_network_check > 120:
            self._check_network()
            self._last_network_check = now

        # Apply smart queue logic
        self._apply_smart_rules()

    def _check_battery(self) -> None:
        try:
            import psutil  # type: ignore[import-untyped]

            battery = psutil.sensors_battery()
            if battery:
                self._battery_low = battery.percent < 20 and not battery.power_plugged
        except Exception:
            pass

    def _check_network(self) -> None:
        self._network_metered = False

    def _apply_smart_rules(self) -> None:
        if self._battery_low:
            # Pause all non-critical downloads
            for item in self.queue.items:
                if item.is_running and item.priority < 50:
                    logger.info("Pausing %s due to low battery", item.url)
                    self.queue.pause_item(item)

        if self._network_metered:
            # Limit bandwidth for all downloads
            for item in self.queue.items:
                if item.is_running:
                    logger.info("Throttling %s due to metered network", item.url)
                    # This would integrate with bandwidth limiter


class DownloadScheduler:
    """Main scheduler that manages scheduled downloads and bandwidth schedules."""

    def __init__(
        self,
        queue: DownloadQueue,
        download_callback: Callable[[str, dict[str, Any]], None],
        bandwidth_schedule: str = DEFAULT_BANDWIDTH_SCHEDULE,
        smart_queue_enabled: bool = True,
    ):
        self.queue = queue
        self.download_callback = download_callback
        self.bandwidth_scheduler = BandwidthScheduler(bandwidth_schedule)
        self.smart_queue = SmartQueueManager(queue, smart_queue_enabled)
        self.scheduled_downloads: list[ScheduledDownload] = []
        self._scheduler_thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()

    def add_scheduled_download(self, scheduled: ScheduledDownload) -> None:
        with self._lock:
            self.scheduled_downloads.append(scheduled)
            logger.info(
                "Added scheduled download: %s (%s)", scheduled.url, scheduled.cron_expression
            )

    def remove_scheduled_download(self, url: str) -> bool:
        with self._lock:
            for i, scheduled in enumerate(self.scheduled_downloads):
                if scheduled.url == url:
                    self.scheduled_downloads.pop(i)
                    return True
        return False

    def start(self) -> None:
        if self._scheduler_thread is not None:
            return
        self._stop_event.clear()
        self._scheduler_thread = threading.Thread(target=self._scheduler_loop, daemon=True)
        self._scheduler_thread.start()
        self.smart_queue.start()
        logger.info("Download scheduler started")

    def stop(self) -> None:
        self._stop_event.set()
        if self._scheduler_thread is not None:
            self._scheduler_thread.join(timeout=5.0)
            self._scheduler_thread = None
        self.smart_queue.stop()
        logger.info("Download scheduler stopped")

    def _scheduler_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self._check_scheduled()
            except Exception as exc:
                logger.warning("Scheduler check failed: %s", exc)
            time.sleep(10)

    def _check_scheduled(self) -> None:
        now = time.time()
        with self._lock:
            for scheduled in self.scheduled_downloads:
                if scheduled.should_run(now):
                    logger.info("Running scheduled download: %s", scheduled.url)
                    kwargs = {
                        "destination": scheduled.destination,
                        "media_format": scheduled.media_format,
                        "convert_profile": scheduled.convert_profile,
                        "convert_quality": scheduled.convert_quality,
                        "priority": scheduled.priority,
                        "max_retries": scheduled.max_retries,
                    }
                    self.download_callback(scheduled.url, kwargs)
                    scheduled.advance()

    def get_current_bandwidth_limit(self) -> int:
        return self.bandwidth_scheduler.get_current_limit()

    def update_bandwidth_schedule(self, schedule_str: str) -> None:
        self.bandwidth_scheduler.update_schedule(schedule_str)
