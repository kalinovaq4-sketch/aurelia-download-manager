from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from download_manager.audio_converter import convert_to_mp3, normalize_mp3_quality


class AudioConverterTests(unittest.TestCase):
    @staticmethod
    def _successful_process(command, **kwargs):
        Path(command[-1]).write_bytes(b"mp3-output")

        class _Process:
            returncode = 0

            @staticmethod
            def poll():
                return 0

            @staticmethod
            def wait():
                return 0

            @staticmethod
            def kill():
                return None

        return _Process()

    def test_normalizes_supported_mp3_quality(self) -> None:
        self.assertEqual(normalize_mp3_quality("128 kbps"), "128k")
        self.assertEqual(normalize_mp3_quality("192k"), "192k")
        self.assertEqual(normalize_mp3_quality("320 kbps"), "320k")
        self.assertEqual(normalize_mp3_quality("invalid"), "192k")

    def test_existing_mp3_is_normalized_again(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "already.mp3"
            source.write_bytes(b"existing-mp3")
            with (
                patch("download_manager.audio_converter.find_ffmpeg", return_value="ffmpeg"),
                patch(
                    "download_manager.audio_converter.subprocess.Popen",
                    side_effect=self._successful_process,
                ) as popen,
            ):
                self.assertEqual(convert_to_mp3(source), source)
            command = popen.call_args.args[0]
            self.assertIn("44100", command)
            self.assertIn("-ac", command)
            self.assertEqual(command[command.index("-threads") + 1], "0")
            self.assertEqual(command[command.index("-compression_level") + 1], "2")
            self.assertIn("-id3v2_version", command)

    def test_uses_hardware_compatible_ffmpeg_command(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.webm"
            source.write_bytes(b"webm")

            with (
                patch(
                    "download_manager.audio_converter.find_ffmpeg",
                    return_value=r"C:\bin\ffmpeg.exe",
                ),
                patch(
                    "download_manager.audio_converter.subprocess.Popen",
                    side_effect=self._successful_process,
                ) as popen,
            ):
                output = convert_to_mp3(source, "320k")

            command = popen.call_args.args[0]
            self.assertEqual(command[:2], [r"C:\bin\ffmpeg.exe", "-y"])
            self.assertIn("-vn", command)
            self.assertIn("44100", command)
            self.assertIn("-ac", command)
            self.assertIn("320k", command)
            self.assertIn("-id3v2_version", command)
            self.assertEqual(output, Path(directory) / "source.mp3")
            self.assertFalse(source.exists())

    def test_failed_conversion_does_not_delete_source_or_claim_output(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.opus"
            source.write_bytes(b"opus")

            class _FailedProcess:
                returncode = 1

                @staticmethod
                def poll():
                    return 1

                @staticmethod
                def wait():
                    return 1

                @staticmethod
                def kill():
                    return None

            def failed_process(_command, **kwargs):
                kwargs["stderr"].write(b"encoder failed")
                return _FailedProcess()

            with (
                patch("download_manager.audio_converter.find_ffmpeg", return_value="ffmpeg"),
                patch(
                    "download_manager.audio_converter.subprocess.Popen",
                    side_effect=failed_process,
                ),
                self.assertRaisesRegex(RuntimeError, "encoder failed"),
            ):
                convert_to_mp3(source)
            self.assertTrue(source.exists())

    def test_cancelled_conversion_removes_partial_output(self) -> None:
        import threading

        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.m4a"
            source.write_bytes(b"m4a")
            cancel = threading.Event()

            def run_command(command, **kwargs):
                cancel.set()

                class _CancelledProcess:
                    @staticmethod
                    def poll():
                        return None

                    @staticmethod
                    def wait():
                        return -9

                    @staticmethod
                    def kill():
                        Path(command[-1]).write_bytes(b"partial")

                return _CancelledProcess()

            with (
                patch("download_manager.audio_converter.find_ffmpeg", return_value="ffmpeg"),
                patch("download_manager.audio_converter.subprocess.Popen", side_effect=run_command),
            ):
                with self.assertRaises(InterruptedError):
                    convert_to_mp3(source, cancel_event=cancel)

            self.assertFalse((Path(directory) / "source.mp3").exists())
            self.assertTrue(source.exists())
