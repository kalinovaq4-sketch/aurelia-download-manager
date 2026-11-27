from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from download_manager.resources import resource_path


class ResourcePathTests(unittest.TestCase):
    def test_dev_resource_paths_resolve_to_source_tree(self) -> None:
        self.assertTrue(
            resource_path("download_manager", "assets", "download-manager.svg").is_file()
        )
        self.assertTrue(resource_path("LICENSE.txt").is_file())
        self.assertTrue(resource_path("THIRD_PARTY_NOTICES.txt").is_file())

    def test_frozen_resource_paths_prefer_meipass(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            bundle = Path(directory)
            (bundle / "download_manager" / "assets").mkdir(parents=True)
            icon = bundle / "download_manager" / "assets" / "download-manager.svg"
            icon.write_text("<svg/>", encoding="utf-8")
            with (
                patch.object(sys, "frozen", True, create=True),
                patch.object(sys, "_MEIPASS", str(bundle), create=True),
            ):
                resolved = resource_path("download_manager", "assets", "download-manager.svg")
        self.assertEqual(resolved, icon.resolve())

    def test_frozen_legal_documents_resolve_from_bundle(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            bundle = Path(directory)
            license_file = bundle / "LICENSE.txt"
            license_file.write_text("license", encoding="utf-8")
            with (
                patch.object(sys, "frozen", True, create=True),
                patch.object(sys, "_MEIPASS", str(bundle), create=True),
            ):
                resolved = resource_path("LICENSE.txt")
        self.assertEqual(resolved, license_file.resolve())
