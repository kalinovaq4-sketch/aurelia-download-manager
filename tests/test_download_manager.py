import os
import tempfile
import unittest
from io import BytesIO
from unittest.mock import MagicMock, patch


def _make_response(
    status: int = 200, body: bytes = b"hello world", headers: dict[str, str] | None = None
) -> MagicMock:
    merged: dict[str, str] = {"Content-Length": str(len(body))}
    if headers:
        merged.update(headers)
    response = MagicMock()
    response.status = status
    response.headers = merged
    response.__enter__ = lambda self: self
    response.__exit__ = MagicMock()

    buffer = BytesIO(body)

    def read(chunk: int | None = None) -> bytes:
        return buffer.read() if chunk is None else buffer.read(chunk)

    response.read = MagicMock(side_effect=read)
    return response


def _make_urlopen_side_effect(body: bytes = b"data", headers: dict[str, str] | None = None):
    """Return a side_effect callable that yields fresh responses for each urlopen call.

    This avoids race conditions when tests invoke urlopen from multiple threads.
    """

    def side_effect(*args, **kwargs):
        return _make_response(body=body, headers=headers)

    return side_effect


class DownloadManagerTests(unittest.TestCase):
    def test_download_manager_defaults_to_unlimited_speed(self):
        from download_manager.download_manager import DownloadManager

        manager = DownloadManager()

        self.assertEqual(manager.max_download_speed, 0)

    def test_download_returns_the_actual_path_from_single_stream_transfer(self):
        from download_manager.download_manager import DownloadManager

        with tempfile.TemporaryDirectory() as directory:
            manager = DownloadManager(output_dir=directory)
            actual_path = os.path.join(directory, "server-name.txt")
            with open(actual_path, "wb") as handle:
                handle.write(b"data")
            with (
                patch.object(manager, "_probe_server", return_value=(0, False)),
                patch.object(manager, "download_to_path", return_value=actual_path),
            ):
                result = manager.download("https://example.com/download", workers=1)

        self.assertEqual(result, actual_path)

    def test_metadata_probe_reads_safe_filename_size_type_and_resume_support(self):
        from download_manager.download_manager import DownloadManager

        response = _make_response(
            headers={
                "Content-Length": "4096",
                "Accept-Ranges": "bytes",
                "Content-Type": "application/pdf; charset=binary",
                "Content-Disposition": 'attachment; filename="../manual.pdf"',
            }
        )
        manager = DownloadManager()
        with patch("download_manager.download_manager.request.urlopen", return_value=response):
            metadata = manager.probe_download_metadata("https://example.com/download")

        self.assertEqual(metadata["filename"], "manual.pdf")
        self.assertEqual(metadata["size"], 4096)
        self.assertEqual(metadata["content_type"], "application/pdf")
        self.assertTrue(metadata["resume_supported"])
        self.assertEqual(metadata["source_domain"], "example.com")

    def test_metadata_probe_falls_back_when_head_is_unavailable(self):
        from urllib.error import URLError

        from download_manager.download_manager import DownloadManager

        manager = DownloadManager()
        with patch(
            "download_manager.download_manager.request.urlopen",
            side_effect=URLError("HEAD unavailable"),
        ):
            metadata = manager.probe_download_metadata("https://example.com/archive.zip")

        self.assertEqual(metadata["filename"], "archive.zip")
        self.assertEqual(metadata["size"], 0)
        self.assertIsNone(metadata["resume_supported"])
        self.assertIn("HEAD unavailable", str(metadata["probe_error"]))

    def test_metadata_probe_validates_before_network_access(self):
        from download_manager.download_manager import DownloadManager

        manager = DownloadManager()
        with (
            patch("download_manager.download_manager.request.urlopen") as open_url,
            self.assertRaises(ValueError),
        ):
            manager.probe_download_metadata("http://127.0.0.1/private")
        open_url.assert_not_called()

    def test_download_manager_creates_destination_file(self):
        from download_manager.download_manager import DownloadManager

        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "download.txt")
            with patch("download_manager.download_manager.request.urlopen") as mock_urlopen:
                mock_urlopen.side_effect = _make_urlopen_side_effect(body=b"file content here")
                manager = DownloadManager()
                manager.download_to_path("https://example.com/file.txt", path)
            self.assertTrue(os.path.exists(path))
            with open(path, "rb") as handle:
                self.assertEqual(handle.read(), b"file content here")

    def test_download_manager_downloads_multiple_urls(self):
        from download_manager.download_manager import DownloadManager

        with tempfile.TemporaryDirectory() as directory:
            manager = DownloadManager()
            with patch("download_manager.download_manager.request.urlopen") as mock_urlopen:
                mock_urlopen.side_effect = _make_urlopen_side_effect(body=b"data")
                paths = manager.download_many(
                    [
                        "https://example.com/file.txt",
                        "https://example.com/file-2.txt",
                    ],
                    directory,
                )

            self.assertEqual(len(paths), 2)
            self.assertTrue(all(os.path.exists(path) for path in paths))

    def test_download_queue_tracks_and_executes_batch_downloads(self):
        from download_manager.download_manager import DownloadManager
        from download_manager.models import DownloadQueue

        queue = DownloadQueue()
        queue.add_url("https://example.com/file.txt")
        queue.add_url("https://example.com/file-2.txt")

        self.assertEqual(len(queue.items), 2)
        self.assertTrue(all(status.url for status in queue.items))

        with tempfile.TemporaryDirectory() as directory:
            with patch("download_manager.download_manager.request.urlopen") as mock_urlopen:
                mock_urlopen.side_effect = _make_urlopen_side_effect(body=b"data")
                manager = DownloadManager(output_dir=directory)
                results = queue.start_all(manager)

            self.assertEqual(len(results), 2)
            self.assertTrue(all(os.path.exists(path) for path in results))
            self.assertTrue(all(item.is_complete for item in queue.items))

    def test_download_queue_persists_and_loads_items(self):
        from download_manager.models import DownloadQueue

        queue = DownloadQueue()
        queue.add_url("https://example.com/file.txt")
        queue.add_url("https://example.com/file-2.txt")

        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "queue.json")
            queue.save_to_file(path)

            loaded = DownloadQueue.load_from_file(path)
            self.assertEqual(len(loaded.items), 2)
            self.assertEqual(loaded.items[0].url, "https://example.com/file.txt")
            self.assertEqual(loaded.items[1].url, "https://example.com/file-2.txt")

    def test_download_queue_supports_pause_and_resume(self):
        from download_manager.models import DownloadQueue

        queue = DownloadQueue()
        queue.add_url("https://example.com/file.txt")
        queue.add_url("https://example.com/file-2.txt")

        queue.pause_all()
        self.assertTrue(all(item.is_paused for item in queue.items))

        queue.resume_all()
        self.assertTrue(all(not item.is_paused for item in queue.items))

    def test_download_queue_orders_by_priority(self):
        from download_manager.models import DownloadQueue

        queue = DownloadQueue()
        queue.add_url("https://example.com/low", priority=1)
        queue.add_url("https://example.com/high", priority=9)
        queue.add_url("https://example.com/medium", priority=4)

        ordered = queue.ordered_items()
        self.assertEqual(
            [item.url for item in ordered],
            [
                "https://example.com/high",
                "https://example.com/medium",
                "https://example.com/low",
            ],
        )

    def test_download_queue_detects_duplicates_and_removes_status(self):
        from download_manager.models import DownloadQueue

        queue = DownloadQueue()
        item = queue.add_url("https://example.com/duplicate.zip")

        self.assertTrue(queue.has_url(" https://example.com/duplicate.zip "))
        self.assertFalse(queue.has_url("https://example.com/other.zip"))
        self.assertTrue(queue.remove_status(item))
        self.assertFalse(queue.items)

    def test_download_manager_supports_partial_resume_and_retry(self):
        from download_manager.download_manager import DownloadManager
        from download_manager.models import DownloadQueue

        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "resumable.txt")
            with open(path, "wb") as handle:
                handle.write(b"partial-data")

            with patch("download_manager.download_manager.request.urlopen") as mock_urlopen:
                mock_urlopen.side_effect = _make_urlopen_side_effect(body=b"full content here")
                manager = DownloadManager()
                target = manager.download_to_path(
                    "https://example.com/resumable.txt",
                    path,
                    resume_from=13,
                )
            self.assertTrue(os.path.exists(target))
            self.assertGreaterEqual(os.path.getsize(target), 13)

            queue = DownloadQueue()
            failed = queue.add_url("https://example.com/fail.txt", max_retries=2)
            failed.error = "Transient timeout"
            failed.is_running = False
            self.assertTrue(queue.should_retry(failed))
            self.assertEqual(failed.attempts, 1)

    def test_download_queue_keeps_cancelled_download_paused(self):
        from download_manager.models import DownloadQueue

        class CancelledManager:
            output_dir = ""
            workers = 4

            def download(
                self,
                url: str,
                workers: int = 4,
                progress_callback=None,
                cancel_event=None,
                destination=None,
            ):
                cancel_event.set()
                raise InterruptedError("Download cancelled")

            def download_to_path(
                self, url: str, destination, progress_callback, resume_from, cancel_event
            ):
                cancel_event.set()
                raise InterruptedError("Download cancelled")

        with tempfile.TemporaryDirectory() as directory:
            queue = DownloadQueue(storage_path=os.path.join(directory, "queue.json"))
            item = queue.add_url("https://example.com/cancelled.txt")

            results = queue.start_all(CancelledManager(), output_dir=directory)

            self.assertEqual(results, [])
            self.assertTrue(item.is_paused)
            self.assertFalse(item.is_running)
            self.assertEqual(item.error, "")
            self.assertEqual(item.retry_count, 0)


if __name__ == "__main__":
    unittest.main()
