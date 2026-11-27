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


class FormatChoiceTests(unittest.TestCase):
    def test_choices_are_ordered_best_first(self):
        choices = build_format_choices(_fake_info())
        heights = [c["height"] for c in choices if c["has_video"]]
        self.assertEqual(heights, [1080, 720, 480, None])

    def test_duplicate_renditions_are_collapsed(self):
        choices = build_format_choices(_fake_info())
        ids = [c["format_id"] for c in choices]
        self.assertEqual(ids.count("sd"), 1)
        self.assertNotIn("sd-dup", ids)

    def test_formats_without_media_are_removed(self):
        choices = build_format_choices(_fake_info())
        self.assertNotIn("m3u8", [c["format_id"] for c in choices])

    def test_labels_describe_quality_and_codec(self):
        labels = {c["format_id"]: c["label"] for c in build_format_choices(_fake_info())}
        self.assertEqual(labels["1080"], "1080p HEVC")
        self.assertEqual(labels["sd"], "480p H.264")
        self.assertEqual(labels["src"], "Original H.264")
        self.assertEqual(labels["audio"], "Audio only")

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
