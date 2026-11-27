from __future__ import annotations

import tempfile
import unittest
from collections import UserDict
from io import StringIO
from pathlib import Path
from unittest.mock import MagicMock, patch

from download_manager.categories import category_directory, category_for_url, classify
from download_manager.download_manager import DownloadManager
from download_manager.download_worker import DownloadWorker
from download_manager.universal_extractor import (
    UniversalMediaExtractor,
    build_ffmpeg_header_args,
    build_manifest_command,
    is_manifest_url,
    parse_ffmpeg_progress,
)


class UniversalManifestTests(unittest.TestCase):
    def test_detects_hls_and_dash_manifests(self) -> None:
        self.assertTrue(is_manifest_url("https://cdn.example.com/master.m3u8?token=1"))
        self.assertTrue(is_manifest_url("https://cdn.example.com/manifest.mpd#video"))
        self.assertFalse(is_manifest_url("https://cdn.example.com/video.mp4"))

    def test_ffmpeg_headers_are_sanitized_and_crlf_terminated(self) -> None:
        args = build_ffmpeg_header_args(
            {
                "referer": "https://example.com/watch",
                "origin": "https://example.com",
                "user-agent": "Aurelia Test Browser",
                "cookie": "secret",
            }
        )
        self.assertEqual(args[0], "-headers")
        self.assertIn("Referer: https://example.com/watch", args[1])
        self.assertIn("Origin: https://example.com", args[1])
        self.assertIn("User-Agent: Aurelia Test Browser", args[1])
        self.assertTrue(args[1].endswith("\r\n"))
        self.assertNotIn("Cookie", args[1])

    def test_ffmpeg_headers_accept_general_case_insensitive_mappings(self) -> None:
        args = build_ffmpeg_header_args(
            UserDict({"Referer": "https://example.com/watch", "COOKIE": "secret"})
        )
        self.assertIn("Referer: https://example.com/watch", args[1])
        self.assertNotIn("Cookie", args[1])

    def test_video_manifest_command_copies_streams_for_faststart_mp4(self) -> None:
        command = build_manifest_command(
            "ffmpeg.exe",
            "https://cdn.example.com/master.m3u8",
            Path("output.mp4"),
            {"referer": "https://example.com/watch"},
        )
        self.assertIn("-headers", command)
        self.assertIn("-c", command)
        self.assertIn("copy", command)
        self.assertIn("+faststart", command)
        self.assertEqual(command[-1], "output.mp4")

    def test_audio_manifest_command_uses_mp3(self) -> None:
        command = build_manifest_command(
            "ffmpeg.exe",
            "https://cdn.example.com/master.m3u8",
            Path("output.mp3"),
            {},
            audio_only=True,
        )
        self.assertIn("-c:a", command)
        self.assertIn("libmp3lame", command)
        self.assertIn("192k", command)

    def test_audio_manifest_command_applies_hardware_compatible_mp3_settings(self) -> None:
        command = build_manifest_command(
            "ffmpeg.exe",
            "https://cdn.example.com/master.m3u8",
            Path("output.mp3"),
            {},
            audio_only=True,
            audio_quality="320k",
        )
        self.assertIn("44100", command)
        self.assertEqual(command[command.index("-ac") + 1], "2")
        self.assertEqual(command[command.index("-b:a") + 1], "320k")
        self.assertEqual(command[command.index("-threads") + 1], "0")
        self.assertEqual(command[command.index("-compression_level") + 1], "2")
        self.assertEqual(command[command.index("-id3v2_version") + 1], "3")

    def test_download_to_path_routes_manifest_audio_without_undefined_flag(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            manager = DownloadManager(output_dir=directory)
            target = Path(directory) / "stream.m3u8"
            with patch(
                "download_manager.download_manager.UniversalMediaExtractor.download_manifest",
                return_value=str(target.with_suffix(".mp3")),
            ) as download_manifest:
                manager.download_to_path(
                    "https://cdn.example.com/stream.m3u8", target, convert_profile="mp3"
                )

        self.assertTrue(download_manifest.call_args.args[5])

    def test_video_manifest_retries_with_h264_aac_when_stream_copy_fails(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "video.mp4"
            commands = []

            def run(command, *_args, **_kwargs):
                commands.append(command)
                if len(commands) == 1:
                    return "stream codec is not supported in MP4"
                Path(command[-1]).write_bytes(b"valid-mp4")
                return ""

            with (
                patch("download_manager.universal_extractor.find_ffmpeg", return_value="ffmpeg"),
                patch.object(UniversalMediaExtractor, "_run_ffmpeg", side_effect=run),
            ):
                result = UniversalMediaExtractor().download_manifest(
                    "https://cdn.example.com/master.m3u8", target
                )

        self.assertEqual(Path(result), target)
        self.assertEqual(len(commands), 2)
        self.assertIn("copy", commands[0])
        self.assertIn("libx264", commands[1])
        self.assertIn("aac", commands[1])
        self.assertIn("+faststart", commands[1])

    def test_ffmpeg_progress_parser_reads_elapsed_time(self) -> None:
        microseconds, elapsed = parse_ffmpeg_progress("out_time_us=5000000")
        self.assertEqual(microseconds, 5_000_000)
        self.assertEqual(elapsed, 5.0)

    def test_manifest_success_without_output_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "video.mp4"
            with (
                patch("download_manager.universal_extractor.find_ffmpeg", return_value="ffmpeg"),
                patch.object(UniversalMediaExtractor, "_run_ffmpeg", return_value=""),
                self.assertRaisesRegex(RuntimeError, "did not produce a valid media file"),
            ):
                UniversalMediaExtractor().download_manifest(
                    "https://cdn.example.com/master.m3u8", target
                )
            self.assertFalse(target.exists())

    def test_ffmpeg_progress_reader_completes_after_stdout_closes(self) -> None:
        process = MagicMock()
        process.stdout = StringIO("progress=end\n")
        process.returncode = 0
        process.wait.return_value = 0

        with patch("download_manager.universal_extractor.subprocess.Popen", return_value=process):
            result = UniversalMediaExtractor._run_ffmpeg(["ffmpeg"], None, None, None)

        self.assertEqual(result, "")


class UniversalCategoryTests(unittest.TestCase):
    def test_category_folder_is_beneath_aurelia_download_manager(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            target = category_directory(directory, "Video")
            self.assertEqual(target.name, "Video")
            self.assertEqual(target.parent.name, "Aurelia Download Manager")

    def test_all_supported_category_folders_are_created_safely(self) -> None:
        categories = ("Video", "Music", "Documents", "Programs", "Compressed", "Images", "General")
        with tempfile.TemporaryDirectory() as directory:
            for category in categories:
                with self.subTest(category=category):
                    target = category_directory(directory, category)
                    self.assertTrue(target.is_dir())
                    self.assertEqual(target.parent.name, "Aurelia Download Manager")
                    self.assertEqual(target.parent.parent.resolve(), Path(directory).resolve())

            fallback = category_directory(directory, "../../outside")
            self.assertEqual(fallback.name, "General")
            self.assertEqual(fallback.parent.parent.resolve(), Path(directory).resolve())

    def test_manifest_streams_and_audio_files_are_classified(self) -> None:
        self.assertEqual(classify("master.m3u8"), "Video")
        self.assertEqual(classify("manifest.mpd"), "Video")
        self.assertEqual(classify("song.mp3"), "Music")

    def test_extensionless_media_pages_are_classified_as_video(self) -> None:
        self.assertEqual(category_for_url("https://www.youtube.com/watch?v=example"), "Video")
        self.assertEqual(category_for_url("https://example.com/download?id=123"), "General")

    def test_mp3_jobs_are_routed_to_music_even_for_video_urls(self) -> None:
        from download_manager.models import DownloadQueue

        with tempfile.TemporaryDirectory() as directory:
            queue = DownloadQueue(Path(directory) / "queue.json")
            status = queue.add_url("https://www.youtube.com/watch?v=example", convert_profile="mp3")
        self.assertEqual(status.category, "Music")


class UniversalExtractorSuitabilityTests(unittest.TestCase):
    def test_non_generic_extractor_support_is_detected(self) -> None:
        self.assertTrue(
            DownloadManager._yt_dlp_supports_url("https://www.youtube.com/watch?v=test")
        )

    def test_direct_media_url_does_not_require_a_specific_extractor(self) -> None:
        self.assertFalse(DownloadManager._yt_dlp_supports_url("https://cdn.example.com/video.mp4"))


class UniversalHeaderWorkerTests(unittest.TestCase):
    def test_segment_worker_carries_only_safe_headers(self) -> None:
        worker = DownloadWorker(
            "https://cdn.example.com/video.mp4",
            0,
            99,
            "part0.mp4",
            request_headers={
                "referer": "https://example.com/watch",
                "origin": "https://example.com",
                "user-agent": "Aurelia Test Browser",
                "cookie": "secret",
            },
        )
        self.assertEqual(worker.request_headers["referer"], "https://example.com/watch")
        self.assertEqual(worker.request_headers["origin"], "https://example.com")
        self.assertNotIn("cookie", worker.request_headers)


if __name__ == "__main__":
    unittest.main()
