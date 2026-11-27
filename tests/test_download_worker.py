import os
import tempfile
import unittest
from io import BytesIO
from unittest.mock import MagicMock, patch

from download_manager.download_worker import DownloadWorker, download_segment


def _make_segmented_response(body: bytes, headers: dict[str, str] | None = None) -> MagicMock:
    merged: dict[str, str] = {"Content-Length": str(len(body)), "Accept-Ranges": "bytes"}
    if headers:
        merged.update(headers)
    response = MagicMock()
    response.status = 206
    response.headers = merged
    response.__enter__ = lambda self: self
    response.__exit__ = MagicMock()

    buffer = BytesIO(body)

    def read(chunk: int | None = None) -> bytes:
        return buffer.read() if chunk is None else buffer.read(chunk)

    response.read = MagicMock(side_effect=read)
    return response


class DownloadWorkerTests(unittest.TestCase):
    def test_default_stream_chunk_is_256_kib(self):
        worker = DownloadWorker("https://example.com/file.bin", 0, 0, "segment.bin")

        self.assertEqual(worker.chunk_size, 1024 * 1024)

    def test_downloads_byte_range_to_segment_file(self):
        with tempfile.TemporaryDirectory() as directory:
            output_path = os.path.join(directory, "segment_0.bin")
            worker = DownloadWorker(
                "https://example.com/file.bin",
                range_start=0,
                range_end=4,
                output_path=output_path,
                timeout=10,
            )

            with patch("download_manager.download_worker.request.urlopen") as mock_urlopen:
                mock_urlopen.return_value = _make_segmented_response(body=b"hello")
                worker.run()

            self.assertIsNone(worker.exception)
            self.assertEqual(worker.bytes_downloaded, 5)
            with open(output_path, "rb") as handle:
                self.assertEqual(handle.read(), b"hello")

    def test_applies_bandwidth_limiter_to_each_received_chunk(self):
        with tempfile.TemporaryDirectory() as directory:
            limiter = MagicMock()
            limiter.chunk_size.return_value = 5
            worker = DownloadWorker(
                "https://example.com/file.bin",
                range_start=0,
                range_end=4,
                output_path=os.path.join(directory, "segment.bin"),
                bandwidth_limiter=limiter,
            )

            with patch("download_manager.download_worker.request.urlopen") as mock_urlopen:
                mock_urlopen.return_value = _make_segmented_response(body=b"hello")
                worker.run()

            self.assertIsNone(worker.exception)
            limiter.wait_for_chunk.assert_called_once_with(5, None)

    def test_reports_progress_during_download(self):
        with tempfile.TemporaryDirectory() as directory:
            output_path = os.path.join(directory, "segment_0.bin")
            received: list[int] = []

            def callback(delta: int) -> None:
                received.append(delta)

            worker = DownloadWorker(
                "https://example.com/file.bin",
                range_start=0,
                range_end=10,
                output_path=output_path,
                progress_callback=callback,
                timeout=10,
            )

            with patch("download_manager.download_worker.request.urlopen") as mock_urlopen:
                mock_urlopen.return_value = _make_segmented_response(body=b"helloworld!")
                worker.run()

            self.assertEqual(worker.exception, None)
            self.assertTrue(len(received) > 0)
            self.assertEqual(sum(received), 11)

    def test_download_segment_factory_starts_worker(self):
        with tempfile.TemporaryDirectory() as directory:
            output_path = os.path.join(directory, "seg.bin")
            with patch("download_manager.download_worker.request.urlopen") as mock_urlopen:
                mock_urlopen.return_value = _make_segmented_response(body=b"hello")
                worker = download_segment(
                    "https://example.com/file.bin",
                    range_start=0,
                    range_end=4,
                    output_path=output_path,
                    timeout=10,
                )
                worker.join(timeout=5)
            self.assertIsInstance(worker, DownloadWorker)
            self.assertFalse(worker.is_alive())
            self.assertIsNone(worker.exception)

    def test_http_416_does_not_create_an_empty_successful_segment(self):
        from urllib.error import HTTPError

        with tempfile.TemporaryDirectory() as directory:
            output_path = os.path.join(directory, "segment.bin")
            worker = DownloadWorker(
                "https://example.com/file.bin",
                range_start=0,
                range_end=4,
                output_path=output_path,
                max_retries=0,
            )
            response = MagicMock()
            response.headers = {}
            error = HTTPError(worker.url, 416, "Range Not Satisfiable", {}, response)
            with patch("download_manager.download_worker.request.urlopen", side_effect=error):
                worker.run()

            self.assertIsInstance(worker.exception, HTTPError)
            self.assertFalse(os.path.exists(output_path))


if __name__ == "__main__":
    unittest.main()
