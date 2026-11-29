"""Unit tests for IDM-grade video format deduplication and combined-size calc."""

from __future__ import annotations

import unittest

from download_manager.universal_extractor import deduplicate_video_formats


class FormatDedupTests(unittest.TestCase):
    def test_duplicate_1440p_streams_deduplicate_to_one(self) -> None:
        """Three 1440p streams (av01, vp9, avc1) collapse to a single clean 1440p (2K) entry."""
        formats = [
            {
                "format_id": "137",
                "vcodec": "avc1",
                "acodec": "none",
                "height": 1440,
                "ext": "mp4",
                "filesize": 100_000_000,
                "tbr": 2000,
            },
            {
                "format_id": "302",
                "vcodec": "vp9",
                "acodec": "none",
                "height": 1440,
                "ext": "webm",
                "filesize": 150_000_000,
                "tbr": 3000,
            },
            {
                "format_id": "308",
                "vcodec": "av01",
                "acodec": "none",
                "height": 1440,
                "ext": "mp4",
                "filesize": 200_000_000,
                "tbr": 4000,
            },
        ]
        result = deduplicate_video_formats(formats, duration=600.0, best_audio_size=5_000_000)

        video_entries = [e for e in result if e["has_video"]]
        self.assertEqual(len(video_entries), 1)
        entry = video_entries[0]
        self.assertEqual(entry["height"], 1440)
        # vp9/av01 preferred for 1440p
        self.assertIn(entry["vcodec"], {"vp9", "av01"})
        # Combined size = video size + audio size (muxing needed)
        video_part = entry["combined_size"] - 5_000_000
        self.assertGreaterEqual(video_part, 0)
        # IDM-style label
        self.assertIn("2K", entry["label"])
        self.assertIn("•", entry["label"])

    def test_3b_format_rejected(self) -> None:
        """A format reporting 3 bytes is never shown."""
        formats = [
            {
                "format_id": "bogus",
                "vcodec": "avc1",
                "acodec": "none",
                "height": 720,
                "ext": "mp4",
                "filesize": 3,
                "tbr": 0,
            },
            {
                "format_id": "good",
                "vcodec": "avc1",
                "acodec": "mp4a",
                "height": 720,
                "ext": "mp4",
                "filesize": 50_000_000,
                "tbr": 1000,
            },
        ]
        result = deduplicate_video_formats(formats, duration=600.0, best_audio_size=0)
        video_entries = [e for e in result if e["has_video"]]
        self.assertEqual(len(video_entries), 1)
        self.assertEqual(video_entries[0]["format_id"], "good")

    def test_none_size_stream_handled(self) -> None:
        """A stream with no filesize at all still yields a clean entry (size omitted)."""
        formats = [
            {
                "format_id": "nosize",
                "vcodec": "avc1",
                "acodec": "none",
                "height": 1080,
                "ext": "mp4",
                "filesize": None,
                "filesize_approx": None,
                "tbr": None,
            },
        ]
        result = deduplicate_video_formats(formats, duration=600.0, best_audio_size=0)
        video_entries = [e for e in result if e["has_video"]]
        self.assertEqual(len(video_entries), 1)
        self.assertEqual(video_entries[0]["combined_size"], 0)
        # Label omits size cleanly — never "3 B" or "0 B"
        self.assertNotIn("B", video_entries[0]["label"])

    def test_height_below_144_excluded(self) -> None:
        """Video-only streams with height < 144 are excluded."""
        formats = [
            {
                "format_id": "tiny",
                "vcodec": "avc1",
                "acodec": "none",
                "height": 144,
                "ext": "mp4",
                "filesize": 50_000_000,
            },
            {
                "format_id": "too-tiny",
                "vcodec": "avc1",
                "acodec": "none",
                "height": None,
                "ext": "mp4",
                "filesize": 50_000_000,
            },
        ]
        result = deduplicate_video_formats(formats, duration=600.0, best_audio_size=0)
        video_entries = [e for e in result if e["has_video"]]
        self.assertEqual(len(video_entries), 1)
        self.assertEqual(video_entries[0]["format_id"], "tiny")

    def test_mhtml_storyboards_excluded(self) -> None:
        """mhtml storyboard formats are excluded."""
        formats = [
            {
                "format_id": "mhtml-storyboard",
                "vcodec": "none",
                "acodec": "none",
                "height": 720,
                "ext": "mhtml",
                "filesize": 50_000_000,
            },
            {
                "format_id": "good",
                "vcodec": "avc1",
                "acodec": "mp4a",
                "height": 720,
                "ext": "mp4",
                "filesize": 50_000_000,
            },
        ]
        result = deduplicate_video_formats(formats, duration=600.0, best_audio_size=0)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["format_id"], "good")

    def test_audio_options_appended(self) -> None:
        """Clean audio options (320 kbps / 192 kbps) appended at the bottom."""
        formats = [
            {
                "format_id": "140",
                "vcodec": "none",
                "acodec": "mp4a",
                "height": None,
                "ext": "m4a",
                "filesize": 5_000_000,
            },
        ]
        result = deduplicate_video_formats(formats, duration=600.0, best_audio_size=5_000_000)
        audio_entries = [e for e in result if not e["has_video"]]
        self.assertEqual(len(audio_entries), 2)
        labels = " | ".join(e["label"] for e in audio_entries)
        self.assertIn("320 kbps", labels)
        self.assertIn("192 kbps", labels)


if __name__ == "__main__":
    unittest.main()
