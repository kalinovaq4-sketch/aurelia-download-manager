from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from download_manager.watermark_remover import (
    VIDEO_EXTENSIONS,
    WatermarkConfig,
    WatermarkRemover,
    _find_ffmpeg,
    _find_ffprobe,
    _video_dimensions,
)


def _make_ffmpeg_mock():
    """Create a mock subprocess.run that simulates ffmpeg creating an output file."""

    def side_effect(*args, **kwargs):
        cmd = args[0] if args else kwargs.get("args", [])
        # The last argument is the output path.
        if cmd and len(cmd) > 2:
            output_path = cmd[-1]
            Path(output_path).parent.mkdir(parents=True, exist_ok=True)
            Path(output_path).write_bytes(b"processed")
        mock = MagicMock()
        mock.returncode = 0
        mock.stderr = ""
        return mock

    return side_effect


class WatermarkHelperTests(unittest.TestCase):
    @patch("download_manager.watermark_remover.shutil.which", return_value="/usr/bin/ffmpeg")
    def test_find_ffmpeg_found_in_path(self, _mock):
        self.assertEqual(_find_ffmpeg(), "/usr/bin/ffmpeg")

    @patch("download_manager.watermark_remover.shutil.which", return_value=None)
    @patch("imageio_ffmpeg.get_ffmpeg_exe", side_effect=RuntimeError)
    def test_find_ffmpeg_not_found(self, _mock_ff, _mock_which):
        self.assertIsNone(_find_ffmpeg())

    @patch("download_manager.watermark_remover.shutil.which", return_value="/usr/bin/ffprobe")
    def test_find_ffprobe_found_in_path(self, _mock):
        self.assertEqual(_find_ffprobe(), "/usr/bin/ffprobe")

    @patch("download_manager.watermark_remover.shutil.which", return_value=None)
    @patch("download_manager.watermark_remover._find_ffmpeg", return_value="/usr/bin/ffmpeg")
    def test_find_ffprobe_fallback_to_ffmpeg(self, _mock_ff, _mock_which):
        with patch("download_manager.watermark_remover.Path.exists", return_value=True):
            result = _find_ffprobe()
            self.assertIsNotNone(result)

    @patch("download_manager.watermark_remover.shutil.which", return_value=None)
    @patch("download_manager.watermark_remover._find_ffmpeg", return_value="/usr/bin/ffmpeg")
    def test_find_ffprobe_fallback_no_ffprobe(self, _mock_ff, _mock_which):
        with patch("download_manager.watermark_remover.Path.exists", return_value=False):
            self.assertIsNone(_find_ffprobe())

    @patch("download_manager.watermark_remover.subprocess.run")
    def test_video_dimensions_parses_output(self, mock_run):
        mock_run.return_value = MagicMock(stdout="1920,1080", stderr="")
        with tempfile.TemporaryDirectory() as tmpdir:
            w, h = _video_dimensions(Path(tmpdir) / "test.mp4", "/usr/bin/ffprobe")
            self.assertEqual((w, h), (1920, 1080))

    @patch("download_manager.watermark_remover.subprocess.run")
    def test_video_dimensions_invalid_output(self, mock_run):
        mock_run.return_value = MagicMock(stdout="invalid", stderr="")
        with tempfile.TemporaryDirectory() as tmpdir:
            w, h = _video_dimensions(Path(tmpdir) / "test.mp4", "/usr/bin/ffprobe")
            self.assertEqual((w, h), (0, 0))


class WatermarkConfigTests(unittest.TestCase):
    def test_defaults(self):
        config = WatermarkConfig()
        self.assertEqual(config.position, "bottom-right")
        self.assertEqual(config.area_ratio, 0.20)
        self.assertFalse(config.is_explicit())

    def test_explicit_coordinates(self):
        config = WatermarkConfig(x=10, y=20, width=100, height=50)
        self.assertTrue(config.is_explicit())

    def test_partial_coordinates_not_explicit(self):
        config = WatermarkConfig(x=10, y=20, width=0, height=0)
        self.assertFalse(config.is_explicit())


class WatermarkRemoverTests(unittest.TestCase):
    def test_is_video_file_true(self):
        self.assertTrue(WatermarkRemover.is_video_file("video.mp4"))
        self.assertTrue(WatermarkRemover.is_video_file("movie.MKV"))
        self.assertTrue(WatermarkRemover.is_video_file("clip.webm"))

    def test_is_video_file_false(self):
        self.assertFalse(WatermarkRemover.is_video_file("document.pdf"))
        self.assertFalse(WatermarkRemover.is_video_file("image.png"))
        self.assertFalse(WatermarkRemover.is_video_file("file.txt"))

    def test_is_video_file_no_extension(self):
        self.assertFalse(WatermarkRemover.is_video_file("no_extension"))

    def test_should_process_disabled(self):
        remover = WatermarkRemover(enabled=False)
        self.assertFalse(remover.should_process("video.mp4"))

    def test_should_process_enabled_video(self):
        remover = WatermarkRemover(enabled=True)
        self.assertTrue(remover.should_process("video.mp4"))

    def test_should_process_enabled_non_video(self):
        remover = WatermarkRemover(enabled=True)
        self.assertFalse(remover.should_process("document.pdf"))

    def test_video_extensions_non_empty(self):
        self.assertIn(".mp4", VIDEO_EXTENSIONS)
        self.assertIn(".mkv", VIDEO_EXTENSIONS)
        self.assertIn(".webm", VIDEO_EXTENSIONS)

    @patch("download_manager.watermark_remover._find_ffmpeg", return_value=None)
    def test_remove_watermark_raises_without_ffmpeg(self, _mock):
        remover = WatermarkRemover(enabled=True)
        with self.assertRaises(RuntimeError, msg="ffmpeg is required"):
            remover.remove_watermark("video.mp4")

    @patch("download_manager.watermark_remover._find_ffmpeg")
    def test_remove_watermark_explicit_coordinates(self, mock_find):
        mock_find.return_value = "/usr/bin/ffmpeg"
        with tempfile.TemporaryDirectory() as tmpdir:
            video = Path(tmpdir) / "test.mp4"
            video.write_bytes(b"fake")
            output = Path(tmpdir) / "output.mp4"
            remover = WatermarkRemover(
                enabled=True,
                config=WatermarkConfig(x=10, y=20, width=100, height=50),
            )
            with patch(
                "download_manager.watermark_remover.subprocess.run",
                side_effect=_make_ffmpeg_mock(),
            ) as mock_run:
                result = remover.remove_watermark(video, output_path=output)
            self.assertTrue(result.endswith("output.mp4"))

            actual_cmd = mock_run.call_args[0][0]
            delogo_arg = [arg for arg in actual_cmd if "delogo" in str(arg)]
            self.assertTrue(any("x=10" in arg for arg in delogo_arg))
            self.assertTrue(any("y=20" in arg for arg in delogo_arg))
            self.assertTrue(any("w=100" in arg for arg in delogo_arg))
            self.assertTrue(any("h=50" in arg for arg in delogo_arg))

    @patch("download_manager.watermark_remover._find_ffmpeg")
    @patch("download_manager.watermark_remover._find_ffprobe")
    def test_remove_watermark_bottom_right_default(self, mock_ffprobe, mock_ffmpeg):
        mock_ffmpeg.return_value = "/usr/bin/ffmpeg"
        mock_ffprobe.return_value = "/usr/bin/ffprobe"
        with tempfile.TemporaryDirectory() as tmpdir:
            video = Path(tmpdir) / "test.mp4"
            video.write_bytes(b"fake")
            output = Path(tmpdir) / "output.mp4"
            remover = WatermarkRemover(enabled=True)
            with (
                patch(
                    "download_manager.watermark_remover._video_dimensions",
                    return_value=(1920, 1080),
                ),
                patch(
                    "download_manager.watermark_remover.subprocess.run",
                    side_effect=_make_ffmpeg_mock(),
                ) as mock_run,
            ):
                result = remover.remove_watermark(video, output_path=output)
            self.assertTrue(result.endswith("output.mp4"))

            actual_cmd = mock_run.call_args[0][0]
            delogo_arg = [arg for arg in actual_cmd if "delogo" in str(arg)]
            self.assertTrue(delogo_arg)
            delogo = delogo_arg[0]
            self.assertIn("x=1536", delogo)
            self.assertIn("y=864", delogo)
            self.assertIn("w=384", delogo)
            self.assertIn("h=216", delogo)

    @patch("download_manager.watermark_remover._find_ffmpeg")
    def test_remove_watermark_in_place(self, mock_ffmpeg):
        mock_ffmpeg.return_value = "/usr/bin/ffmpeg"
        with tempfile.TemporaryDirectory() as tmpdir:
            video = Path(tmpdir) / "test.mp4"
            video.write_bytes(b"original")
            remover = WatermarkRemover(
                enabled=True,
                config=WatermarkConfig(x=10, y=10, width=50, height=50),
            )
            with patch(
                "download_manager.watermark_remover.subprocess.run",
                side_effect=_make_ffmpeg_mock(),
            ):
                result = remover.remove_watermark(video)
            self.assertEqual(result, str(video))
            self.assertTrue(video.exists())

    @patch("download_manager.watermark_remover._find_ffmpeg")
    def test_remove_watermark_failure_raises(self, mock_ffmpeg):
        mock_ffmpeg.return_value = "/usr/bin/ffmpeg"
        with tempfile.TemporaryDirectory() as tmpdir:
            video = Path(tmpdir) / "test.mp4"
            video.write_bytes(b"fake")
            remover = WatermarkRemover(
                enabled=True,
                config=WatermarkConfig(x=10, y=10, width=50, height=50),
            )
            mock_run = MagicMock()
            mock_run.returncode = 1
            mock_run.stderr = "error"
            with (
                patch(
                    "download_manager.watermark_remover.subprocess.run",
                    return_value=mock_run,
                ),
                self.assertRaises(RuntimeError),
            ):
                remover.remove_watermark(video)

    @patch("download_manager.watermark_remover._find_ffmpeg")
    @patch("download_manager.watermark_remover._find_ffprobe")
    def test_compute_logo_area_no_dimensions(self, mock_ffprobe, mock_ffmpeg):
        mock_ffmpeg.return_value = "/usr/bin/ffmpeg"
        mock_ffprobe.return_value = "/usr/bin/ffprobe"
        with tempfile.TemporaryDirectory() as tmpdir:
            video = Path(tmpdir) / "test.mp4"
            video.write_bytes(b"fake")
            remover = WatermarkRemover(enabled=True)
            with patch(
                "download_manager.watermark_remover._video_dimensions",
                return_value=(0, 0),
            ):
                area = remover._compute_logo_area(str(video), "/usr/bin/ffmpeg")
            self.assertEqual(area, (0, 0, 0, 0))


if __name__ == "__main__":
    unittest.main()
