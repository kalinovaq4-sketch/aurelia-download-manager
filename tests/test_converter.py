"""Tests for media conversion and the segment retry/backoff path."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

from download_manager import converter as converter_module
from download_manager.converter import (
    PROFILES,
    ConversionError,
    ConversionProfile,
    MediaConverter,
    build_command,
    default_target,
    get_profile,
    suggest_profiles,
)
from download_manager.download_worker import (
    RETRYABLE_STATUS_CODES,
    DownloadWorker,
    _parse_retry_after,
    compute_backoff_delay,
)
from download_manager.ffmpeg_tools import (
    available_video_encoders,
    find_ffmpeg,
    preferred_h264_encoder,
    probe_streams,
)


class _Stream:
    """Minimal stand-in for a process stdout pipe."""

    def __init__(self, lines: list[str]) -> None:
        self._lines = list(lines)

    def __iter__(self):
        return iter(self._lines)

    def close(self) -> None:
        pass


def _fake_popen(stdout_lines: list[str], returncode: int = 0, creates: Path | None = None):
    if creates is not None:
        creates.write_bytes(b"converted-bytes")
    process = MagicMock()
    process.stdout = _Stream(stdout_lines)
    process.returncode = returncode
    process.wait.return_value = returncode
    return process


class BuildCommandTests(unittest.TestCase):
    def test_video_profile_uses_h264_aac_and_faststart(self):
        command = build_command("ffmpeg", Path("in.mkv"), Path("out.mp4"), get_profile("mp4"))

        self.assertIn("libx264", command)
        self.assertIn("aac", command)
        self.assertEqual(command[command.index("-preset") + 1], "ultrafast")
        self.assertEqual(command[command.index("-threads") + 1], "0")
        self.assertIn("+faststart", command)
        self.assertEqual(command[-1], "out.mp4")

    def test_mp3_profile_uses_fast_multithreaded_encoding(self):
        command = build_command("ffmpeg", Path("in.mkv"), Path("out.mp3"), get_profile("mp3"))

        self.assertEqual(command[command.index("-threads") + 1], "0")
        self.assertEqual(command[command.index("-compression_level") + 1], "2")

    def test_hardware_encoder_command_options(self):
        expected = {
            "h264_nvenc": ("-preset", "p1"),
            "h264_qsv": ("-preset", "veryfast"),
            "h264_amf": ("-quality", "speed"),
        }
        for encoder, (option, value) in expected.items():
            with self.subTest(encoder=encoder):
                command = build_command(
                    "ffmpeg",
                    Path("in.mkv"),
                    Path("out.mp4"),
                    get_profile("mp4"),
                    video_encoder=encoder,
                )
                self.assertIn(encoder, command)
                self.assertEqual(command[command.index(option) + 1], value)

    def test_matching_streams_can_be_copied_without_reencoding(self):
        command = build_command(
            "ffmpeg", Path("in.mkv"), Path("out.mp4"), get_profile("mp4"), stream_copy=True
        )

        self.assertEqual(command[command.index("-c") + 1], "copy")
        self.assertNotIn("libx264", command)

    def test_avi_profile_uses_compatible_video_and_audio_codecs(self):
        command = build_command("ffmpeg", Path("in.mkv"), Path("out.avi"), get_profile("avi"))

        self.assertIn("mpeg4", command)
        self.assertIn("libmp3lame", command)
        self.assertEqual(command[-1], "out.avi")

    def test_audio_profile_drops_video(self):
        command = build_command("ffmpeg", Path("in.mkv"), Path("out.mp3"), get_profile("mp3"))

        self.assertIn("-vn", command)
        self.assertIn("libmp3lame", command)
        self.assertNotIn("libx264", command)

    def test_quick_convert_mp3_profile_sets_radio_compatible_audio(self):
        profile = ConversionProfile(
            "quick-mp3",
            "Quick MP3",
            ".mp3",
            "mp3",
            audio_only=True,
            audio_codec="libmp3lame",
            audio_sample_rate=44100,
            audio_channels=2,
            id3v2_version="3",
        )
        command = build_command("ffmpeg", Path("input.mkv"), Path("output.mp3"), profile)

        self.assertEqual(command[command.index("-ar") + 1], "44100")
        self.assertEqual(command[command.index("-ac") + 1], "2")
        self.assertEqual(command[command.index("-id3v2_version") + 1], "3")

    def test_quick_mobile_video_profile_uses_720p_crf_26(self):
        profile = ConversionProfile(
            "mobile",
            "Mobile",
            ".mp4",
            "mp4",
            height=720,
            crf=26,
            preset="medium",
        )
        command = build_command("ffmpeg", Path("input.mkv"), Path("output.mp4"), profile)

        self.assertEqual(command[command.index("-crf") + 1], "26")
        self.assertEqual(command[command.index("-vf") + 1], "scale=-2:720")
        self.assertIn("+faststart", command)

    def test_resolution_profile_scales_and_keeps_aspect(self):
        command = build_command("ffmpeg", Path("in.mkv"), Path("out.mp4"), get_profile("720p"))

        self.assertIn("scale=-2:720", command)

    def test_overwrite_flag_controls_dash_n(self):
        guarded = build_command("ffmpeg", Path("a.mkv"), Path("b.mp4"), get_profile("mp4"))
        forced = build_command(
            "ffmpeg", Path("a.mkv"), Path("b.mp4"), get_profile("mp4"), overwrite=True
        )
        self.assertIn("-n", guarded)
        self.assertIn("-y", forced)

    def test_progress_is_requested_on_stdout(self):
        command = build_command("ffmpeg", Path("a.mkv"), Path("b.mp4"), get_profile("mp4"))
        self.assertEqual(command[command.index("-progress") + 1], "pipe:1")


class FfmpegDiscoveryTests(unittest.TestCase):
    def test_probe_streams_extracts_first_audio_and_video_codecs(self):
        from types import SimpleNamespace

        result = SimpleNamespace(
            returncode=0,
            stdout=(
                '{"streams":[{"codec_type":"video","codec_name":"h264"},'
                '{"codec_type":"audio","codec_name":"aac","sample_rate":"44100"}]}'
            ),
        )
        with patch("download_manager.ffmpeg_tools.subprocess.run", return_value=result):
            streams = probe_streams(Path("input.mp4"), "ffprobe")

        self.assertEqual(streams["video"]["codec_name"], "h264")
        self.assertEqual(streams["audio"]["codec_name"], "aac")
        self.assertEqual(streams["audio"]["sample_rate"], "44100")

    def test_gpu_encoder_priority_is_cached(self):
        from types import SimpleNamespace

        result = SimpleNamespace(
            returncode=0,
            stdout=" V..... h264_qsv Intel encoder\n V..... h264_nvenc NVIDIA encoder\n",
        )
        available_video_encoders.cache_clear()
        with patch("download_manager.ffmpeg_tools.subprocess.run", return_value=result) as probe:
            try:
                self.assertEqual(preferred_h264_encoder("ffmpeg"), "h264_nvenc")
                self.assertEqual(preferred_h264_encoder("ffmpeg"), "h264_nvenc")
                probe.assert_called_once()
            finally:
                available_video_encoders.cache_clear()

    def test_bundled_ffmpeg_takes_precedence_over_path(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            bundled = bin_dir / "ffmpeg.exe"
            bundled.write_bytes(b"not-a-real-binary")
            with (
                patch("download_manager.ffmpeg_tools.shutil.which", return_value="/system/ffmpeg"),
                patch("download_manager.ffmpeg_tools.sys.executable", str(root / "Aurelia.exe")),
            ):
                self.assertEqual(find_ffmpeg(), str(bundled))

    def test_bundled_ffmpeg_is_discovered_in_bin_directory(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            bundled = bin_dir / "ffmpeg.exe"
            bundled.write_bytes(b"not-a-real-binary")
            with (
                patch("download_manager.ffmpeg_tools.shutil.which", return_value=None),
                patch("download_manager.ffmpeg_tools.sys.executable", str(root / "Aurelia.exe")),
            ):
                self.assertEqual(find_ffmpeg(), str(bundled))

    def test_bundled_ffmpeg_is_discovered_next_to_executable(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bundled = root / "ffmpeg.exe"
            bundled.write_bytes(b"not-a-real-binary")
            with (
                patch("download_manager.ffmpeg_tools.shutil.which", return_value=None),
                patch("download_manager.ffmpeg_tools.sys.executable", str(root / "Aurelia.exe")),
            ):
                self.assertEqual(find_ffmpeg(), str(bundled))


class ProfileTests(unittest.TestCase):
    def test_unknown_profile_lists_valid_options(self):
        with self.assertRaises(ConversionError) as ctx:
            get_profile("does-not-exist")
        self.assertIn("720p", str(ctx.exception))

    def test_scaled_targets_do_not_collide(self):
        source = Path("clip.mkv")
        self.assertNotEqual(
            default_target(source, get_profile("1080p")),
            default_target(source, get_profile("720p")),
        )

    def test_bitrate_variants_do_not_collide(self):
        source = Path("clip.mp4")
        self.assertNotEqual(
            default_target(source, get_profile("mp3"), "320k"),
            default_target(source, get_profile("mp3"), "128k"),
        )

    def test_lossless_target_ignores_bitrate(self):
        source = Path("clip.mp4")
        self.assertEqual(
            default_target(source, get_profile("flac")),
            default_target(source, get_profile("flac"), None),
        )

    def test_suggested_profiles_drop_video_for_audio(self):
        suggested = [profile.key for profile in suggest_profiles(Path("song.mp3"))]
        self.assertTrue(suggested)
        self.assertTrue(all(PROFILES[key].audio_only for key in suggested))
        self.assertNotIn("720p", suggested)

    def test_suggested_profiles_include_conversions_for_video(self):
        self.assertIn("mp3", [profile.key for profile in suggest_profiles(Path("clip.mkv"))])


class ProgressParsingTests(unittest.TestCase):
    def test_out_time_us_is_microseconds_despite_the_name(self):
        self.assertAlmostEqual(converter_module._parse_progress("out_time_us=5000000"), 5.0)

    def test_unrelated_lines_are_ignored(self):
        self.assertIsNone(converter_module._parse_progress("frame=12"))
        self.assertIsNone(converter_module._parse_progress("progress=continue"))
        self.assertIsNone(converter_module._parse_progress("out_time_us=oops"))


class ProbeDurationTests(unittest.TestCase):
    def test_ffprobe_result_is_used_when_available(self):
        with tempfile.TemporaryDirectory() as directory:
            media = Path(directory) / "a.mp4"
            media.touch()
            result = MagicMock(returncode=0, stdout="12.5\n")
            with patch("download_manager.converter.subprocess.run", return_value=result):
                self.assertAlmostEqual(
                    converter_module.probe_duration(media, "ffprobe", "ffmpeg"), 12.5
                )

    def test_falls_back_to_ffmpeg_banner_without_ffprobe(self):
        with tempfile.TemporaryDirectory() as directory:
            media = Path(directory) / "a.mp4"
            media.touch()
            result = MagicMock(returncode=1, stdout="")
            result.stderr = "Input #0, mov, from 'a.mp4':\n  Duration: 00:01:02.50, start: 0"
            with patch("download_manager.converter.subprocess.run", return_value=result):
                self.assertAlmostEqual(converter_module.probe_duration(media, None, "ffmpeg"), 62.5)


class LosslessAndQualityTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.source = Path(self._tmp.name) / "clip.mp4"
        self.source.write_bytes(b"source")

    def _converter(self) -> MediaConverter:
        return MediaConverter(ffmpeg_path="ffmpeg", ffprobe_path="ffprobe")

    def test_lossless_and_opus_profiles_exist(self):
        for key in ("flac", "wav", "opus"):
            self.assertIn(key, PROFILES)
            self.assertTrue(get_profile(key).audio_only)

    def test_lossless_formats_offer_no_bitrate_choice(self):
        for key in ("flac", "wav"):
            self.assertFalse(get_profile(key).allows_bitrate_choice())
            self.assertEqual(get_profile(key).bitrate_options, ())

    def test_lossy_formats_offer_choices(self):
        self.assertEqual(get_profile("mp3").bitrate_options, ("128k", "192k", "320k"))
        self.assertIn("128k", get_profile("opus").bitrate_options)
        self.assertNotIn("320k", get_profile("opus").bitrate_options)

    def test_bitrate_override_reaches_the_command(self):
        command = build_command(
            "ffmpeg",
            self.source,
            Path("out.mp3"),
            get_profile("mp3"),
            audio_bitrate="320k",
        )
        self.assertEqual(command[command.index("-b:a") + 1], "320k")

    def test_video_profile_only_gets_bitrate_when_asked(self):
        without = build_command("ffmpeg", self.source, Path("o.mp4"), get_profile("mp4"))
        with_bitrate = build_command(
            "ffmpeg", self.source, Path("o.mp4"), get_profile("mp4"), audio_bitrate="128k"
        )
        self.assertNotIn("-b:a", without)
        self.assertIn("-b:a", with_bitrate)

    def test_invalid_bitrate_is_rejected(self):
        with self.assertRaises(ConversionError) as ctx:
            self._converter().run(self.source, "mp3", audio_bitrate="999k")
        self.assertIn("not a valid bitrate", str(ctx.exception))

    def test_bitrate_on_lossless_is_rejected(self):
        with self.assertRaises(ConversionError):
            self._converter().run(self.source, "flac", audio_bitrate="192k")

    def test_video_suggestions_include_the_new_audio_formats(self):
        keys = [profile.key for profile in suggest_profiles(self.source)]
        for key in ("mp3", "m4a", "flac", "wav", "opus"):
            self.assertIn(key, keys)


class ConverterRunTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.source = Path(self._tmp.name) / "clip.mkv"
        self.source.write_bytes(b"source")

    def _converter(self) -> MediaConverter:
        return MediaConverter(ffmpeg_path="ffmpeg", ffprobe_path="ffprobe")

    def test_missing_ffmpeg_is_reported_clearly(self):
        # Without this the resolver finds the machine's real FFmpeg and the
        # test would shell out instead of exercising the guard.
        with patch("download_manager.converter.find_ffmpeg", return_value=None):
            with self.assertRaises(ConversionError) as ctx:
                MediaConverter(ffmpeg_path=None).run(self.source, "mp3")
        self.assertIn("FFmpeg is not available", str(ctx.exception))

    def test_missing_source_is_rejected(self):
        with self.assertRaises(ConversionError):
            self._converter().run(self.source.parent / "nope.mkv", "mp3")

    def test_existing_target_is_not_silently_clobbered(self):
        target = self.source.with_name("out.mp4")
        target.write_bytes(b"existing")
        with self.assertRaises(ConversionError) as ctx:
            self._converter().run(self.source, "mp4", target=target)
        self.assertIn("already exists", str(ctx.exception))
        self.assertEqual(target.read_bytes(), b"existing")

    def test_source_cannot_be_the_target(self):
        with self.assertRaises(ConversionError):
            self._converter().run(self.source, "mp4", target=self.source)

    def test_pre_cancelled_conversion_never_starts(self):
        import threading

        event = threading.Event()
        event.set()
        with self.assertRaises(InterruptedError):
            self._converter().run(self.source, "mp4", cancel_event=event)

    def test_matching_h264_aac_streams_are_remuxed(self):
        target = self.source.with_name("out.mp4")
        converter = self._converter()

        def finish_remux(command, *_args):
            Path(command[-1]).write_bytes(b"remuxed")

        with (
            patch("download_manager.converter.probe_duration", return_value=1.0),
            patch(
                "download_manager.converter.probe_streams",
                return_value={"video": {"codec_name": "h264"}, "audio": {"codec_name": "aac"}},
            ),
            patch("download_manager.converter.preferred_h264_encoder", return_value="libx264"),
            patch.object(converter, "_execute", side_effect=finish_remux) as execute,
        ):
            converter.run(self.source, "mp4", target=target)

        self.assertEqual(execute.call_count, 1)
        self.assertEqual(
            execute.call_args.args[0][execute.call_args.args[0].index("-c") + 1], "copy"
        )

    def test_hardware_failure_falls_back_to_libx264(self):
        target = self.source.with_name("out.mp4")
        converter = self._converter()
        commands = []

        def fail_hardware_then_finish(command, *_args):
            commands.append(command)
            if "h264_nvenc" in command:
                Path(command[-1]).write_bytes(b"partial")
                raise ConversionError("GPU unavailable")
            Path(command[-1]).write_bytes(b"software output")

        with (
            patch("download_manager.converter.probe_duration", return_value=None),
            patch("download_manager.converter.probe_streams", return_value={}),
            patch("download_manager.converter.preferred_h264_encoder", return_value="h264_nvenc"),
            patch.object(converter, "_execute", side_effect=fail_hardware_then_finish),
        ):
            converter.run(self.source, "mp4", target=target)

        self.assertEqual(len(commands), 2)
        self.assertIn("h264_nvenc", commands[0])
        self.assertIn("libx264", commands[1])
        self.assertEqual(target.read_bytes(), b"software output")

    def test_staging_file_keeps_the_real_extension(self):
        """FFmpeg infers format from the suffix, so staging must not mask it."""
        target = self.source.with_name("clip (converted).mp3")
        staging = target.with_name(f"{target.stem}.converting{target.suffix}")
        process = _fake_popen([], creates=staging)

        with (
            patch("download_manager.converter.probe_duration", return_value=None),
            patch("download_manager.converter.subprocess.Popen", return_value=process) as popen,
        ):
            result = self._converter().run(self.source, "mp3", target=target)

        self.assertEqual(result, target)
        self.assertEqual(target.read_bytes(), b"converted-bytes")
        argv = popen.call_args[0][0]
        self.assertTrue(str(argv[-1]).endswith(".mp3"))

    def test_progress_is_reported_as_a_fraction(self):
        target = self.source.with_name("out.mp4")
        staging = target.with_name(f"{target.stem}.converting{target.suffix}")
        process = _fake_popen(
            ["out_time_us=1000000", "frame=1", "out_time_us=2000000", "progress=end"],
            creates=staging,
        )
        seen: list[float] = []

        with (
            patch("download_manager.converter.probe_duration", return_value=2.0),
            patch("download_manager.converter.subprocess.Popen", return_value=process),
        ):
            self._converter().run(self.source, "mp4", target=target, progress_callback=seen.append)

        self.assertEqual(seen[0], 0.5)
        self.assertEqual(seen[-1], 1.0)

    def test_ffmpeg_failure_raises_with_exit_status(self):
        target = self.source.with_name("out.mp4")
        process = _fake_popen([], returncode=1)

        with (
            patch("download_manager.converter.probe_duration", return_value=None),
            patch("download_manager.converter.subprocess.Popen", return_value=process),
        ):
            with self.assertRaises(ConversionError) as ctx:
                self._converter().run(self.source, "mp4", target=target)

        self.assertIn("status 1", str(ctx.exception))
        self.assertFalse(target.exists())

    def test_cancellation_mid_run_kills_process_and_leaves_nothing_behind(self):
        import threading

        target = self.source.with_name("out.mp4")
        staging = target.with_name(f"{target.stem}.converting{target.suffix}")
        staging.write_bytes(b"partial")
        event = threading.Event()

        class _CancellingStream(_Stream):
            def __iter__(self):
                event.set()
                return iter(["out_time_us=1000000"])

        process = MagicMock()
        process.stdout = _CancellingStream([])
        process.returncode = 1
        process.wait.return_value = 1

        with (
            patch("download_manager.converter.probe_duration", return_value=2.0),
            patch("download_manager.converter.subprocess.Popen", return_value=process),
        ):
            with self.assertRaises(InterruptedError):
                self._converter().run(self.source, "mp4", target=target, cancel_event=event)

        process.kill.assert_called()
        self.assertFalse(target.exists())
        self.assertFalse(staging.exists())


class BackoffTests(unittest.TestCase):
    def test_rate_limit_is_retryable_but_missing_file_is_not(self):
        self.assertIn(429, RETRYABLE_STATUS_CODES)
        self.assertIn(503, RETRYABLE_STATUS_CODES)
        self.assertNotIn(404, RETRYABLE_STATUS_CODES)

    def test_delay_grows_and_is_capped(self):
        self.assertLessEqual(compute_backoff_delay(0), 0.5)
        self.assertLessEqual(compute_backoff_delay(5), 16.0)
        self.assertLessEqual(compute_backoff_delay(30), 30.0)

    def test_retry_after_header_overrides_computed_delay(self):
        self.assertEqual(compute_backoff_delay(0, retry_after=5.0), 5.0)

    def test_retry_after_parsing_ignores_junk(self):
        self.assertEqual(_parse_retry_after("3"), 3.0)
        self.assertIsNone(_parse_retry_after("Wed, 21 Oct 2026 07:28:00 GMT"))
        self.assertIsNone(_parse_retry_after(None))

    def test_negative_retry_after_is_clamped(self):
        self.assertEqual(_parse_retry_after("-5"), 0.0)


class SegmentRetryTests(unittest.TestCase):
    """A transient failure must be retried, not surfaced as a dead segment."""

    def _worker(self, output_path: str) -> DownloadWorker:
        return DownloadWorker(
            "https://example.com/file.bin",
            range_start=0,
            range_end=4,
            output_path=output_path,
        )

    def _rate_limited(self) -> HTTPError:
        return HTTPError("https://example.com/file.bin", 429, "Slow Down", {}, None)

    def test_rate_limit_is_retried_then_succeeds(self):
        with tempfile.TemporaryDirectory() as directory:
            worker = self._worker(str(Path(directory) / "seg.bin"))
            ok = MagicMock()
            ok.headers = {"Accept-Ranges": "bytes"}
            ok.sock = None
            ok.__enter__.return_value = ok
            ok.__exit__.return_value = False
            buffer = __import__("io").BytesIO(b"hello")
            ok.read = MagicMock(side_effect=lambda n=None: buffer.read(n))

            with (
                patch(
                    "download_manager.download_worker.request.urlopen",
                    side_effect=[self._rate_limited(), ok],
                ),
                patch("download_manager.download_worker.time.sleep"),
            ):
                worker.run()

            self.assertIsNone(worker.exception)
            self.assertEqual(worker.bytes_downloaded, 5)

    def test_non_retryable_status_fails_immediately(self):
        with tempfile.TemporaryDirectory() as directory:
            worker = self._worker(str(Path(directory) / "seg.bin"))
            forbidden = HTTPError("https://example.com/file.bin", 403, "No", {}, None)

            with patch(
                "download_manager.download_worker.request.urlopen", side_effect=forbidden
            ) as mock_open:
                worker.run()

            self.assertEqual(mock_open.call_count, 1)
            self.assertIsNotNone(worker.exception)

    def test_persistent_failure_records_the_last_error(self):
        with tempfile.TemporaryDirectory() as directory:
            worker = self._worker(str(Path(directory) / "seg.bin"))

            with (
                patch(
                    "download_manager.download_worker.request.urlopen",
                    side_effect=self._rate_limited(),
                ) as mock_open,
                patch("download_manager.download_worker.time.sleep"),
            ):
                worker.run()

            self.assertEqual(mock_open.call_count, worker.max_retries + 1)
            self.assertIsInstance(worker.exception, HTTPError)

    def test_cancellation_interrupts_backoff_sleep(self):
        import threading

        with tempfile.TemporaryDirectory() as directory:
            worker = self._worker(str(Path(directory) / "seg.bin"))
            worker.cancel_event = threading.Event()
            worker.cancel_event.set()

            with (
                patch(
                    "download_manager.download_worker.request.urlopen",
                    side_effect=self._rate_limited(),
                ),
                patch("download_manager.download_worker.time.sleep"),
            ):
                worker.run()

            self.assertIsInstance(worker.exception, InterruptedError)


if __name__ == "__main__":
    unittest.main()
