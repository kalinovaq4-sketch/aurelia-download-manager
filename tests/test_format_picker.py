"""Tests for the IDM-style quality picker: format probing and selection."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib import request
from urllib.error import HTTPError

from download_manager.browser_bridge import BrowserCaptureServer
from download_manager.download_manager import (
    DownloadManager,
    build_format_choices,
)
from download_manager.models import DownloadQueue

TEST_TOKEN = "unit-test-token"
EXT_ORIGIN = "chrome-extension://unitextension"


def _fake_info() -> dict:
    return {
        "title": "Sample video",
        "duration": 95.0,
        "thumbnail": "https://example.com/thumb.jpg",
        "extractor_key": "TikTok",
        "formats": [
            {
                "format_id": "1080",
                "ext": "mp4",
                "vcodec": "h265",
                "acodec": "aac",
                "height": 1080,
                "filesize": 5_000_000,
            },
            {
                "format_id": "720",
                "ext": "mp4",
                "vcodec": "h265",
                "acodec": "aac",
                "height": 720,
                "filesize": 3_000_000,
            },
            {
                "format_id": "sd",
                "ext": "mp4",
                "vcodec": "h264",
                "acodec": "aac",
                "height": 480,
                "filesize": 1_000_000,
            },
            {
                "format_id": "sd-dup",
                "ext": "mp4",
                "vcodec": "h264",
                "acodec": "aac",
                "height": 480,
                "filesize": 1_000_000,
            },
            {"format_id": "src", "ext": "mp4", "vcodec": "h264", "acodec": "aac", "height": None},
            {"format_id": "audio", "ext": "m4a", "vcodec": "none", "acodec": "mp4a"},
            {"format_id": "m3u8", "ext": "mp4", "vcodec": "none", "acodec": "none"},
        ],
    }


def _fake_youtube_info_with_adaptive() -> dict:
    """Simulate YouTube info_dict with adaptive video-only streams."""
    return {
        "title": "YouTube Test Video",
        "duration": 120.0,
        "thumbnail": "https://example.com/yt_thumb.jpg",
        "extractor_key": "YouTube",
        "formats": [
            # Progressive (combined video+audio) - H.264
            {
                "format_id": "18",
                "ext": "mp4",
                "vcodec": "avc1.42001E",
                "acodec": "mp4a.40.2",
                "height": 360,
                "filesize": 2_000_000,
            },
            # Progressive (combined video+audio) - H.264 720p
            {
                "format_id": "22",
                "ext": "mp4",
                "vcodec": "avc1.64001F",
                "acodec": "mp4a.40.2",
                "height": 720,
                "filesize": 6_000_000,
            },
            # Progressive (combined video+audio) - H.264 1080p
            {
                "format_id": "37",
                "ext": "mp4",
                "vcodec": "avc1.640028",
                "acodec": "mp4a.40.2",
                "height": 1080,
                "filesize": 12_000_000,
            },
            # Adaptive video-only - VP9 1080p (needs audio)
            {
                "format_id": "248",
                "ext": "webm",
                "vcodec": "vp9",
                "acodec": "none",
                "height": 1080,
                "filesize": 8_000_000,
            },
            # Adaptive video-only - VP9 1440p (2K) (needs audio)
            {
                "format_id": "271",
                "ext": "webm",
                "vcodec": "vp9",
                "acodec": "none",
                "height": 1440,
                "filesize": 15_000_000,
            },
            # Adaptive video-only - AV1 2160p (4K) (needs audio)
            {
                "format_id": "398",
                "ext": "webm",
                "vcodec": "av01.0.08M.08",
                "acodec": "none",
                "height": 2160,
                "filesize": 30_000_000,
            },
            # Adaptive video-only - H.264 480p (needs audio)
            {
                "format_id": "135",
                "ext": "mp4",
                "vcodec": "avc1.4d401E",
                "acodec": "none",
                "height": 480,
                "filesize": 3_000_000,
            },
            # Adaptive video-only - H.264 360p (needs audio)
            {
                "format_id": "134",
                "ext": "mp4",
                "vcodec": "avc1.4d401E",
                "acodec": "none",
                "height": 360,
                "filesize": 1_500_000,
            },
            # Audio only - best audio
            {
                "format_id": "140",
                "ext": "m4a",
                "vcodec": "none",
                "acodec": "mp4a.40.2",
                "filesize": 3_000_000,
            },
            # Audio only - alternative
            {
                "format_id": "251",
                "ext": "webm",
                "vcodec": "none",
                "acodec": "opus",
                "filesize": 2_500_000,
            },
            # 3gp format (should be rejected due to size < 50KB or codec preference)
            {
                "format_id": "36",
                "ext": "3gp",
                "vcodec": "mp4v.20.3",
                "acodec": "mp4a.40.2",
                "height": 240,
                "filesize": 500_000,
            },
        ],
    }


class AdaptiveFormatTests(unittest.TestCase):
    def test_adaptive_video_streams_are_included(self):
        """Adaptive video-only streams that win their tier should appear in choices."""
        choices = build_format_choices(_fake_youtube_info_with_adaptive())
        format_ids = {c["format_id"] for c in choices}
        # Should include adaptive video formats that win their tier
        self.assertIn("398", format_ids)  # AV1 2160p (wins 4K tier)
        self.assertIn("271", format_ids)  # VP9 1440p (wins 2K tier)
        self.assertIn("135", format_ids)  # H.264 480p adaptive (wins 480p tier - no progressive)
        # 248 (VP9 1080p) loses to 37 (H.264 1080p progressive) because H.264 preferred ≤1080p
        # 134 (H.264 360p adaptive) loses to 18 (H.264 360p progressive) - same codec, first wins

    def test_adaptive_streams_have_needs_audio_flag(self):
        """Adaptive video streams that win their tier should have needs_audio=True."""
        choices = {
            c["format_id"]: c for c in build_format_choices(_fake_youtube_info_with_adaptive())
        }
        for fmt_id in ["398", "271", "135"]:
            self.assertTrue(choices[fmt_id]["needs_audio"], f"{fmt_id} should need audio")
            self.assertIn("+bestaudio", choices[fmt_id]["selector"])

    def test_progressive_streams_do_not_need_audio(self):
        """Progressive (combined) streams that win their tier should not need extra audio."""
        choices = {
            c["format_id"]: c for c in build_format_choices(_fake_youtube_info_with_adaptive())
        }
        for fmt_id in ["22", "37", "18"]:
            self.assertFalse(choices[fmt_id]["needs_audio"], f"{fmt_id} should not need audio")
            self.assertNotIn("+bestaudio", choices[fmt_id]["selector"])

    def test_audio_only_options_are_present(self):
        """MP3 quality options should be appended."""
        choices = build_format_choices(_fake_youtube_info_with_adaptive())
        labels = [c["label"] for c in choices if not c["has_video"]]
        self.assertTrue(any("MP3" in label for label in labels))

    def test_all_height_tiers_present(self):
        """All standard height tiers should be represented (one per tier)."""
        choices = build_format_choices(_fake_youtube_info_with_adaptive())
        heights = {c["height"] for c in choices if c["has_video"] and c["height"] is not None}
        # Should have one entry per tier: 2160, 1440, 1080, 720, 480, 360, 240
        expected_tiers = {2160, 1440, 1080, 720, 480, 360, 240}
        self.assertEqual(heights, expected_tiers)

    def test_3gp_at_240p_tier_is_kept_when_no_alternative(self):
        """3gp format at 240p is kept when no other format exists at that tier."""
        choices = {
            c["format_id"]: c for c in build_format_choices(_fake_youtube_info_with_adaptive())
        }
        # 36 is 3gp at 240p - no other 240p format exists, so it wins by default
        self.assertIn("36", choices)
        self.assertEqual(choices["36"]["height"], 240)


class FormatChoiceTests(unittest.TestCase):
    def test_choices_are_ordered_best_first(self):
        choices = build_format_choices(_fake_info())
        heights = [c["height"] for c in choices if c["has_video"]]
        # Now with tier deduplication: 1080, 720, 480 (src at height=None is not a tier)
        self.assertEqual(heights, [1080, 720, 480])

    def test_duplicate_renditions_are_collapsed(self):
        choices = build_format_choices(_fake_info())
        ids = [c["format_id"] for c in choices]
        # sd and sd-dup are both 480p H.264 - only first (sd) should remain
        self.assertEqual(ids.count("sd"), 1)
        self.assertNotIn("sd-dup", ids)

    def test_formats_without_media_are_removed(self):
        choices = build_format_choices(_fake_info())
        self.assertNotIn("m3u8", [c["format_id"] for c in choices])

    def test_labels_describe_quality_and_codec(self):
        labels = {c["format_id"]: c["label"] for c in build_format_choices(_fake_info())}
        # New label format includes codec, tier, and size
        self.assertIn("HEVC", labels["1080"])
        self.assertIn("1080p", labels["1080"])
        self.assertIn("H.264", labels["sd"])
        self.assertIn("480p", labels["sd"])
        # "src" (height=None) is not a standard tier, so it's excluded from tier-based list
        # Audio-only formats are replaced with generic "bestaudio" entries
        self.assertIn("bestaudio", labels)
        self.assertTrue(any("MP3" in label for label in labels.values()))

    def test_compatibility_flag_marks_hevc(self):
        choices = {c["format_id"]: c for c in build_format_choices(_fake_info())}
        self.assertFalse(choices["1080"]["compatible"])
        self.assertTrue(choices["sd"]["compatible"])

    def test_selector_is_forwarded_to_ytdlp(self):
        choices = {c["format_id"]: c for c in build_format_choices(_fake_info())}
        self.assertEqual(choices["sd"]["selector"], "sd")


class FormatSelectorResolutionTests(unittest.TestCase):
    def test_explicit_format_wins(self):
        self.assertEqual(DownloadManager._resolve_format("720+bestaudio", True), "720+bestaudio")

    def test_default_prefers_h264_when_ffmpeg_available(self):
        selector = DownloadManager._resolve_format(None, True)
        self.assertIn("h264", selector)

    def test_default_without_ffmpeg_stays_progressive(self):
        selector = DownloadManager._resolve_format(None, False)
        self.assertNotIn("+ba", selector)
        self.assertIn("mp4", selector)


class ProbeFormatsTests(unittest.TestCase):
    def _downloader(self) -> MagicMock:
        downloader = MagicMock()
        downloader.__enter__ = lambda self: self
        downloader.__exit__ = MagicMock(return_value=None)
        downloader.extract_info.return_value = _fake_info()
        return downloader

    def test_probe_returns_title_and_formats(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = DownloadManager(output_dir=directory)
            with patch("yt_dlp.YoutubeDL", return_value=self._downloader()):
                result = manager.probe_formats("https://www.tiktok.com/@u/video/1")
        self.assertEqual(result["title"], "Sample video")
        self.assertTrue(result["formats"])
        self.assertEqual(result["extractor"], "TikTok")

    def test_probe_failure_becomes_actionable_runtime_error(self):
        import yt_dlp

        with tempfile.TemporaryDirectory() as directory:
            manager = DownloadManager(output_dir=directory)
            downloader = self._downloader()
            downloader.extract_info.side_effect = yt_dlp.utils.DownloadError(
                "HTTP Error 429: Too Many Requests"
            )
            with (
                patch("yt_dlp.YoutubeDL", return_value=downloader),
                self.assertRaises(RuntimeError) as caught,
            ):
                manager.probe_formats("https://www.tiktok.com/@u/video/1")
        self.assertIn("rate-limiting", str(caught.exception))

    def test_probe_rejects_private_urls_before_starting_the_extractor(self):
        manager = DownloadManager()
        with (
            patch("yt_dlp.YoutubeDL") as youtube_dl,
            self.assertRaises(ValueError),
        ):
            manager.probe_formats("http://127.0.0.1/private")
        youtube_dl.assert_not_called()


class QueueFormatTests(unittest.TestCase):
    def test_media_format_round_trips_through_serialization(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "queue.json"
            queue = DownloadQueue(storage_path=path)
            queue.add_url("https://youtu.be/abc", media_format="720+bestaudio")

            reloaded = DownloadQueue.load_from_file(path)
            self.assertEqual(reloaded.items[0].media_format, "720+bestaudio")

    def test_selected_format_is_forwarded_to_manager(self):
        with tempfile.TemporaryDirectory() as directory:
            queue = DownloadQueue(storage_path=Path(directory) / "queue.json")
            queue.add_url("https://youtu.be/abc", media_format="1080+bestaudio")
            manager = MagicMock()
            manager.workers = 2
            manager.output_dir = directory
            manager.download.return_value = str(Path(directory) / "out.mp4")

            with patch("os.path.getsize", return_value=1234):
                queue.start_all(manager)

            self.assertEqual(
                manager.download.call_args.kwargs.get("media_format"), "1080+bestaudio"
            )

    def test_format_omitted_when_not_chosen(self):
        with tempfile.TemporaryDirectory() as directory:
            queue = DownloadQueue(storage_path=Path(directory) / "queue.json")
            queue.add_url("https://example.com/a.zip")
            manager = MagicMock()
            manager.workers = 2
            manager.output_dir = directory
            manager.download.return_value = str(Path(directory) / "out.bin")

            with patch("os.path.getsize", return_value=10):
                queue.start_all(manager)

            self.assertNotIn("media_format", manager.download.call_args.kwargs)


class BridgeFormatEndpointTests(unittest.TestCase):
    def _bridge(self, on_probe, on_url=None) -> BrowserCaptureServer:
        bridge = BrowserCaptureServer(
            on_url or (lambda url, fmt=None: None),
            port=0,
            token=TEST_TOKEN,
            on_probe=on_probe,
        )
        bridge.start()
        return bridge

    def _post(self, port: int, path: str, payload: dict, token=TEST_TOKEN):
        headers = {"Content-Type": "application/json", "Origin": EXT_ORIGIN}
        if token is not None:
            headers["X-Aurelia-Token"] = token
        with request.urlopen(
            request.Request(
                f"http://127.0.0.1:{port}{path}",
                data=json.dumps(payload).encode("utf-8"),
                headers=headers,
                method="POST",
            )
        ) as response:
            return json.loads(response.read().decode("utf-8"))

    def test_formats_endpoint_returns_quality_list(self):
        bridge = self._bridge(
            lambda url: (
                build_format_choices(_fake_info())
                and {
                    "title": "Sample",
                    "duration": 10.0,
                    "formats": build_format_choices(_fake_info()),
                }
            )
        )
        try:
            port = bridge._server.server_port  # type: ignore[union-attr]
            body = self._post(port, "/formats", {"url": "https://youtu.be/abc"})
            self.assertEqual(body["title"], "Sample")
            self.assertTrue(any(f["has_video"] for f in body["formats"]))
        finally:
            bridge.stop()

    def test_formats_endpoint_requires_token(self):
        bridge = self._bridge(lambda url: {"formats": []})
        try:
            port = bridge._server.server_port  # type: ignore[union-attr]
            with self.assertRaises(HTTPError) as ctx:
                self._post(port, "/formats", {"url": "https://youtu.be/abc"}, token=None)
            self.assertEqual(ctx.exception.code, 403)
        finally:
            bridge.stop()

    def test_formats_endpoint_rejects_web_origins(self):
        bridge = self._bridge(lambda url: {"formats": []})
        try:
            port = bridge._server.server_port  # type: ignore[union-attr]
            with self.assertRaises(HTTPError) as ctx:
                request.urlopen(
                    request.Request(
                        f"http://127.0.0.1:{port}/formats",
                        data=json.dumps({"url": "https://youtu.be/abc"}).encode("utf-8"),
                        headers={
                            "Content-Type": "application/json",
                            "Origin": "https://evil.example",
                            "X-Aurelia-Token": TEST_TOKEN,
                        },
                        method="POST",
                    )
                )
            self.assertEqual(ctx.exception.code, 403)
        finally:
            bridge.stop()

    def test_formats_endpoint_reports_probe_failure(self):
        def boom(url: str) -> dict:
            raise RuntimeError("anti-bot challenge")

        bridge = self._bridge(boom)
        try:
            port = bridge._server.server_port  # type: ignore[union-attr]
            with self.assertRaises(HTTPError) as ctx:
                self._post(port, "/formats", {"url": "https://youtu.be/abc"})
            self.assertEqual(ctx.exception.code, 502)
        finally:
            bridge.stop()

    def test_capture_forwards_chosen_format(self):
        captured: list[tuple[str, str | None]] = []
        bridge = BrowserCaptureServer(
            lambda url, fmt=None: captured.append((url, fmt)),
            port=0,
            token=TEST_TOKEN,
        )
        bridge.start()
        try:
            port = bridge._server.server_port  # type: ignore[union-attr]
            self._post(
                port,
                "/capture",
                {"url": "https://youtu.be/abc", "format": "720+bestaudio/best"},
            )
            self.assertEqual(captured, [("https://youtu.be/abc", "720+bestaudio/best")])
        finally:
            bridge.stop()

    def test_capture_without_format_passes_none(self):
        captured: list[tuple[str, str | None]] = []
        bridge = BrowserCaptureServer(
            lambda url, fmt=None: captured.append((url, fmt)),
            port=0,
            token=TEST_TOKEN,
        )
        bridge.start()
        try:
            port = bridge._server.server_port  # type: ignore[union-attr]
            self._post(port, "/capture", {"url": "https://youtu.be/abc"})
            self.assertEqual(captured, [("https://youtu.be/abc", None)])
        finally:
            bridge.stop()

    def test_probing_unavailable_returns_501(self):
        bridge = BrowserCaptureServer(lambda url, fmt=None: None, port=0, token=TEST_TOKEN)
        bridge.start()
        try:
            port = bridge._server.server_port  # type: ignore[union-attr]
            with self.assertRaises(HTTPError) as ctx:
                self._post(port, "/formats", {"url": "https://youtu.be/abc"})
            self.assertEqual(ctx.exception.code, 501)
        finally:
            bridge.stop()


if __name__ == "__main__":
    unittest.main()
