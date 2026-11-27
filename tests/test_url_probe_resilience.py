"""Resilience tests for asynchronous URL probing.

These cover the failure modes that previously froze the UI or surfaced an
"unexpected error" when a link was pasted: slow/timeout probes, yt-dlp returning
``None`` or raising ``DownloadError``, YouTube mix URLs (``&list=...``), generic
URLs that need an HTTP fallback, and cancellation mid-probe.
"""

from __future__ import annotations

import tempfile
import unittest
from unittest.mock import MagicMock, patch

from download_manager.download_manager import DownloadManager


class _FakeYoutubeDL:
    """Context-manager stand-in that records the options it was built with."""

    last_options: dict = {}

    def __init__(self, options: dict, info=None, error: Exception | None = None) -> None:
        self._options = options
        self._info = info
        self._error = error
        type(self).last_options = options

    def __enter__(self) -> _FakeYoutubeDL:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def extract_info(self, url: str, download: bool = False):  # noqa: ANN001
        if self._error is not None:
            raise self._error
        return self._info


class ProbeFormatsResilienceTests(unittest.TestCase):
    def test_none_info_does_not_crash(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            manager = DownloadManager(output_dir=directory)
            fake = _FakeYoutubeDL({}, info=None)
            with patch("yt_dlp.YoutubeDL", return_value=fake):
                result = manager.probe_formats("https://www.tiktok.com/@u/video/1")
        self.assertEqual(result["title"], "Video")
        self.assertEqual(result["formats"], [])

    def test_single_link_probe_sets_noplaylist_and_short_timeout(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            manager = DownloadManager(output_dir=directory)
            with patch(
                "yt_dlp.YoutubeDL",
                side_effect=lambda options: _FakeYoutubeDL(
                    options, info={"title": "clip", "formats": []}
                ),
            ):
                manager.probe_formats("https://www.youtube.com/watch?v=abc123&list=PLxxxxxxxx")
        self.assertTrue(_FakeYoutubeDL.last_options["noplaylist"])
        self.assertEqual(_FakeYoutubeDL.last_options["socket_timeout"], 12)

    def test_generic_url_falls_back_to_http_when_ytdlp_fails(self) -> None:
        import yt_dlp

        with tempfile.TemporaryDirectory() as directory:
            manager = DownloadManager(output_dir=directory)
            fallback = {
                "filename": "manual.pdf",
                "size": 4096,
                "content_type": "application/pdf",
                "probe_error": "",
            }
            with (
                patch(
                    "yt_dlp.YoutubeDL",
                    side_effect=lambda options: _FakeYoutubeDL(
                        options, error=yt_dlp.utils.DownloadError("Unsupported URL")
                    ),
                ),
                patch.object(DownloadManager, "_yt_dlp_supports_url", return_value=False),
                patch.object(manager, "probe_download_metadata", return_value=fallback),
            ):
                result = manager.probe_formats("https://example.com/manual.pdf")
        self.assertTrue(result.get("direct"))
        self.assertEqual(result["title"], "manual.pdf")
        self.assertEqual(result["size"], 4096)
        self.assertEqual(result["formats"], [])

    def test_generic_url_both_probes_fail_raises_clean_error(self) -> None:
        import yt_dlp

        with tempfile.TemporaryDirectory() as directory:
            manager = DownloadManager(output_dir=directory)
            dead = {
                "filename": "dead.bin",
                "size": 0,
                "content_type": "application/octet-stream",
                "probe_error": "timed out",
            }
            with (
                patch(
                    "yt_dlp.YoutubeDL",
                    side_effect=lambda options: _FakeYoutubeDL(
                        options, error=yt_dlp.utils.DownloadError("Unsupported URL")
                    ),
                ),
                patch.object(DownloadManager, "_yt_dlp_supports_url", return_value=False),
                patch.object(manager, "probe_download_metadata", return_value=dead),
                self.assertRaises(RuntimeError) as caught,
            ):
                manager.probe_formats("https://example.com/dead.bin")
        self.assertIn("Could not reach URL", str(caught.exception))

    def test_media_host_download_error_still_raises(self) -> None:
        import yt_dlp

        with tempfile.TemporaryDirectory() as directory:
            manager = DownloadManager(output_dir=directory)
            fake = _FakeYoutubeDL({}, error=yt_dlp.utils.DownloadError("HTTP Error 429"))
            with (
                patch("yt_dlp.YoutubeDL", return_value=fake),
                self.assertRaises(RuntimeError),
            ):
                manager.probe_formats("https://www.tiktok.com/@u/video/1")


class MetadataRangeFallbackTests(unittest.TestCase):
    def test_range_probe_used_when_head_rejected(self) -> None:
        from urllib.error import HTTPError

        head_error = HTTPError("https://example.com/f.bin", 405, "Method Not Allowed", {}, None)
        range_response = MagicMock()
        range_response.headers = {
            "Content-Range": "bytes 0-0/12345",
            "Content-Type": "application/zip",
            "Accept-Ranges": "bytes",
        }
        range_response.__enter__ = lambda self: self
        range_response.__exit__ = MagicMock(return_value=None)
        with tempfile.TemporaryDirectory() as directory:
            manager = DownloadManager(output_dir=directory)
            with patch(
                "download_manager.download_manager.request.urlopen",
                side_effect=[head_error, range_response],
            ):
                metadata = manager.probe_download_metadata("https://example.com/f.bin")
        self.assertEqual(metadata["size"], 12345)
        self.assertEqual(metadata["content_type"], "application/zip")
        self.assertTrue(metadata["resume_supported"])

    def test_both_head_and_range_fail_records_probe_error(self) -> None:
        from urllib.error import URLError

        with tempfile.TemporaryDirectory() as directory:
            manager = DownloadManager(output_dir=directory)
            with patch(
                "download_manager.download_manager.request.urlopen",
                side_effect=URLError("offline"),
            ):
                metadata = manager.probe_download_metadata("https://example.com/f.bin")
        self.assertEqual(metadata["size"], 0)
        self.assertIn("offline", str(metadata["probe_error"]))


class ProbeWorkerCancellationTests(unittest.TestCase):
    def test_worker_emits_failed_when_probe_raises(self) -> None:
        from PySide6.QtWidgets import QApplication

        from download_manager.ui.main_window import _FormatProbeWorker

        app = QApplication.instance() or QApplication([])  # noqa: F841
        manager = MagicMock()
        manager.probe_formats.side_effect = RuntimeError("boom")
        worker = _FormatProbeWorker(manager, "https://example.com/x", 1)
        captured: list[tuple] = []
        worker.failed.connect(lambda *args: captured.append(args))
        worker.run()  # synchronous; must not raise
        self.assertEqual(len(captured), 1)
        self.assertIn("boom", captured[0][2])

    def test_large_request_id_does_not_overflow_signal(self) -> None:
        """A time_ns request id must survive the probe signal (regression crash)."""
        import time

        from PySide6.QtWidgets import QApplication

        from download_manager.ui.main_window import _FormatProbeWorker

        app = QApplication.instance() or QApplication([])  # noqa: F841
        manager = MagicMock()
        manager.probe_formats.return_value = {"title": "clip", "formats": []}
        request_id = time.time_ns()
        worker = _FormatProbeWorker(manager, "https://example.com/x", request_id)
        captured: list[tuple] = []
        worker.probed.connect(lambda *args: captured.append(args))
        worker.run()
        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0][1], request_id)


class PurePlaylistRoutingTests(unittest.TestCase):
    def test_watch_url_with_list_is_not_a_pure_playlist(self) -> None:
        from download_manager.ui.main_window import DownloadWindow

        self.assertFalse(
            DownloadWindow._is_pure_playlist_url(
                "https://www.youtube.com/watch?v=abc123&list=PLmix"
            )
        )
        self.assertFalse(DownloadWindow._is_pure_playlist_url("https://youtu.be/abc123?list=PLmix"))

    def test_dedicated_playlist_url_is_pure(self) -> None:
        from download_manager.ui.main_window import DownloadWindow

        self.assertTrue(
            DownloadWindow._is_pure_playlist_url("https://www.youtube.com/playlist?list=PLmix")
        )

    def test_plain_media_url_is_not_a_playlist(self) -> None:
        from download_manager.ui.main_window import DownloadWindow

        self.assertFalse(DownloadWindow._is_pure_playlist_url("https://example.com/video.mp4"))


class DownloadDialogUpgradeTests(unittest.TestCase):
    def setUp(self) -> None:
        from PySide6.QtWidgets import QApplication

        self.app = QApplication.instance() or QApplication([])

    def test_playlist_banner_reveals_with_count(self) -> None:
        from download_manager.ui.download_dialog import DownloadDialog

        dialog = DownloadDialog(url="https://youtu.be/abc?list=PL")
        self.assertFalse(dialog.playlist_banner.isVisible())
        dialog.set_playlist_hint(7)
        self.assertIn("7 items", dialog.playlist_button.text())

    def test_audio_format_switches_extension_and_category(self) -> None:
        from download_manager.ui.download_dialog import DownloadDialog

        dialog = DownloadDialog(filename="clip.mp4")
        audio_index = dialog.format_combo.findText("Audio MP3 (192 kbps Woofer/Radio Standard)")
        dialog.format_combo.setCurrentIndex(audio_index)
        self.assertTrue(dialog.filename_input.text().endswith(".mp3"))
        self.assertEqual(dialog.category_combo.currentData(), "Music")


if __name__ == "__main__":
    unittest.main()
