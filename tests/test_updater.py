from __future__ import annotations

import io
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from download_manager.updater import (
    compare_versions,
    download_app_installer,
    extractor_plugin_dir,
    install_extractor_update,
    prioritize_extractor_plugins,
)


class UpdaterTests(unittest.TestCase):
    def test_semantic_version_comparison(self) -> None:
        self.assertGreater(compare_versions("1.2.0", "1.1.9"), 0)
        self.assertEqual(compare_versions("1.1.0", "1.1"), 0)
        self.assertLess(compare_versions("0.9.0", "1.0.0"), 0)

    def test_extractor_plugin_directory_is_in_local_app_data(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            old = os.environ.get("LOCALAPPDATA")
            os.environ["LOCALAPPDATA"] = directory
            try:
                plugin_dir = prioritize_extractor_plugins()
                self.assertEqual(plugin_dir, Path(directory) / "AureliaDownloadManager" / "plugins")
                self.assertTrue(plugin_dir.is_dir())
            finally:
                if old is None:
                    os.environ.pop("LOCALAPPDATA", None)
                else:
                    os.environ["LOCALAPPDATA"] = old

    def test_extractor_update_rejects_archive_path_traversal(self) -> None:
        archive_data = io.BytesIO()
        with zipfile.ZipFile(archive_data, "w") as archive:
            archive.writestr("../outside.py", "unsafe = True")

        with tempfile.TemporaryDirectory() as directory:
            old_local_app_data = os.environ.get("LOCALAPPDATA")
            os.environ["LOCALAPPDATA"] = directory
            try:
                with patch("download_manager.updater.urllib.request.urlopen") as urlopen:
                    urlopen.return_value.__enter__.return_value.read.return_value = (
                        archive_data.getvalue()
                    )
                    with self.assertRaisesRegex(ValueError, "unsafe path"):
                        install_extractor_update("https://aditsoftcare.com/extractors.zip", "1.2")
                self.assertFalse((Path(directory) / "outside.py").exists())
                self.assertFalse((extractor_plugin_dir() / "extractor_version.txt").exists())
            finally:
                if old_local_app_data is None:
                    os.environ.pop("LOCALAPPDATA", None)
                else:
                    os.environ["LOCALAPPDATA"] = old_local_app_data

    def test_extractor_update_installs_archive_and_version_marker(self) -> None:
        archive_data = io.BytesIO()
        with zipfile.ZipFile(archive_data, "w") as archive:
            archive.writestr("yt_dlp_plugins/extractor/custom.py", "VALUE = 1")

        with tempfile.TemporaryDirectory() as directory:
            old_local_app_data = os.environ.get("LOCALAPPDATA")
            os.environ["LOCALAPPDATA"] = directory
            try:
                with patch("download_manager.updater.urllib.request.urlopen") as urlopen:
                    urlopen.return_value.__enter__.return_value.read.return_value = (
                        archive_data.getvalue()
                    )
                    target = install_extractor_update(
                        "https://aditsoftcare.com/extractors.zip", "1.2.0"
                    )
                self.assertEqual(
                    (target / "yt_dlp_plugins" / "extractor" / "custom.py").read_text(),
                    "VALUE = 1",
                )
                self.assertEqual((target / "extractor_version.txt").read_text(), "1.2.0")
            finally:
                if old_local_app_data is None:
                    os.environ.pop("LOCALAPPDATA", None)
                else:
                    os.environ["LOCALAPPDATA"] = old_local_app_data

    def test_app_installer_uses_aurelia_download_engine_and_standard_name(self) -> None:
        class FakeDownloadManager:
            def __init__(self) -> None:
                self.call = None

            def download(self, url: str, *, destination: str) -> str:
                self.call = (url, destination)
                return destination

        with (
            tempfile.TemporaryDirectory() as directory,
            patch("download_manager.updater.Path.home", return_value=Path(directory)),
        ):
            manager = FakeDownloadManager()
            installer = download_app_installer(manager, "https://aditsoftcare.com/setup.exe")

        self.assertEqual(Path(installer).name, "AureliaDownloadManager_Setup.exe")
        self.assertEqual(manager.call, ("https://aditsoftcare.com/setup.exe", installer))

    def test_app_installer_does_not_bypass_download_engine_on_failure(self) -> None:
        class FailingDownloadManager:
            def download(self, _url: str, *, destination: str) -> str:
                raise OSError("network unavailable")

        with patch("download_manager.updater.urllib.request.urlopen") as urlopen:
            with self.assertRaisesRegex(OSError, "network unavailable"):
                download_app_installer(
                    FailingDownloadManager(), "https://aditsoftcare.com/setup.exe"
                )
        urlopen.assert_not_called()

    def test_updates_require_https(self) -> None:
        with self.assertRaisesRegex(ValueError, "HTTPS"):
            download_app_installer(object(), "http://aditsoftcare.com/setup.exe")
