"""Tests for the universal 4-stage link resolver and drop-zone ingestion."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from download_manager import universal_extractor as ue
from download_manager.drop_zone import FloatingDropZone, _extract_html_url


class DirectFileResolutionTests(unittest.TestCase):
    def test_direct_image_resolves_to_images_category(self) -> None:
        probe = {
            "final_url": "https://cdn.test/photo.jpg",
            "content_type": "image/jpeg",
            "filename": "photo.jpg",
            "size": 2048,
        }
        with patch.object(ue, "_http_probe", return_value=probe):
            result = ue.resolve_link("https://cdn.test/photo.jpg")
        self.assertEqual(result["kind"], "direct")
        self.assertEqual(result["category"], "Images")
        self.assertTrue(result["filename"].endswith(".jpg"))

    def test_direct_pdf_resolves_to_documents(self) -> None:
        probe = {
            "final_url": "https://x.test/manual.pdf",
            "content_type": "application/pdf",
            "filename": "manual.pdf",
            "size": 10,
        }
        with patch.object(ue, "_http_probe", return_value=probe):
            result = ue.resolve_link("https://x.test/manual.pdf")
        self.assertEqual(result["category"], "Documents")


class MediaResolutionTests(unittest.TestCase):
    def test_video_page_resolves_via_media_probe(self) -> None:
        html_probe = {"final_url": "u", "content_type": "text/html", "filename": "watch", "size": 0}
        media = {"title": "Clip", "formats": [{"has_video": True}]}
        with (
            patch.object(ue, "_http_probe", return_value=html_probe),
            patch.object(ue, "_fetch_text", return_value="<html></html>"),
        ):
            result = ue.resolve_link(
                "https://www.youtube.com/watch?v=abc", media_probe=lambda _u: media
            )
        self.assertEqual(result["kind"], "media")
        self.assertEqual(result["category"], "Video")
        self.assertTrue(result["filename"].endswith(".mp4"))

    def test_audio_page_resolves_to_music_mp3(self) -> None:
        html_probe = {"final_url": "u", "content_type": "text/html", "filename": "s", "size": 0}
        media = {"title": "Song", "formats": [{"has_video": False}]}
        with (
            patch.object(ue, "_http_probe", return_value=html_probe),
            patch.object(ue, "_fetch_text", return_value="<html></html>"),
        ):
            result = ue.resolve_link("https://soundcloud.test/song", media_probe=lambda _u: media)
        self.assertEqual(result["category"], "Music")
        self.assertTrue(result["filename"].endswith(".mp3"))


class HtmlAssetScanTests(unittest.TestCase):
    HTML = """
    <html><head>
      <meta property="og:image" content="https://cdn.test/cover.jpg">
    </head><body>
      <img src="https://cdn.test/gallery1.jpg" width="1200">
      <img src="https://cdn.test/icon.png" width="16">
      <a href="/files/brochure.pdf">PDF</a>
      <a href="/files/archive.zip">ZIP</a>
    </body></html>
    """

    def _resolve(self, html: str, media=None):
        html_probe = {"final_url": "u", "content_type": "text/html", "filename": "p", "size": 0}
        with (
            patch.object(ue, "_http_probe", return_value=html_probe),
            patch.object(ue, "_fetch_text", return_value=html),
        ):
            return ue.resolve_link("https://site.test/page", media_probe=media or (lambda _u: {}))

    def test_multiple_assets_are_extracted(self) -> None:
        result = self._resolve(self.HTML)
        assets = result.get("assets") or []
        urls = " ".join(str(a["url"]) for a in assets)
        self.assertIn("gallery1.jpg", urls)
        self.assertIn("brochure.pdf", urls)
        self.assertIn("archive.zip", urls)
        categories = {a["category"] for a in assets}
        self.assertIn("Images", categories)
        self.assertIn("Documents", categories)
        self.assertIn("Compressed", categories)

    def test_single_asset_resolves_directly(self) -> None:
        html = '<html><body><img src="https://cdn.test/only.png" width="1000"></body></html>'
        result = self._resolve(html)
        self.assertEqual(result["kind"], "asset")
        self.assertEqual(result["category"], "Images")
        self.assertTrue(result["filename"].endswith(".png"))

    def test_empty_page_falls_back_to_html(self) -> None:
        result = self._resolve("<html><body>nothing here</body></html>")
        self.assertEqual(result["kind"], "html")
        self.assertTrue(result["filename"].endswith(".html"))


class DropZoneIngestionTests(unittest.TestCase):
    def test_extract_html_url_picks_img_src(self) -> None:
        html = '<img src="https://cdn.test/pic.webp" alt="x">'
        self.assertEqual(_extract_html_url(html), "https://cdn.test/pic.webp")

    def test_extract_url_from_text(self) -> None:
        self.assertEqual(
            FloatingDropZone.extract_url("see https://x.test/a.png now"),
            "https://x.test/a.png",
        )


if __name__ == "__main__":
    unittest.main()
