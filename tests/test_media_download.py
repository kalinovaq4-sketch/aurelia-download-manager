import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from download_manager.download_manager import (
    MEDIA_HOSTNAMES,
    DownloadManager,
    _coerce_int,
    _normalize_video_to_mp4,
    _YtdlpLoggerAdapter,
    build_format_choices,
)


class MediaHostDetectionTests(unittest.TestCase):
    def test_media_hosts_route_to_extractor(self):
        for url in [
            "https://www.tiktok.com/@user/video/7688732735107501318?is_from_webapp=1",
            "https://vm.tiktok.com/ZMabcdef/",
            "https://youtu.be/dQw4w9WgXcQ",
            "https://m.youtube.com/watch?v=abc",
            "https://www.instagram.com/reel/xyz/",
            "https://x.com/user/status/1",
            "https://vimeo.com/12345",
        ]:
            with self.subTest(url=url):
                self.assertTrue(DownloadManager._is_youtube_url(url))

    def test_direct_file_hosts_do_not_route_to_extractor(self):
        for url in [
            "https://example.com/file.zip",
            "https://cdn.example.com/a.mp4",
            "https://nottiktok.com/video/1.mp4",
        ]:
            with self.subTest(url=url):
                self.assertFalse(DownloadManager._is_youtube_url(url))

    def test_unknown_watch_pages_route_to_generic_extractor(self):
        for url in [
            "https://media.example.test/watch?id=123",
            "https://media.example.test/video/123",
            "https://media.example.test/player.php?id=123",
            "https://media.example.test/live.m3u8",
        ]:
            with self.subTest(url=url):
                self.assertTrue(DownloadManager._is_youtube_url(url))

    def test_media_hostnames_contain_tiktok(self):
        self.assertIn("tiktok.com", MEDIA_HOSTNAMES)


class ExtractorErrorExplanationTests(unittest.TestCase):
    def test_anti_bot_challenge_is_explained(self):
        message = DownloadManager._explain_extractor_error(
            "https://www.tiktok.com/@u/video/1", "Unexpected response from webpage request"
        )
        self.assertIn("anti-bot", message)
        self.assertIn("tiktok.com", message)

    def test_rate_limit_is_explained(self):
        message = DownloadManager._explain_extractor_error(
            "https://www.tiktok.com/@u/video/1", "HTTP Error 429: Too Many Requests"
        )
        self.assertIn("rate-limiting", message)

    def test_unknown_error_is_passed_through(self):
        message = DownloadManager._explain_extractor_error(
            "https://youtu.be/abc", "[youtube] Private video"
        )
        self.assertEqual(message, "[youtube] Private video")


class YtdlpLoggerAdapterTests(unittest.TestCase):
    def test_levels_forward_to_module_logger(self):
        adapter = _YtdlpLoggerAdapter()
        for level in ("debug", "info", "warning", "error"):
            with self.subTest(level=level):
                with self.assertLogs(
                    "download_manager.download_manager", level="DEBUG"
                ) as captured:
                    getattr(adapter, level)("boom")
                self.assertTrue(any("boom" in line for line in captured.output))


class MediaDownloadTests(unittest.TestCase):
    def test_without_ffmpeg_refuses_a_non_mp4_video_container(self):
        with tempfile.TemporaryDirectory() as directory:
            produced = Path(directory) / "clip.webm"
            produced.write_bytes(b"webm")
            downloader = MagicMock()
            downloader.__enter__ = lambda self: self
            downloader.__exit__ = MagicMock(return_value=None)
            downloader.extract_info.return_value = {
                "title": "clip",
                "requested_downloads": [{"filepath": str(produced)}],
            }
            downloader.prepare_filename.return_value = str(produced)
            with (
                patch.object(DownloadManager, "_find_ffmpeg", return_value=None),
                patch("yt_dlp.YoutubeDL", return_value=downloader),
                self.assertRaisesRegex(RuntimeError, "FFmpeg is required.*MP4"),
            ):
                DownloadManager(output_dir=directory)._download_media(
                    "https://www.tiktok.com/@u/video/1", Path(directory) / "out.mp4"
                )

    def test_default_format_prefers_h264_aac_and_merges_to_mp4(self):
        selector = DownloadManager._resolve_format(None, has_ffmpeg=True)
        self.assertIn("vcodec^=avc1", selector)
        self.assertIn("acodec^=mp4a", selector)

        with tempfile.TemporaryDirectory() as directory:
            produced = Path(directory) / "clip.mp4"
            produced.write_bytes(b"video")
            downloader = MagicMock()
            downloader.__enter__ = lambda self: self
            downloader.__exit__ = MagicMock(return_value=None)
            downloader.extract_info.return_value = {
                "title": "clip",
                "vcodec": "avc1.640028",
                "acodec": "mp4a.40.2",
                "requested_downloads": [{"filepath": str(produced)}],
            }
            downloader.prepare_filename.return_value = str(produced)
            with (
                patch.object(DownloadManager, "_find_ffmpeg", return_value="ffmpeg"),
                patch(
                    "download_manager.download_manager._normalize_video_to_mp4",
                    return_value=produced,
                ) as normalize,
                patch("yt_dlp.YoutubeDL", return_value=downloader) as youtube_dl,
            ):
                DownloadManager(output_dir=directory)._download_media(
                    "https://www.tiktok.com/@u/video/1", Path(directory) / "out.mp4"
                )

        options = youtube_dl.call_args.args[0]
        self.assertEqual(options["merge_output_format"], "mp4")
        self.assertEqual(options["concurrent_fragment_downloads"], 24)
        self.assertEqual(options["buffersize"], 1024 * 1024)
        self.assertEqual(options["http_chunk_size"], 16 * 1024 * 1024)
        normalize.assert_called_once()

    def test_format_metadata_does_not_invent_mp4_for_an_unknown_container(self):
        result = build_format_choices(
            {"formats": [{"format_id": "vp9", "vcodec": "vp9", "height": 720}]}
        )
        self.assertEqual(result[0]["ext"], "")

    def test_compatible_video_is_remuxed_and_incompatible_video_is_transcoded(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            calls: list[object] = []

            def fake_run(converter, source, profile, target=None, **_kwargs):
                calls.append(profile)
                assert target is not None
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b"real-mp4")
                return target

            with patch(
                "download_manager.download_manager.MediaConverter.run",
                autospec=True,
                side_effect=fake_run,
            ):
                compatible_source = root / "compatible.webm"
                compatible_source.write_bytes(b"source")
                compatible_result = _normalize_video_to_mp4(
                    compatible_source,
                    {"vcodec": "avc1.640028", "acodec": "mp4a.40.2"},
                    "ffmpeg",
                )
                self.assertEqual(compatible_result.suffix, ".mp4")
                self.assertEqual(calls[-1].video_codec, "copy")
                self.assertEqual(calls[-1].audio_codec, "copy")

                incompatible_source = root / "incompatible.webm"
                incompatible_source.write_bytes(b"source")
                incompatible_result = _normalize_video_to_mp4(
                    incompatible_source,
                    {"vcodec": "vp9", "acodec": "opus"},
                    "ffmpeg",
                )
                self.assertEqual(incompatible_result.suffix, ".mp4")
                self.assertEqual(calls[-1], "mp4")

    def test_unknown_codec_metadata_is_transcoded_into_mp4(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "clip.webm"
            source.write_bytes(b"webm")
            calls: list[object] = []

            def fake_run(converter, source, profile, target=None, **_kwargs):
                calls.append(profile)
                assert target is not None
                target.write_bytes(b"mp4-output")
                return target

            with patch(
                "download_manager.download_manager.MediaConverter.run",
                autospec=True,
                side_effect=fake_run,
            ):
                result = _normalize_video_to_mp4(source, {"title": "clip"}, "ffmpeg")

        self.assertEqual(result.suffix, ".mp4")
        self.assertEqual(calls, ["mp4"])

    def test_explicit_rendition_uses_format_specific_filename(self):
        with tempfile.TemporaryDirectory() as directory:
            produced = Path(directory) / "clip [137+140].mp4"
            produced.write_bytes(b"video")
            downloader = MagicMock()
            downloader.__enter__ = lambda self: self
            downloader.__exit__ = MagicMock(return_value=None)
            downloader.extract_info.return_value = {
                "title": "clip",
                "requested_downloads": [{"filepath": str(produced)}],
            }
            downloader.prepare_filename.return_value = str(produced)

            with (
                patch(
                    "download_manager.download_manager._normalize_video_to_mp4",
                    return_value=produced,
                ),
                patch("yt_dlp.YoutubeDL", return_value=downloader) as youtube_dl,
            ):
                DownloadManager(output_dir=directory)._download_media(
                    "https://www.tiktok.com/@u/video/1",
                    Path(directory) / "out.mp4",
                    media_format="137+140",
                )

        self.assertIn("%(format_id)s", youtube_dl.call_args.args[0]["outtmpl"])

    def test_mp3_target_requests_audio_only_for_shared_normalization(self):
        with tempfile.TemporaryDirectory() as directory:
            produced = Path(directory) / "track.mp3"
            produced.write_bytes(b"mp3")
            downloader = MagicMock()
            downloader.__enter__ = lambda self: self
            downloader.__exit__ = MagicMock(return_value=None)
            downloader.extract_info.return_value = {
                "title": "track",
                "requested_downloads": [{"filepath": str(produced)}],
            }
            downloader.prepare_filename.return_value = str(produced)

            with (
                patch.object(DownloadManager, "_find_ffmpeg", return_value="ffmpeg"),
                patch("yt_dlp.YoutubeDL", return_value=downloader) as youtube_dl,
            ):
                DownloadManager(output_dir=directory)._download_media(
                    "https://www.tiktok.com/@u/video/1",
                    Path(directory) / "track.mp3",
                    media_format="140+bestaudio/best",
                    convert_profile="mp3",
                    convert_quality="320k",
                )

        options = youtube_dl.call_args.args[0]
        self.assertEqual(options["format"], "140+bestaudio/best")
        self.assertNotIn("postprocessors", options)

    def test_ytdlp_receives_the_download_speed_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = DownloadManager(output_dir=directory)
            manager.set_max_download_speed(4096)
            downloader = MagicMock()
            downloader.__enter__ = lambda self: self
            downloader.__exit__ = MagicMock(return_value=None)
            downloader.extract_info.return_value = {
                "title": "clip",
                "requested_downloads": [],
            }
            downloader.prepare_filename.return_value = str(Path(directory) / "clip.mp4")
            Path(directory, "clip.mp4").write_bytes(b"video")

            with (
                patch(
                    "download_manager.download_manager._normalize_video_to_mp4",
                    return_value=Path(directory) / "clip.mp4",
                ),
                patch("yt_dlp.YoutubeDL", return_value=downloader) as youtube_dl,
            ):
                manager._download_media(
                    "https://www.tiktok.com/@u/video/1", Path(directory) / "out.mp4"
                )

        self.assertEqual(youtube_dl.call_args.args[0]["ratelimit"], 4096)

    def test_ytdlp_download_error_becomes_runtime_error(self):
        import yt_dlp

        with tempfile.TemporaryDirectory() as directory:
            manager = DownloadManager(output_dir=directory)
            downloader = MagicMock()
            downloader.__enter__ = lambda self: self
            downloader.__exit__ = MagicMock(return_value=None)
            downloader.extract_info.side_effect = yt_dlp.utils.DownloadError(
                "Unexpected response from webpage request"
            )

            with (
                patch("yt_dlp.YoutubeDL", return_value=downloader),
                self.assertRaises(RuntimeError) as caught,
            ):
                manager._download_media(
                    "https://www.tiktok.com/@u/video/1", Path(directory) / "out.mp4"
                )
            self.assertIn("anti-bot", str(caught.exception))

    def test_ytdlp_reports_downloaded_filepath(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = DownloadManager(output_dir=directory)
            produced = Path(directory) / "clip.mp4"
            produced.write_bytes(b"video-bytes")

            downloader = MagicMock()
            downloader.__enter__ = lambda self: self
            downloader.__exit__ = MagicMock(return_value=None)
            downloader.extract_info.return_value = {
                "title": "clip",
                "requested_downloads": [{"filepath": str(produced)}],
            }
            downloader.prepare_filename.return_value = str(Path(directory) / "clip.mp4")

            with (
                patch(
                    "download_manager.download_manager._normalize_video_to_mp4",
                    return_value=produced,
                ),
                patch("yt_dlp.YoutubeDL", return_value=downloader),
            ):
                result = manager._download_media(
                    "https://www.tiktok.com/@u/video/1", Path(directory) / "out.mp4"
                )
            self.assertEqual(Path(result), produced)

    def test_missing_output_raises_runtime_error(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = DownloadManager(output_dir=directory)
            downloader = MagicMock()
            downloader.__enter__ = lambda self: self
            downloader.__exit__ = MagicMock(return_value=None)
            downloader.extract_info.return_value = {"title": "clip", "requested_downloads": []}
            downloader.prepare_filename.return_value = str(Path(directory) / "missing.mp4")

            with (
                patch("yt_dlp.YoutubeDL", return_value=downloader),
                self.assertRaises(RuntimeError),
            ):
                manager._download_media(
                    "https://www.tiktok.com/@u/video/1", Path(directory) / "out.mp4"
                )

    def test_trailing_space_in_title_is_normalized(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "#ddg #fyp .mp4"
            source.write_bytes(b"video")
            result = DownloadManager._normalize_media_name(source)
            self.assertEqual(result.name, "#ddg_#fyp.mp4")
            self.assertTrue(result.exists())

    def test_normalize_name_keeps_clean_name_untouched(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "already_clean.mp4"
            source.write_bytes(b"video")
            self.assertEqual(DownloadManager._normalize_media_name(source), source)


class ProgressHookTests(unittest.TestCase):
    """HLS/DASH byte counts arrive as floats; the hook must not crash the transfer."""

    @staticmethod
    def _run_hook(directory, payload, progress_callback=None, cancel_event=None):
        manager = DownloadManager(output_dir=directory)
        downloader = MagicMock()
        downloader.__enter__ = lambda self: self
        downloader.__exit__ = MagicMock(return_value=None)
        downloader.extract_info.return_value = {"title": "clip", "requested_downloads": []}
        downloader.prepare_filename.return_value = str(Path(directory) / "clip.mp4")
        Path(directory, "clip.mp4").write_bytes(b"video")

        def fake_youtube_dl(options):
            options["progress_hooks"][0](payload)
            return downloader

        with (
            patch(
                "download_manager.download_manager._normalize_video_to_mp4",
                side_effect=lambda source, *_args: source,
            ),
            patch("yt_dlp.YoutubeDL", side_effect=fake_youtube_dl),
        ):
            manager._download_media(
                "https://youtu.be/abc",
                Path(directory) / "out.mp4",
                progress_callback,
                cancel_event,
            )

    def test_float_total_bytes_does_not_raise(self):
        with tempfile.TemporaryDirectory() as directory:
            seen: list[tuple[int, int]] = []
            self._run_hook(
                directory,
                {
                    "status": "downloading",
                    "downloaded_bytes": 1024.0,
                    "total_bytes": 68352.0,
                },
                lambda done, total: seen.append((done, total)),
            )
        self.assertEqual(seen, [(1024, 68352)])

    def test_estimate_is_used_when_total_is_missing(self):
        with tempfile.TemporaryDirectory() as directory:
            seen: list[tuple[int, int]] = []
            self._run_hook(
                directory,
                {
                    "status": "downloading",
                    "downloaded_bytes": 10,
                    "total_bytes_estimate": "2048.0",
                },
                lambda done, total: seen.append((done, total)),
            )
        self.assertEqual(seen, [(10, 2048)])

    def test_failing_progress_callback_does_not_abort_download(self):
        def boom(done, total):
            raise ValueError("bad state")

        with tempfile.TemporaryDirectory() as directory:
            self._run_hook(
                directory,
                {"status": "downloading", "downloaded_bytes": 1, "total_bytes": 2},
                boom,
            )

    def test_cancel_event_still_interrupts(self):
        cancel_event = unittest.mock.MagicMock()
        cancel_event.is_set.return_value = True
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(InterruptedError):
                self._run_hook(
                    directory,
                    {"status": "downloading", "downloaded_bytes": 1, "total_bytes": 2},
                    lambda done, total: None,
                    cancel_event,
                )


class CoerceIntTests(unittest.TestCase):
    def test_numeric_forms(self):
        self.assertEqual(_coerce_int("68352.0"), 68352)
        self.assertEqual(_coerce_int(68352.0), 68352)
        self.assertEqual(_coerce_int("42"), 42)
        self.assertEqual(_coerce_int(42), 42)

    def test_fallbacks(self):
        self.assertEqual(_coerce_int(None), 0)
        self.assertEqual(_coerce_int(""), 0)
        self.assertEqual(_coerce_int("abc"), 0)
        self.assertEqual(_coerce_int(object()), 0)
        self.assertEqual(_coerce_int("abc", 3), 3)


class QueueResilienceTests(unittest.TestCase):
    """A failing item must not abort the rest of the batch."""

    def test_extractor_failure_does_not_abort_batch(self):
        from download_manager.download_manager import DownloadManager
        from download_manager.models import DownloadQueue

        with tempfile.TemporaryDirectory() as directory:
            queue = DownloadQueue(storage_path=os.path.join(directory, "queue.json"))
            queue.add_url("https://www.tiktok.com/@u/video/1")
            queue.add_url("https://example.com/a.txt")
            manager = DownloadManager(output_dir=directory)

            produced = os.path.join(directory, "a.txt")
            with open(produced, "w", encoding="utf-8") as handle:
                handle.write("ok")

            calls: list[str] = []

            def fake_download(url, *args, **kwargs):
                calls.append(url)
                if "tiktok" in url:
                    raise RuntimeError("anti-bot challenge")
                return produced

            with patch.object(manager, "download", side_effect=fake_download):
                results = queue.start_all(manager)

            self.assertEqual(len(calls), 2)
            self.assertEqual(results, [produced])
            self.assertIn("anti-bot", queue.items[0].error)

    def test_unexpected_error_is_recorded(self):
        from download_manager.download_manager import DownloadManager
        from download_manager.models import DownloadQueue

        with tempfile.TemporaryDirectory() as directory:
            queue = DownloadQueue(storage_path=os.path.join(directory, "queue.json"))
            queue.add_url("https://example.com/a.txt")
            manager = DownloadManager(output_dir=directory)

            with patch.object(manager, "download", side_effect=ValueError("bad state")):
                results = queue.start_all(manager)

            self.assertEqual(results, [])
            self.assertIn("ValueError", queue.items[0].error)
            self.assertEqual(queue.items[0].retry_count, 1)


if __name__ == "__main__":
    unittest.main()
