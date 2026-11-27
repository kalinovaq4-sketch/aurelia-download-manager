import subprocess
import sys
import tempfile
import unittest
from datetime import datetime as DateTime
from types import SimpleNamespace
from unittest.mock import Mock, patch

from download_manager.models import DownloadQueue
from download_manager.scheduler import (
    BandwidthScheduler,
    DownloadScheduler,
    ScheduledDownload,
    SmartQueueManager,
)


class SchedulerTests(unittest.TestCase):
    def test_package_import_does_not_eagerly_import_croniter(self):
        script = "import sys; import download_manager; assert 'croniter' not in sys.modules"
        subprocess.run([sys.executable, "-c", script], check=True)

    def test_schedule_imports_after_pyside_hook_is_active(self):
        from PySide6 import QtCore

        self.assertIsNotNone(QtCore)

        scheduled = ScheduledDownload("https://example.com/file", "* * * * *")

        self.assertGreater(scheduled.next_run, 0)

    def test_scheduled_download_runs_and_advances(self):
        scheduled = ScheduledDownload("https://example.com/file", "* * * * *")
        original_next_run = scheduled.next_run

        self.assertFalse(scheduled.should_run(original_next_run - 1))
        self.assertTrue(scheduled.should_run(original_next_run))
        scheduled.next_run = 1
        self.assertFalse(scheduled.should_run(0))
        scheduled.next_run = original_next_run
        scheduled.advance()

        self.assertEqual(scheduled.last_run, original_next_run)
        self.assertGreater(scheduled.next_run, original_next_run)
        self.assertEqual(scheduled.run_count, 1)
        scheduled.enabled = False
        self.assertFalse(scheduled.should_run(scheduled.next_run))

    def test_bandwidth_schedule_handles_daytime_and_overnight_ranges(self):
        daytime = BandwidthScheduler("09:00-17:00=5")
        overnight = BandwidthScheduler("22:00-06:00=3")

        with patch("download_manager.scheduler.datetime", wraps=DateTime) as datetime_mock:
            datetime_mock.now.return_value = DateTime(2026, 1, 1, 12, 0)
            self.assertEqual(daytime.get_current_limit(), 5 * 1024)
            self.assertEqual(overnight.get_current_limit(), 0)

            datetime_mock.now.return_value = DateTime(2026, 1, 1, 23, 0)
            self.assertEqual(overnight.get_current_limit(), 3 * 1024)

            datetime_mock.now.return_value = DateTime(2026, 1, 1, 5, 0)
            self.assertEqual(overnight.get_current_limit(), 3 * 1024)

        daytime.update_schedule("invalid")
        self.assertEqual(daytime.get_current_limit(), 0)

    def test_download_scheduler_dispatches_due_jobs_and_removes_them(self):
        with tempfile.TemporaryDirectory() as directory:
            queue = DownloadQueue(f"{directory}/queue.json")
            callback = Mock()
            scheduler = DownloadScheduler(queue, callback, smart_queue_enabled=False)
            scheduled = ScheduledDownload(
                "https://example.com/file", "* * * * *", destination="downloads"
            )
            scheduled.next_run = 0
            scheduler.add_scheduled_download(scheduled)

            scheduler._check_scheduled()

            callback.assert_called_once_with(
                "https://example.com/file",
                {
                    "destination": "downloads",
                    "media_format": "",
                    "convert_profile": "",
                    "convert_quality": "",
                    "priority": 0,
                    "max_retries": 3,
                },
            )
            self.assertEqual(scheduled.run_count, 1)
            self.assertTrue(scheduler.remove_scheduled_download(scheduled.url))
            self.assertFalse(scheduler.remove_scheduled_download(scheduled.url))
            scheduler.stop()

    def test_smart_queue_pauses_only_noncritical_running_downloads(self):
        queue = Mock()
        low_priority = SimpleNamespace(is_running=True, priority=10, url="low")
        critical = SimpleNamespace(is_running=True, priority=50, url="critical")
        stopped = SimpleNamespace(is_running=False, priority=0, url="stopped")
        queue.items = [low_priority, critical, stopped]
        manager = SmartQueueManager(queue)
        manager._battery_low = True

        manager._apply_smart_rules()

        queue.pause_item.assert_called_once_with(low_priority)

    def test_battery_check_uses_available_sensor_and_tolerates_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = SmartQueueManager(DownloadQueue(f"{directory}/queue.json"))

            with patch(
                "psutil.sensors_battery",
                return_value=SimpleNamespace(percent=10, power_plugged=False),
            ):
                manager._check_battery()
            self.assertTrue(manager._battery_low)

            with patch("psutil.sensors_battery", side_effect=RuntimeError("unavailable")):
                manager._check_battery()
            self.assertTrue(manager._battery_low)

    def test_smart_queue_checks_conditions_at_configured_intervals(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = SmartQueueManager(DownloadQueue(f"{directory}/queue.json"))

            with (
                patch("download_manager.scheduler.time.time", side_effect=[1000, 1100, 1301]),
                patch.object(manager, "_check_battery") as battery,
                patch.object(manager, "_check_network") as network,
                patch.object(manager, "_apply_smart_rules") as rules,
            ):
                manager._check_conditions()
                manager._check_conditions()
                manager._check_conditions()

        self.assertEqual(battery.call_count, 2)
        self.assertEqual(network.call_count, 2)
        self.assertEqual(rules.call_count, 3)

    def test_smart_queue_start_is_idempotent_and_stop_joins(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = SmartQueueManager(DownloadQueue(f"{directory}/queue.json"))
            fake_thread = Mock()

            with patch(
                "download_manager.scheduler.threading.Thread", return_value=fake_thread
            ) as thread_factory:
                manager.start()
                manager.start()
                manager.stop()

        thread_factory.assert_called_once()
        fake_thread.start.assert_called_once()
        fake_thread.join.assert_called_once_with(timeout=5.0)

    def test_download_scheduler_start_and_stop_manage_threads(self):
        with tempfile.TemporaryDirectory() as directory:
            scheduler = DownloadScheduler(
                DownloadQueue(f"{directory}/queue.json"), Mock(), smart_queue_enabled=False
            )
            fake_thread = Mock()

            with patch(
                "download_manager.scheduler.threading.Thread", return_value=fake_thread
            ) as thread_factory:
                scheduler.start()
                scheduler.start()
                scheduler.stop()

        thread_factory.assert_called_once()
        fake_thread.start.assert_called_once()
        fake_thread.join.assert_called_once_with(timeout=5.0)


if __name__ == "__main__":
    unittest.main()
