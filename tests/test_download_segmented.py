import os
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import MagicMock, patch

from download_manager.download_manager import DownloadManager


def _head_response(total_size: int) -> MagicMock:
    response = MagicMock()
    response.headers = {"Content-Length": str(total_size), "Accept-Ranges": "bytes"}
    response.__enter__ = lambda self: self
    response.__exit__ = MagicMock()
    response.read = MagicMock(return_value=b"")
    return response


def _range_response(data: bytes) -> MagicMock:
    response = MagicMock()
    response.headers = {"Content-Length": str(len(data)), "Accept-Ranges": "bytes"}
    response.__enter__ = lambda self: self
    response.__exit__ = MagicMock()

    buffer = BytesIO(data)

    def read(chunk: int | None = None) -> bytes:
        return buffer.read() if chunk is None else buffer.read(chunk)

    response.read = MagicMock(side_effect=read)
    return response


def _make_streaming_response(body: bytes, headers: dict[str, str] | None = None) -> MagicMock:
    merged: dict[str, str] = {"Content-Length": str(len(body))}
    if headers:
        merged.update(headers)
    response = MagicMock()
    response.headers = merged
    response.__enter__ = lambda self: self
    response.__exit__ = MagicMock()

    buffer = BytesIO(body)

    def read(chunk: int | None = None) -> bytes:
        return buffer.read() if chunk is None else buffer.read(chunk)

    response.read = MagicMock(side_effect=read)
    return response


class SegmentedDownloadTests(unittest.TestCase):
    def test_segment_progress_never_exceeds_total_for_multichunk_segments(self):
        manager = DownloadManager()
        manager.chunk_size = 2
        total_size = 12
        payload = bytes(range(total_size))
        progress: list[int] = []

        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "file.bin"

            def worker_side_effect(request, timeout):
                range_value = request.headers.get("Range", "")
                start, end = (int(value) for value in range_value.removeprefix("bytes=").split("-"))
                return _range_response(payload[start : end + 1])

            with patch(
                "download_manager.download_worker.request.urlopen", side_effect=worker_side_effect
            ):
                manager._download_segmented(
                    "https://example.com/file.bin",
                    target,
                    total_size,
                    3,
                    progress_callback=lambda downloaded, _total: progress.append(downloaded),
                )

        self.assertTrue(progress)
        self.assertLessEqual(max(progress), total_size)
        self.assertEqual(progress[-1], total_size)

    def test_single_stream_download_uses_bandwidth_limiter(self):
        manager = DownloadManager()
        limiter = MagicMock()
        limiter.chunk_size.return_value = 1024
        body = b"single stream data"

        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "file.bin"
            with patch("download_manager.download_manager.request.urlopen") as mock_urlopen:
                mock_urlopen.return_value = _make_streaming_response(body)
                manager.download_to_path(
                    "https://example.com/file.bin",
                    target,
                    bandwidth_limiter=limiter,
                )

            limiter.wait_for_chunk.assert_called_once_with(len(body), None)

    def test_segment_workers_share_the_download_speed_limiter(self):
        manager = DownloadManager()
        manager.set_max_download_speed(2048)

        with (
            patch.object(manager, "_probe_server", return_value=(100, True)),
            patch("download_manager.download_manager.MIN_SEGMENT_SIZE_BYTES", 1),
            patch.object(manager, "_download_segmented") as segmented,
        ):
            manager.download("https://example.com/file.bin", workers=2)

        limiter = segmented.call_args.kwargs["bandwidth_limiter"]
        self.assertEqual(limiter.bytes_per_second, 2048)

    def test_probe_server_detects_range_support(self):
        manager = DownloadManager()
        with patch("download_manager.download_manager.request.urlopen") as mock_urlopen:
            mock_urlopen.return_value = _head_response(1000)
            total, supported = manager._probe_server("https://example.com/file.bin")
        self.assertEqual(total, 1000)
        self.assertTrue(supported)

    def test_probe_server_no_range_support(self):
        manager = DownloadManager()
        response = MagicMock()
        response.headers = {"Content-Length": "1000"}
        response.__enter__ = lambda self: self
        response.__exit__ = MagicMock()
        response.read = MagicMock(return_value=b"")

        with patch("download_manager.download_manager.request.urlopen") as mock_urlopen:
            mock_urlopen.return_value = response
            total, supported = manager._probe_server("https://example.com/file.bin")
        self.assertEqual(total, 1000)
        self.assertFalse(supported)

    def test_download_uses_segmented_path_when_range_supported(self):
        manager = DownloadManager()
        total_size = 100

        def probe_side_effect(*args, **kwargs):
            return _head_response(total_size)

        def worker_side_effect(*args, **kwargs):
            req = args[0] if args else None
            headers = getattr(req, "headers", {}) if req else {}
            range_header = headers.get("Range", "")
            start = 0
            if range_header:
                start = int(range_header.split("=")[1].split("-")[0])
            end = min(start + 25, total_size)
            segment_data = b"x" * (end - start)
            return _range_response(segment_data)

        with tempfile.TemporaryDirectory() as directory:

            def combined_side_effect(*args, **kwargs):
                req = args[0] if args else None
                headers = getattr(req, "headers", {}) if req else {}
                if "Range" in headers:
                    return worker_side_effect(*args, **kwargs)
                return probe_side_effect(*args, **kwargs)

            with (
                patch(
                    "download_manager.download_worker.request.urlopen",
                    side_effect=combined_side_effect,
                ),
                patch("download_manager.download_manager.MIN_SEGMENT_SIZE_BYTES", 1),
            ):
                manager.download("https://example.com/file.bin", directory, workers=4)

            target = os.path.join(directory, "file.bin")
            self.assertTrue(os.path.exists(target))
            with open(target, "rb") as handle:
                self.assertEqual(len(handle.read()), total_size)

    def test_small_range_capable_file_uses_single_stream(self):
        manager = DownloadManager()
        with (
            patch.object(manager, "_probe_server", return_value=(1024, True)),
            patch.object(manager, "download_to_path") as single_stream,
            patch.object(manager, "_download_segmented") as segmented,
        ):
            manager.download("https://example.com/small.bin", workers=32)

        single_stream.assert_called_once()
        segmented.assert_not_called()

    def test_large_range_capable_file_uses_size_bounded_segment_count(self):
        manager = DownloadManager()
        total_size = 100 * 1024 * 1024
        with (
            patch.object(manager, "_probe_server", return_value=(total_size, True)),
            patch.object(manager, "_download_segmented") as segmented,
        ):
            manager.download("https://example.com/large.bin", workers=32)

        self.assertEqual(segmented.call_args.args[3], 6)

    def test_download_falls_back_to_single_stream(self):
        manager = DownloadManager()
        body = b"single stream data"

        def side_effect(*args, **kwargs):
            return _make_streaming_response(body)

        with tempfile.TemporaryDirectory() as directory:
            with patch("download_manager.download_manager.request.urlopen") as mock_urlopen:
                mock_urlopen.side_effect = side_effect
                manager.download("https://example.com/file.bin", directory, workers=4)

            target = os.path.join(directory, "file.bin")
            self.assertTrue(os.path.exists(target))
            with open(target, "rb") as handle:
                self.assertEqual(handle.read(), body)

    def test_resumed_segmented_download_preserves_existing_prefix(self):
        """Segments only cover bytes after the resume offset, so the partial
        file already on disk must survive the merge."""
        manager = DownloadManager()
        total_size = 100
        payload = bytes(range(total_size))

        with tempfile.TemporaryDirectory() as directory:
            target = os.path.join(directory, "file.bin")
            with open(target, "wb") as handle:
                handle.write(payload[:40])

            def worker_side_effect(*args, **kwargs):
                req = args[0] if args else None
                headers = getattr(req, "headers", {}) if req else {}
                range_header = headers.get("Range", "")
                if not range_header:
                    return _range_response(payload)
                start_s, end_s = range_header.split("=")[1].split("-")
                return _range_response(payload[int(start_s) : int(end_s) + 1])

            with (
                patch("download_manager.download_manager.request.urlopen") as mock_probe,
                patch("download_manager.download_worker.request.urlopen") as mock_worker,
            ):
                mock_probe.return_value = _head_response(total_size)
                mock_worker.side_effect = worker_side_effect
                manager._download_segmented(
                    "https://example.com/file.bin",
                    Path(target),
                    total_size,
                    4,
                    resume_from=40,
                )

            with open(target, "rb") as handle:
                self.assertEqual(handle.read(), payload)

    def test_merge_failure_keeps_segments_and_leaves_target_intact(self):
        """A failed merge must not destroy the downloaded segment data."""
        manager = DownloadManager()
        total_size = 40

        with tempfile.TemporaryDirectory() as directory:
            target = os.path.join(directory, "file.bin")

            def worker_side_effect(*args, **kwargs):
                req = args[0] if args else None
                headers = getattr(req, "headers", {}) if req else {}
                start = 0
                if headers.get("Range"):
                    start = int(headers["Range"].split("=")[1].split("-")[0])
                return _range_response(b"y" * min(20, total_size - start))

            with (
                patch("download_manager.download_manager.request.urlopen") as mock_probe,
                patch("download_manager.download_worker.request.urlopen") as mock_worker,
                patch(
                    "download_manager.download_manager.shutil.copyfileobj",
                    side_effect=OSError("disk full"),
                ),
            ):
                mock_probe.return_value = _head_response(total_size)
                mock_worker.side_effect = worker_side_effect
                with self.assertRaises(OSError):
                    manager._download_segmented(
                        "https://example.com/file.bin",
                        Path(target),
                        total_size,
                        2,
                        resume_from=0,
                    )

            self.assertFalse(os.path.exists(target + ".merging"))
            leftovers = [name for name in os.listdir(directory) if ".part" in name]
            self.assertTrue(leftovers, "segments must be preserved so the merge can be retried")

    def test_download_with_workers_1_uses_single_stream(self):
        manager = DownloadManager()
        body = b"small file"

        def side_effect(*args, **kwargs):
            return _make_streaming_response(body, {"Accept-Ranges": "bytes"})

        with tempfile.TemporaryDirectory() as directory:
            with patch("download_manager.download_manager.request.urlopen") as mock_urlopen:
                mock_urlopen.side_effect = side_effect
                manager.download("https://example.com/file.bin", directory, workers=1)

            target = os.path.join(directory, "file.bin")
            self.assertTrue(os.path.exists(target))
            with open(target, "rb") as handle:
                self.assertEqual(handle.read(), body)


if __name__ == "__main__":
    unittest.main()
