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

"""A captured link must start on its own, with no press of the Start button.

The queue carries an ``auto_start`` flag for this: it is set by the entry points
that already mean "fetch it" (the browser extension path, the clipboard monitor,
a dropped link, the address bar) and cleared by the runner that picks the item
up. These tests pin both halves -- that the flag is set and honoured, and that
it is not honoured when the user has asked to review the queue first.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any, cast
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from download_manager.models import DownloadQueue, DownloadStatus

ROOT = Path(__file__).resolve().parents[1]
CATALOGS = ROOT / "download_manager" / "i18n" / "translations"


class _RecordingManager:
    """Stand-in for ``DownloadManager`` that writes a real file per URL."""

    def __init__(self, directory: str):
        self.output_dir = directory
        self.workers = 2
        self.calls: list[str] = []

    def download(self, url: str, **kwargs: object) -> str:
        self.calls.append(url)
        callback = kwargs.get("progress_callback")
        if callable(callback):
            callback(4, 4)
        target = Path(self.output_dir) / url.rsplit("/", 1)[-1]
        target.write_bytes(b"data")
        return str(target)


class _QueueTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.queue = DownloadQueue(storage_path=os.path.join(self.directory.name, "queue.json"))
        self.manager = _RecordingManager(self.directory.name)


class AutoStartFlagTests(_QueueTestCase):
    def test_add_url_records_the_request(self):
        status = self.queue.add_url("https://example.com/a.zip", auto_start=True)
        self.assertTrue(status.auto_start)

    def test_add_url_leaves_the_flag_off_by_default(self):
        status = self.queue.add_url("https://example.com/b.zip")
        self.assertFalse(status.auto_start)

    def test_scheduled_item_never_asks_for_an_immediate_start(self):
        """A schedule owns its own start time; racing it would defeat it."""
        status = self.queue.add_url(
            "https://example.com/c.zip", scheduled_at=time.time() + 3600, auto_start=True
        )
        self.assertFalse(status.auto_start)

    def test_auto_start_flag_does_not_survive_a_restart(self):
        self.queue.add_url("https://example.com/d.zip", auto_start=True)
        reloaded = DownloadQueue.load_from_file(self.queue.storage_path)
        self.assertFalse(reloaded.items[0].auto_start)

    def test_restored_auto_start_does_not_replay_with_a_new_capture(self):
        self.queue.add_url("https://example.com/old.zip", auto_start=True)
        reloaded = DownloadQueue.load_from_file(self.queue.storage_path)
        reloaded.add_url("https://example.com/new.zip", auto_start=True)

        reloaded.start_auto(self.manager)

        self.assertEqual(self.manager.calls, ["https://example.com/new.zip"])

    def test_running_state_is_recovered_as_paused_after_a_restart(self):
        status = self.queue.add_url("https://example.com/interrupted.zip", auto_start=True)
        status.is_running = True
        self.queue.save_to_file(self.queue.storage_path)

        restored = DownloadQueue.load_from_file(self.queue.storage_path).items[0]

        self.assertFalse(restored.auto_start)
        self.assertFalse(restored.is_running)
        self.assertTrue(restored.is_paused)

    def test_to_dict_exposes_the_flag(self):
        payload = DownloadStatus(url="https://example.com/e.zip", auto_start=True).to_dict()
        self.assertIs(payload["auto_start"], True)

    def test_from_dict_defaults_to_off_for_older_queues(self):
        restored = DownloadStatus.from_dict({"url": "https://example.com/f.zip"})
        self.assertFalse(restored.auto_start)


class AutoStartItemsTests(_QueueTestCase):
    def test_only_flagged_ready_items_are_returned(self):
        flagged = self.queue.add_url("https://example.com/yes.zip", auto_start=True)
        self.queue.add_url("https://example.com/no.zip")
        self.assertEqual(self.queue.auto_start_items(), [flagged])

    def test_paused_item_is_not_offered(self):
        flagged = self.queue.add_url("https://example.com/paused.zip", auto_start=True)
        self.queue.pause_item(flagged)
        self.assertEqual(self.queue.auto_start_items(), [])

    def test_complete_item_is_not_offered(self):
        flagged = self.queue.add_url("https://example.com/done.zip", auto_start=True)
        flagged.is_complete = True
        self.assertEqual(self.queue.auto_start_items(), [])

    def test_future_schedule_is_not_offered(self):
        self.queue.add_url(
            "https://example.com/later.zip", scheduled_at=time.time() + 3600, auto_start=True
        )
        self.assertEqual(self.queue.auto_start_items(), [])


class StartAutoTests(_QueueTestCase):
    def test_flagged_item_runs_without_a_start_all_call(self):
        self.queue.add_url("https://example.com/run.zip", auto_start=True)
        results = self.queue.start_auto(self.manager)
        self.assertEqual(self.manager.calls, ["https://example.com/run.zip"])
        self.assertEqual(len(results), 1)

    def test_unflagged_item_is_left_alone(self):
        """Pressing Start is still the way to run a deliberately queued item."""
        self.queue.add_url("https://example.com/waiting.zip")
        self.assertEqual(self.queue.start_auto(self.manager), [])
        self.assertEqual(self.manager.calls, [])

    def test_only_the_flagged_item_runs(self):
        self.queue.add_url("https://example.com/run.zip", auto_start=True)
        held = self.queue.add_url("https://example.com/held.zip")
        self.queue.start_auto(self.manager)
        self.assertEqual(self.manager.calls, ["https://example.com/run.zip"])
        self.assertFalse(held.is_complete)

    def test_flag_is_cleared_so_a_failure_is_not_retried_by_the_next_capture(self):
        status = self.queue.add_url("https://example.com/once.zip", auto_start=True)
        self.queue.start_auto(self.manager)
        self.assertFalse(status.auto_start)
        self.assertEqual(self.queue.auto_start_items(), [])

    def test_second_call_is_a_no_op(self):
        self.queue.add_url("https://example.com/twice.zip", auto_start=True)
        self.queue.start_auto(self.manager)
        self.assertEqual(self.queue.start_auto(self.manager), [])
        self.assertEqual(self.manager.calls, ["https://example.com/twice.zip"])

    def test_file_lands_in_the_manager_output_directory(self):
        self.queue.add_url("https://example.com/placed.zip", auto_start=True)
        results = self.queue.start_auto(self.manager)
        self.assertTrue(os.path.isfile(results[0]))
        self.assertTrue(results[0].startswith(self.directory.name))

    def test_failed_item_records_the_error_without_raising(self):
        class Failing(_RecordingManager):
            def download(self, url: str, **kwargs: object) -> str:
                raise OSError("connection reset")

        self.manager = Failing(self.directory.name)
        status = self.queue.add_url("https://example.com/broken.zip", auto_start=True)
        self.assertEqual(self.queue.start_auto(self.manager), [])
        self.assertIn("connection reset", status.error)


class StartItemTests(_QueueTestCase):
    """An explicit request for one item, from the progress panel."""

    def test_item_runs_even_though_it_was_never_flagged(self):
        status = self.queue.add_url("https://example.com/asked.zip")
        self.queue.start_item(self.manager, status)
        self.assertEqual(self.manager.calls, ["https://example.com/asked.zip"])

    def test_asking_clears_the_flag_so_it_cannot_be_run_twice(self):
        status = self.queue.add_url("https://example.com/asked.zip", auto_start=True)
        self.queue.start_item(self.manager, status)
        self.assertFalse(status.auto_start)
        self.assertEqual(self.queue.auto_start_items(), [])

    def test_the_rest_of_the_queue_is_left_out_of_it(self):
        wanted = self.queue.add_url("https://example.com/wanted.zip")
        other = self.queue.add_url("https://example.com/other.zip")
        self.queue.start_item(self.manager, wanted)
        self.assertEqual(self.manager.calls, ["https://example.com/wanted.zip"])
        self.assertFalse(other.is_complete)
        self.assertFalse(other.is_running)

    def test_a_paused_item_starts_rather_than_staying_paused(self):
        status = self.queue.add_url("https://example.com/paused.zip")
        self.queue.pause_item(status)
        self.queue.start_item(self.manager, status)
        self.assertFalse(status.is_paused)
        self.assertEqual(self.manager.calls, ["https://example.com/paused.zip"])

    def test_a_completed_item_is_not_downloaded_again(self):
        status = self.queue.add_url("https://example.com/done.zip")
        self.queue.start_item(self.manager, status)
        self.assertEqual(len(self.manager.calls), 1)
        self.queue.start_item(self.manager, status)
        self.assertEqual(len(self.manager.calls), 1)

    def test_deleted_completed_file_is_not_downloaded_again_after_restart(self):
        status = self.queue.add_url("https://example.com/deleted.zip")
        self.queue.start_item(self.manager, status)
        Path(status.destination).unlink()
        restored = DownloadQueue.load_from_file(self.queue.storage_path)

        restored.start_all(self.manager)

        self.assertEqual(self.manager.calls, ["https://example.com/deleted.zip"])

    def test_an_item_from_another_queue_is_refused(self):
        other = DownloadQueue(storage_path=os.path.join(self.directory.name, "other.json"))
        stranger = other.add_url("https://example.com/stranger.zip")
        self.assertEqual(self.queue.start_item(self.manager, stranger), [])
        self.assertEqual(self.manager.calls, [])


class RetryItemTests(_QueueTestCase):
    """A failed download needs one thing above all: a way to try again."""

    def _failed(self, url: str = "https://example.com/broken.zip") -> DownloadStatus:
        class Failing(_RecordingManager):
            def download(self, url: str, **kwargs: object) -> str:
                raise OSError("connection reset")

        self.manager = Failing(self.directory.name)
        status = self.queue.add_url(url)
        self.queue.start_item(self.manager, status)
        self.assertIn("connection reset", status.error)
        return status

    def test_a_failed_item_can_be_retried(self):
        status = self._failed()
        self.assertTrue(self.queue.retry_item(status))

    def test_retrying_clears_the_error(self):
        """Otherwise the panel keeps reporting a failure that is no longer current."""
        status = self._failed()
        self.queue.retry_item(status)
        self.assertEqual(status.error, "")

    def test_retrying_costs_one_of_the_retry_budget(self):
        status = self._failed()
        before = status.retry_count
        self.queue.retry_item(status)
        self.assertEqual(status.retry_count, before + 1)

    def test_retrying_does_not_run_it_by_itself(self):
        """Re-arming and running are separate: the panel says so before anything moves."""
        status = self._failed()
        self.queue.retry_item(status)
        self.assertFalse(status.is_running)

    def test_an_item_that_did_not_fail_is_not_retried(self):
        status = self.queue.add_url("https://example.com/ok.zip")
        self.assertFalse(self.queue.retry_item(status))

    def test_a_completed_item_is_not_retried(self):
        status = self.queue.add_url("https://example.com/done.zip")
        self.queue.start_item(self.manager, status)
        status.error = "late failure notice"
        self.assertFalse(self.queue.retry_item(status))

    def test_an_item_out_of_retries_says_so(self):
        status = self._failed()
        status.retry_count = status.max_retries
        self.assertFalse(self.queue.retry_item(status))

    def test_a_paused_failed_item_is_readied_by_a_retry(self):
        status = self._failed()
        status.is_paused = True
        self.queue.retry_item(status)
        self.assertFalse(status.is_paused)

    def test_a_pending_cancel_is_cleared_so_the_retry_can_run(self):
        status = self._failed()
        status.ensure_cancel_event().set()
        self.queue.retry_item(status)
        assert status.cancel_event is not None
        self.assertFalse(status.cancel_event.is_set())

    def test_the_budget_is_shared_with_the_automatic_retries(self):
        """Pressing retry cannot buy fresh attempts: the budget only goes down."""
        status = self._failed()
        already_spent = status.retry_count
        accepted = sum(1 for _ in range(status.max_retries + 4) if self.queue.retry_item(status))
        self.assertLessEqual(accepted, status.max_retries - already_spent)
        self.assertLessEqual(status.retry_count, status.max_retries)
        self.assertFalse(self.queue.retry_item(status))

    def test_start_all_still_runs_unflagged_items(self):
        """The refactor into ``_execute`` must not narrow the manual button."""
        self.queue.add_url("https://example.com/manual.zip")
        self.queue.start_all(self.manager)
        self.assertEqual(self.manager.calls, ["https://example.com/manual.zip"])


class AutoStartSettingTests(unittest.TestCase):
    def test_default_config_does_not_auto_start_downloads(self):
        from download_manager.config_manager import DEFAULT_CONFIG

        # New downloads wait for the IDM-style popup Start control unless the
        # user explicitly enables auto-start in settings.
        self.assertIs(DEFAULT_CONFIG["features"]["auto_start_downloads"], False)
        self.assertIs(DEFAULT_CONFIG["features"]["auto_start"], False)
        self.assertIs(DEFAULT_CONFIG["features"]["auto_resume_incomplete"], False)


class TranslationTests(unittest.TestCase):
    def test_setting_keys_exist_in_every_language(self):
        """A raw key in the settings dialog would be visible to the user."""
        for path in sorted(CATALOGS.glob("*.json")):
            catalog = json.loads(path.read_text("utf-8"))
            for key in (
                "settings.auto_start_downloads",
                "settings.auto_start_downloads_tooltip",
            ):
                self.assertIn(key, catalog, f"{path.name} is missing {key}")


class WindowAutoStartTests(unittest.TestCase):
    """The window must request an automatic start for every entry point."""

    @classmethod
    def setUpClass(cls) -> None:
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        from download_manager.ui.main_window import DownloadWindow
        from download_manager.ui.theme import set_scale_factor

        set_scale_factor(1.0)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.window = DownloadWindow(queue_path=os.path.join(self.directory.name, "queue.json"))
        self.addCleanup(self.window.close)
        self.manager = _RecordingManager(self.directory.name)
        self.window.manager = self.manager
        self.window._probe_then_confirm = lambda url, scheduled_at: self.window._queue_url(
            url,
            scheduled_at,
            "",
            auto_start=self.window._auto_start_downloads(),
        )

    def _enable(self, enabled: bool = True) -> None:
        self.window.config_manager.config.setdefault("features", {})["auto_start_downloads"] = (
            enabled
        )

    def _drain(self) -> None:
        """Wait for the automatic-start runner so assertions need no sleeping."""
        self.window._start_auto_items()
        thread = self.window._runner_thread
        if thread is not None:
            thread.join(timeout=5)

    def test_setting_is_read_from_config(self):
        self._enable(True)
        self.assertTrue(self.window._auto_start_downloads())
        self._enable(False)
        self.assertFalse(self.window._auto_start_downloads())

    def test_missing_config_key_defaults_to_off(self):
        self.window.config_manager.config.pop("features", None)
        self.assertFalse(self.window._auto_start_downloads())

    def test_add_from_address_bar_starts_immediately(self):
        self._enable(True)
        self.window.url_field.setText("https://example.com/paste.zip")
        self.window.add_url_to_queue()
        self._drain()
        self.assertEqual(self.manager.calls, ["https://example.com/paste.zip"])

    def test_disabled_setting_waits_for_the_start_button(self):
        self._enable(False)
        self.window.url_field.setText("https://example.com/held.zip")
        self.window.add_url_to_queue()
        self.window._render_queue()
        self.assertEqual(self.manager.calls, [])
        self.assertEqual(len(self.window.queue.auto_start_items()), 0)

    def test_clipboard_monitor_entry_starts_immediately(self):
        self._enable(True)
        self.window._clipboard_monitor_enabled = True
        with patch("download_manager.ui.main_window.QApplication.clipboard") as clipboard:
            clipboard.return_value.text.return_value = "https://example.com/copy.zip"
            self.window._on_clipboard_changed()
        self._drain()
        self.assertEqual(self.manager.calls, ["https://example.com/copy.zip"])

    def test_dropped_link_starts_immediately(self):
        self._enable(True)
        event = _FakeDropEvent("https://example.com/drop.zip")
        self.window.dropEvent(event)
        self._drain()
        self.assertEqual(self.manager.calls, ["https://example.com/drop.zip"])
        self.assertTrue(event.accepted)

    def test_scheduled_entry_is_not_started_early(self):
        """Scheduling must still win over auto-start."""
        self._enable(True)
        self.window.schedule_checkbox.setChecked(True)
        self.window.schedule_time_input.setDateTime(
            self.window.schedule_time_input.dateTime().addDays(1)
        )
        self.window.url_field.setText("https://example.com/scheduled.zip")
        self.window.add_url_to_queue()
        self._drain()
        self.assertEqual(self.manager.calls, [])

    def test_kick_is_skipped_while_a_batch_is_already_running(self):
        self._enable(True)
        self.window.queue.add_url("https://example.com/inflight.zip", auto_start=True)
        alive = _AliveThread()
        self.window._runner_thread = alive
        self.window._start_auto_items()
        self.assertIs(self.window._runner_thread, alive)

    def test_auto_start_arriving_during_a_download_starts_concurrently(self):
        from threading import Event

        first_started = Event()
        second_started = Event()
        release_downloads = Event()

        class _BlockingManager(_RecordingManager):
            max_concurrent_downloads = 2

            def download(self, url: str, **kwargs: object) -> str:
                if url.endswith("first.zip"):
                    first_started.set()
                elif url.endswith("second.zip"):
                    second_started.set()
                release_downloads.wait(timeout=5)
                target = Path(self.output_dir) / url.rsplit("/", 1)[-1]
                target.write_bytes(b"data")
                return str(target)

        self._enable(True)
        self.manager = _BlockingManager(self.directory.name)
        self.window.manager = cast(Any, self.manager)
        manual = self.window.queue.add_url("https://example.com/manual.zip")
        self.window.queue.add_url("https://example.com/first.zip", auto_start=True)
        self.window._start_auto_items()
        self.assertTrue(first_started.wait(timeout=2))

        self.window.queue.add_url("https://example.com/second.zip", auto_start=True)
        self.window._start_auto_items()
        try:
            self.assertTrue(second_started.wait(timeout=2))
            self.assertFalse(manual.is_running)
        finally:
            release_downloads.set()
            runner = self.window._runner_thread
            if runner is not None:
                runner.join(timeout=5)
        self.assertFalse(manual.is_complete)


class _AliveThread:
    """Stand-in for a runner thread that has not finished yet."""

    def is_alive(self) -> bool:
        return True


class _FakeMimeData:
    def __init__(self, url: str):
        self._url = url

    def hasUrls(self) -> bool:
        return True

    def urls(self):
        from PySide6.QtCore import QUrl

        return [QUrl(self._url)]


class _FakeDropEvent:
    def __init__(self, url: str):
        self._mime = _FakeMimeData(url)
        self.accepted = False

    def mimeData(self):
        return self._mime

    def acceptProposedAction(self) -> None:
        self.accepted = True


if __name__ == "__main__":
    unittest.main()
