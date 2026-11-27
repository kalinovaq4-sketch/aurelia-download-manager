from __future__ import annotations

import tempfile
import threading
import unittest
import zipfile
from pathlib import Path

from download_manager.universal_converter import (
    convert_file,
    detect_category,
    target_formats_for,
)


class UniversalConverterTests(unittest.TestCase):
    def test_detects_categories_and_lists_targets(self) -> None:
        self.assertEqual(detect_category(Path("sample.png")), "Image")
        self.assertEqual(detect_category(Path("sample.mp3")), "Audio")
        self.assertIn(".jpg", target_formats_for(Path("sample.png")))
        self.assertIn(".mp4", target_formats_for(Path("sample.mp3")))

    def test_converts_image_with_pillow_when_available(self) -> None:
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is not installed")

        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.png"
            target = Path(directory) / "source.jpg"
            Image.new("RGB", (4, 4), (34, 139, 230)).save(source)

            result = convert_file(source, target, cancel_event=threading.Event())

            self.assertEqual(result, target)
            self.assertTrue(target.is_file())

    def test_creates_zip_archive(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.txt"
            target = root / "source.zip"
            source.write_text("Aurelia", encoding="utf-8")

            result = convert_file(source, target)

            self.assertEqual(result, target)
            with zipfile.ZipFile(target) as archive:
                self.assertIn("source.txt", archive.namelist())
