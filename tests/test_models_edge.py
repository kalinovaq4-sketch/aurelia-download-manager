import os
import tempfile
import time
import unittest
from threading import Event, Thread

from download_manager.models import DownloadQueue


class DownloadQueueEdgeTests(unittest.TestCase):
    def test_add_url_returns_existing_item_when_duplicate_detection_is_enabled(self):
        with tempfile.TemporaryDirectory() as directory:
            queue = DownloadQueue(storage_path=os.path.join(directory, "queue.json"))
            first = queue.add_url("https://example.com/a.txt")
            first.is_complete = True

            duplicate = queue.add_url("https://example.com/a.txt")

        self.assertIs(duplicate, first)
        self.assertEqual(len(queue.items), 1)

    def test_add_url_allows_duplicates_when_detection_is_disabled(self):
        with tempfile.TemporaryDirectory() as directory:
            queue = DownloadQueue(
                storage_path=os.path.join(directory, "queue.json"),
                duplicate_detection=False,
            )

            queue.add_url("https://example.com/a.txt")
            queue.add_url("https://example.com/a.txt")

        self.assertEqual(len(queue.items), 2)

    def test_same_url_can_be_queued_with_a_different_media_format(self):
        with tempfile.TemporaryDirectory() as directory:
            queue = DownloadQueue(storage_path=os.path.join(directory, "queue.json"))
            first = queue.add_url("https://example.com/song", media_format="audio-low")
            duplicate = queue.add_url("https://example.com/song", media_format="audio-low")
            other_format = queue.add_url("https://example.com/song", media_format="audio-high")

        self.assertIs(duplicate, first)
        self.assertIsNot(other_format, first)
        self.assertEqual(len(queue.items), 2)

    def test_same_url_can_be_queued_with_a_different_conversion_profile(self):
        with tempfile.TemporaryDirectory() as directory:
            queue = DownloadQueue(storage_path=os.path.join(directory, "queue.json"))
            first = queue.add_url("https://example.com/song", convert_profile="mp3")
            other_format = queue.add_url("https://example.com/song", convert_profile="wav")

        self.assertIsNot(other_format, first)
        self.assertEqual(len(queue.items), 2)

    def test_remove_item_by_index(self):
        queue = DownloadQueue()
        queue.add_url("https://example.com/a.txt")
        queue.add_url("https://example.com/b.txt")
        removed = queue.remove_item(0)
        self.assertIsNotNone(removed)
        self.assertEqual(removed.url, "https://example.com/a.txt")  # type: ignore[union-attr]
        self.assertEqual(len(queue.items), 1)

    def test_remove_item_out_of_range_returns_none(self):
        queue = DownloadQueue()
        queue.add_url("https://example.com/a.txt")
        self.assertIsNone(queue.remove_item(99))

    def test_resume_incomplete_items_resumes_partial_downloads(self):
        queue = DownloadQueue()
        queue.add_url("https://example.com/a.txt")
        queue.items[0].downloaded = 100
        queue.items[0].is_complete = False

        resumed = queue.resume_incomplete_items()
        self.assertEqual(len(resumed), 1)
        self.assertFalse(queue.items[0].is_paused)
        self.assertEqual(queue.items[0].error, "")

    def test_resume_incomplete_items_skips_complete(self):
        queue = DownloadQueue()
        queue.add_url("https://example.com/a.txt")
        queue.items[0].is_complete = True
        queue.items[0].downloaded = 100

        resumed = queue.resume_incomplete_items()
        self.assertEqual(len(resumed), 0)

    def test_requeue_failed_items_increments_retry(self):
        queue = DownloadQueue()
        item = queue.add_url("https://example.com/a.txt", max_retries=3)
        item.error = "Connection failed"
        item.is_complete = False
        item.is_running = False

        requeued = queue.requeue_failed_items()
        self.assertEqual(len(requeued), 1)
        self.assertEqual(item.retry_count, 1)
        self.assertEqual(item.error, "")
        self.assertFalse(item.is_paused)

    def test_requeue_failed_items_does_not_requeue_complete(self):
        queue = DownloadQueue()
        item = queue.add_url("https://example.com/a.txt", max_retries=3)
        item.is_complete = True
        item.error = ""
        item.retry_count = 1

        requeued = queue.requeue_failed_items()
        self.assertEqual(len(requeued), 0)
        self.assertEqual(item.retry_count, 1)

    def test_requeue_failed_items_does_not_requeue_no_error(self):
        queue = DownloadQueue()
        item = queue.add_url("https://example.com/a.txt", max_retries=3)
        item.error = ""
        item.is_complete = False

        requeued = queue.requeue_failed_items()
        self.assertEqual(len(requeued), 0)

    def test_requeue_failed_items_max_retries_stops_retry(self):
        queue = DownloadQueue()
        item = queue.add_url("https://example.com/a.txt", max_retries=2)
        item.error = "Failed"
        item.retry_count = 2

        requeued = queue.requeue_failed_items()
        self.assertEqual(len(requeued), 0)

    def test_should_retry_resets_attempts(self):
        queue = DownloadQueue()
        item = queue.add_url("https://example.com/a.txt", max_retries=3)
        item.error = "Failed"
        item.attempts = 0
        self.assertTrue(queue.should_retry(item))
        self.assertGreaterEqual(item.attempts, 1)

    def test_clear_empties_queue(self):
        queue = DownloadQueue()
        queue.add_url("https://example.com/a.txt")
        queue.add_url("https://example.com/b.txt")
        queue.clear()
        self.assertEqual(len(queue.items), 0)

    def test_add_url_with_priority_and_retries(self):
        queue = DownloadQueue()
        status = queue.add_url("https://example.com/file.zip", priority=5, max_retries=10)
        self.assertEqual(status.priority, 5)
        self.assertEqual(status.max_retries, 10)

    def test_music_downloads_receive_the_mp3_conversion_profile(self):
        with tempfile.TemporaryDirectory() as directory:
            queue = DownloadQueue(storage_path=os.path.join(directory, "queue.json"))
            status = queue.add_url("https://example.com/track.m4a")

        self.assertEqual(status.category, "Music")
        self.assertEqual(status.convert_profile, "mp3")
        self.assertEqual(status.convert_quality, "192k")

    def test_music_duplicate_detection_uses_normalized_conversion_defaults(self):
        with tempfile.TemporaryDirectory() as directory:
            queue = DownloadQueue(storage_path=os.path.join(directory, "queue.json"))
            first = queue.add_url("https://example.com/track.m4a")
            duplicate = queue.add_url("https://example.com/track.m4a")

        self.assertIs(duplicate, first)
        self.assertEqual(len(queue.items), 1)

    def test_legacy_music_queue_item_loads_with_mp3_conversion(self):
        from download_manager.models import DownloadStatus

        restored = DownloadStatus.from_dict(
            {"url": "https://example.com/track.m4a", "category": "Audio"}
        )
        self.assertEqual(restored.category, "Music")
        self.assertEqual(restored.convert_profile, "mp3")

    def test_scheduled_start_persists_and_is_not_ready_early(self):
        with tempfile.TemporaryDirectory() as directory:
            queue_path = os.path.join(directory, "queue.json")
            queue = DownloadQueue(storage_path=queue_path)
            now = time.time()
            future_status = queue.add_url("https://example.com/later.zip", scheduled_at=now + 3600)
            self.assertEqual(queue.start_all(object()), [])
            due_status = queue.add_url("https://example.com/now.zip", scheduled_at=now - 1)

            self.assertEqual(
                [item.url for item in queue.ready_items(now=now)],
                [due_status.url],
            )
            self.assertEqual(queue.due_scheduled_items(now=now), [due_status])
            self.assertEqual(
                [item.url for item in queue.ready_items(now=now, include_scheduled=True)],
                [future_status.url, due_status.url],
            )

            restored = DownloadQueue.load_from_file(queue_path)
            self.assertEqual(restored.items[0].scheduled_at, future_status.scheduled_at)
            self.assertEqual(restored.items[0].state_label, "Scheduled")

    def test_scheduled_start_rejects_invalid_timestamps(self):
        queue = DownloadQueue()
        for timestamp in (-1, float("inf"), float("nan")):
            with self.subTest(timestamp=timestamp), self.assertRaises(ValueError):
                queue.add_url("https://example.com/file.zip", scheduled_at=timestamp)

    def test_start_all_override_executes_future_scheduled_item(self):
        with tempfile.TemporaryDirectory() as directory:

            class FakeManager:
                output_dir = directory
                workers = 1

                def download(self, _url, **kwargs):
                    destination = os.path.join(kwargs["destination"], "scheduled.bin")
                    with open(destination, "wb") as handle:
                        handle.write(b"scheduled")
                    return destination

            queue = DownloadQueue(storage_path=os.path.join(directory, "queue.json"))
            status = queue.add_url(
                "https://example.com/scheduled.bin", scheduled_at=time.time() + 3600
            )

            results = queue.start_all(FakeManager(), include_scheduled=True)

        self.assertTrue(status.is_complete)
        self.assertEqual(status.scheduled_at, 0.0)
        self.assertEqual(len(results), 1)

    def test_finishing_one_execution_keeps_other_running_item_active(self):
        with tempfile.TemporaryDirectory() as directory:
            queue = DownloadQueue(storage_path=os.path.join(directory, "queue.json"))
            first = queue.add_url("https://example.com/first.bin")
            second = queue.add_url("https://example.com/second.bin")
            second_started = Event()
            finish_second = Event()

            class BlockingManager:
                output_dir = directory
                workers = 1
                max_concurrent_downloads = 1

                def download(self, url, **kwargs):
                    if url.endswith("second.bin"):
                        second_started.set()
                        finish_second.wait(timeout=5)
                    destination = os.path.join(directory, url.rsplit("/", 1)[-1])
                    with open(destination, "wb") as handle:
                        handle.write(b"data")
                    return destination

            manager = BlockingManager()
            second_thread = Thread(target=queue._execute, args=(manager, [second], directory))
            second_thread.start()
            try:
                self.assertTrue(second_started.wait(timeout=2))
                queue._execute(manager, [first], directory)

                self.assertTrue(second.is_running)
                self.assertFalse(second.is_paused)
            finally:
                finish_second.set()
                second_thread.join(timeout=5)

            self.assertFalse(second_thread.is_alive())
            self.assertTrue(second.is_complete)

    def test_add_url_empty_raises(self):
        queue = DownloadQueue()
        with self.assertRaises(ValueError):
            queue.add_url("")

    def test_pause_item_signals_running_download(self):
        queue = DownloadQueue()
        status = queue.add_url("https://example.com/a.txt")
        status.is_running = True

        queue.pause_item(status)

        self.assertTrue(status.is_paused)
        self.assertTrue(status.ensure_cancel_event().is_set())

    def test_resume_item_clears_cancel_signal_and_error(self):
        queue = DownloadQueue()
        status = queue.add_url("https://example.com/a.txt")
        status.is_running = True
        queue.pause_item(status)
        status.error = "boom"

        queue.resume_item(status)

        self.assertFalse(status.is_paused)
        self.assertEqual(status.error, "")
        self.assertFalse(status.ensure_cancel_event().is_set())

    def test_pause_item_on_idle_item_sets_flag_only(self):
        queue = DownloadQueue()
        status = queue.add_url("https://example.com/a.txt")

        queue.pause_item(status)

        self.assertTrue(status.is_paused)

    def test_pause_all_and_resume_all_round_trip(self):
        queue = DownloadQueue()
        first = queue.add_url("https://example.com/a.txt")
        second = queue.add_url("https://example.com/b.txt")
        first.is_running = True
        second.is_running = True

        queue.pause_all()
        self.assertTrue(first.is_paused)
        self.assertTrue(second.is_paused)
        self.assertTrue(first.ensure_cancel_event().is_set())

        queue.resume_all()
        self.assertFalse(first.is_paused)
        self.assertFalse(second.is_paused)
        self.assertFalse(first.ensure_cancel_event().is_set())

    def test_download_queue_save_to_file_custom_path(self):
        queue = DownloadQueue()
        queue.add_url("https://example.com/file.zip")

        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "custom", "queue.json")
            queue.save_to_file(path)
            self.assertTrue(os.path.exists(path))


if __name__ == "__main__":
    unittest.main()
