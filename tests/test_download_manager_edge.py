import os
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.error import URLError

from download_manager.download_manager import DownloadManager


class DownloadManagerEdgeTests(unittest.TestCase):
    def test_resolve_target_uses_url_filename(self):
        manager = DownloadManager()
        target = manager._resolve_target("https://example.com/path/file.zip", None)
        self.assertTrue(target.endswith("file.zip"))

    def test_resolve_target_with_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = DownloadManager(output_dir=directory)
            target = manager._resolve_target("https://example.com/file.zip", directory)
            self.assertTrue(target.startswith(directory))
            self.assertTrue(target.endswith("file.zip"))

    def test_resolve_target_with_explicit_file_path(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = DownloadManager()
            target = manager._resolve_target(
                "https://example.com/file.zip", os.path.join(directory, "custom.txt")
            )
            self.assertEqual(target, os.path.join(directory, "custom.txt"))

    def test_find_ffmpeg_returns_none_without_ffmpeg(self):
        with (
            patch("download_manager.download_manager.shutil.which") as mock_which,
            patch("download_manager.download_manager.Path.exists", return_value=False),
            patch("imageio_ffmpeg.get_ffmpeg_exe", side_effect=RuntimeError),
        ):
            mock_which.return_value = None
            result = DownloadManager._find_ffmpeg()
            self.assertIsNone(result)

    def test_download_to_path_raises_on_network_error(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "error.txt")
            manager = DownloadManager()
            with patch("download_manager.download_manager.request.urlopen") as mock_urlopen:
                mock_urlopen.side_effect = URLError("Connection refused")
                with self.assertRaises(URLError):
                    manager.download_to_path("https://example.com/file.txt", path)

    def test_download_to_path_persists_partial_state_on_error(self):
        from unittest.mock import patch
        from urllib.error import URLError

        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "partial.txt")
            manager = DownloadManager()

            with patch("download_manager.download_manager.request.urlopen") as mock_urlopen:
                mock_urlopen.side_effect = URLError("Connection lost")
                with self.assertRaises(URLError):
                    manager.download_to_path("https://example.com/file.txt", path)

            self.assertTrue(os.path.exists(path))
            resume_path = path + ".resume.json"
            self.assertTrue(os.path.exists(resume_path))

    def test_download_many_returns_empty_for_empty_list(self):
        manager = DownloadManager()
        self.assertEqual(manager.download_many([], None), [])

    def test_download_many_with_string_url(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = DownloadManager()
            body = b"single url"

            def side_effect(*args, **kwargs):
                response = MagicMock()
                response.headers = {"Content-Length": str(len(body)), "Accept-Ranges": "bytes"}
                response.__enter__ = lambda self: self
                response.__exit__ = MagicMock()

                buffer = BytesIO(body)

                def read(chunk=None):
                    return buffer.read() if chunk is None else buffer.read(chunk)

                response.read = MagicMock(side_effect=read)
                return response

            with patch(
                "download_manager.download_manager.request.urlopen", side_effect=side_effect
            ):
                results = manager.download_many(
                    "https://example.com/single.txt", directory, workers=1
                )

            self.assertEqual(len(results), 1)
            self.assertTrue(os.path.exists(results[0]))

    def test_watermark_remover_skipped_when_disabled(self):
        manager = DownloadManager()
        manager.watermark_remover = None
        result = manager._maybe_remove_watermark("video.mp4")
        self.assertEqual(result, "video.mp4")

    def test_watermark_remover_skipped_for_non_video(self):
        from download_manager.watermark_remover import WatermarkRemover

        manager = DownloadManager()
        manager.watermark_remover = WatermarkRemover(enabled=True)
        result = manager._maybe_remove_watermark("document.pdf")
        self.assertEqual(result, "document.pdf")

    def test_watermark_remover_called_for_video(self):
        from download_manager.watermark_remover import WatermarkRemover

        def ffmpeg_side_effect(*args, **kwargs):
            cmd = args[0] if args else kwargs.get("args", [])
            if cmd and len(cmd) > 2:
                output_path = cmd[-1]
                Path(output_path).parent.mkdir(parents=True, exist_ok=True)
                Path(output_path).write_bytes(b"processed")
            mock = MagicMock()
            mock.returncode = 0
            mock.stderr = ""
            return mock

        with tempfile.TemporaryDirectory() as directory:
            video = os.path.join(directory, "video.mp4")
            Path(video).write_bytes(b"fake video")

            manager = DownloadManager()
            manager.watermark_remover = WatermarkRemover(enabled=True)
            with (
                patch(
                    "download_manager.watermark_remover._find_ffmpeg",
                    return_value="/usr/bin/ffmpeg",
                ),
                patch(
                    "download_manager.watermark_remover._find_ffprobe",
                    return_value="/usr/bin/ffprobe",
                ),
                patch(
                    "download_manager.watermark_remover._video_dimensions",
                    return_value=(1920, 1080),
                ),
                patch(
                    "download_manager.watermark_remover.subprocess.run",
                    side_effect=ffmpeg_side_effect,
                ),
            ):
                result = manager._maybe_remove_watermark(video)
            self.assertTrue(result.endswith("video.mp4"))
            self.assertTrue(os.path.exists(video))

    def test_watermark_remover_handles_runtime_error(self):
        from download_manager.watermark_remover import WatermarkRemover

        manager = DownloadManager()
        manager.watermark_remover = WatermarkRemover(enabled=True)
        with (
            patch.object(manager.watermark_remover, "should_process", return_value=True),
            patch.object(
                manager.watermark_remover,
                "remove_watermark",
                side_effect=RuntimeError("ffmpeg failed"),
            ),
        ):
            result = manager._maybe_remove_watermark("video.mp4")
        self.assertEqual(result, "video.mp4")


if __name__ == "__main__":
    unittest.main()
