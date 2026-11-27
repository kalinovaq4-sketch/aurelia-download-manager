from __future__ import annotations

import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from download_manager.database import DownloadDatabase, normalize_download_url
from download_manager.duplicate_checker import check_duplicate
from download_manager.ui.duplicate_dialog import DuplicateWarningDialog

_app = QApplication.instance() or QApplication([])


class DownloadDatabaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.database = DownloadDatabase(Path(self.directory.name) / "history.sqlite3")

    def test_normalization_removes_tracking_parameters_but_keeps_download_options(self) -> None:
        normalized = normalize_download_url(
            "HTTPS://EXAMPLE.COM:443/file.zip?utm_source=mail&token=abc#download"
        )
        self.assertEqual(normalized, "https://example.com/file.zip?token=abc")

    def test_exact_url_history_match_ignores_tracking_parameters(self) -> None:
        self.database.record_download(
            "https://example.com/file.zip?utm_campaign=spring",
            "file.zip",
            "C:/Downloads/file.zip",
            1000,
            "completed",
        )
        result = self.database.find_duplicate(
            "https://example.com/file.zip?utm_campaign=summer", "renamed.zip", 0
        )
        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual(result["status"], "completed")
        self.assertTrue(result["downloaded_at"])

    def test_filename_and_size_match_uses_one_percent_tolerance(self) -> None:
        self.database.record_download(
            "https://example.com/first",
            "package.zip",
            "C:/Downloads/package.zip",
            10000,
            "completed",
        )
        self.assertIsNotNone(
            self.database.find_duplicate("https://example.org/other", "PACKAGE.ZIP", 10099)
        )
        self.assertIsNone(
            self.database.find_duplicate("https://example.org/other", "package.zip", 10101)
        )

    def test_interrupted_downloads_can_be_found_and_marked_paused(self) -> None:
        self.database.record_download(
            "https://example.com/interrupted.zip",
            "interrupted.zip",
            Path(self.directory.name) / "interrupted.zip",
            100,
            "in_progress",
        )
        interrupted = self.database.get_interrupted_downloads()
        self.assertEqual(len(interrupted), 1)
        self.assertEqual(interrupted[0]["status"], "in_progress")
        self.assertEqual(self.database.mark_downloads_paused(), 1)
        self.assertEqual(self.database.get_interrupted_downloads(), [])

    def test_setting_round_trips_in_sqlite(self) -> None:
        self.assertTrue(self.database.get_setting("warn_duplicates", True))
        self.database.set_setting("warn_duplicates", False)
        self.assertFalse(self.database.get_setting("warn_duplicates", True))

    def test_concurrent_download_history_writes_are_serialized(self) -> None:
        def record(index: int) -> None:
            self.database.record_download(
                f"https://example.com/file-{index}.zip",
                f"file-{index}.zip",
                Path(self.directory.name) / f"file-{index}.zip",
                index + 1,
                "active",
            )

        with ThreadPoolExecutor(max_workers=12) as executor:
            list(executor.map(record, range(60)))

        with closing(self.database._connect()) as connection:
            count = connection.execute("SELECT COUNT(*) FROM downloads").fetchone()[0]
        self.assertEqual(count, 60)

    def test_exact_url_result_includes_path_size_and_download_date(self) -> None:
        self.database.record_download(
            "https://example.com/archive.zip?utm_source=feed",
            "archive.zip",
            "C:/Downloads/archive.zip",
            4096,
            "completed",
        )
        result = check_duplicate(
            "https://example.com/archive.zip?utm_source=other",
            filename="archive.zip",
            output_dir=self.directory.name,
            database=self.database,
        )
        self.assertTrue(result.is_duplicate)
        self.assertEqual(result.match_reason, "Exact URL match")
        self.assertEqual(result.existing_file_path, "C:/Downloads/archive.zip")
        self.assertEqual(result.file_size, 4096)
        self.assertTrue(result.downloaded_date)

    def test_disk_duplicate_requires_a_nonzero_file(self) -> None:
        root = Path(self.directory.name) / "downloads"
        target = root / "Aurelia Download Manager" / "Documents" / "report.pdf"
        target.parent.mkdir(parents=True)
        target.touch()
        empty_result = check_duplicate(
            "https://example.com/report.pdf",
            filename="report.pdf",
            output_dir=root,
            category="Documents",
            database=self.database,
        )
        self.assertFalse(empty_result.is_duplicate)
        target.write_bytes(b"existing")
        disk_result = check_duplicate(
            "https://example.com/report.pdf",
            filename="report.pdf",
            output_dir=root,
            category="Documents",
            database=self.database,
        )
        self.assertTrue(disk_result.is_duplicate)
        self.assertEqual(disk_result.match_reason, "File already exists on disk")
        self.assertEqual(disk_result.file_size, 8)

    def test_music_category_checks_the_music_folder(self) -> None:
        root = Path(self.directory.name) / "downloads"
        target = root / "Aurelia Download Manager" / "Music" / "track.mp3"
        target.parent.mkdir(parents=True)
        target.write_bytes(b"mp3")
        result = check_duplicate(
            "https://example.com/track.mp3",
            filename="track.mp3",
            output_dir=root,
            category="Audio",
            database=self.database,
        )
        self.assertTrue(result.is_duplicate)
        self.assertEqual(result.existing_file_path, str(target))


class DownloadHistoryIntegrationTests(unittest.TestCase):
    def test_queue_records_active_then_completed_downloads(self) -> None:
        from download_manager.models import DownloadQueue

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "downloads"
            output.mkdir()
            queue = DownloadQueue(root / "queue.json")
            status = queue.add_url("https://example.com/archive.zip")

            class _Manager:
                output_dir = str(output)
                workers = 1

                def download(self, url, **kwargs):
                    active = queue.database.find_duplicate(url, "archive.zip", 100)
                    self.assert_active = active["status"] if active else "missing"
                    target = output / "Aurelia Download Manager" / "Compressed" / "archive.zip"
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(b"x" * 100)
                    kwargs["progress_callback"](100, 100)
                    return str(target)

            manager = _Manager()
            queue.start_item(manager, status)

            history = queue.database.find_duplicate(status.url, "archive.zip", 100)
            self.assertEqual(manager.assert_active, "active")
            self.assertIsNotNone(history)
            assert history is not None
            self.assertEqual(history["status"], "completed")
            self.assertEqual(history["file_size"], 100)

    def test_completed_history_uses_the_converted_artifact_size(self) -> None:
        from download_manager.models import DownloadQueue

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "downloads"
            output.mkdir()
            queue = DownloadQueue(root / "queue.json")
            status = queue.add_url("https://example.com/track.m4a")

            class _Manager:
                output_dir = str(output)
                workers = 1

                def download(self, url, **kwargs):
                    source = output / "track.m4a"
                    source.write_bytes(b"source bytes")
                    return str(source)

            def convert(item, _cancel_event):
                converted = output / "track.mp3"
                converted.write_bytes(b"final mp3 payload")
                item.destination = str(converted)
                return str(converted)

            with patch.object(queue, "_apply_conversion", side_effect=convert):
                queue.start_item(_Manager(), status)

            history = queue.database.find_duplicate(status.url, "track.mp3", 17)
            self.assertIsNotNone(history)
            assert history is not None
            self.assertEqual(history["file_size"], 17)
            self.assertEqual(history["file_path"], str(output / "track.mp3"))


class DuplicateWarningDialogTests(unittest.TestCase):
    def test_open_existing_file_uses_its_path(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "file.zip"
            target.write_bytes(b"data")
            dialog = DuplicateWarningDialog("file.zip", 4, str(target))
            with patch("download_manager.ui.duplicate_dialog.QDesktopServices.openUrl") as open_url:
                dialog.open_button.click()
            self.assertEqual(dialog.action, "open")
            self.assertEqual(Path(open_url.call_args.args[0].toLocalFile()), target)

    def test_missing_file_opens_existing_parent_directory(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "moved.zip"
            dialog = DuplicateWarningDialog(
                "moved.zip", 4, str(missing), "2026-01-02T03:04:00+00:00"
            )
            with patch("download_manager.ui.duplicate_dialog.QDesktopServices.openUrl") as open_url:
                dialog.open_button.click()
            self.assertTrue(dialog.missing_warning.text())
            self.assertEqual(Path(open_url.call_args.args[0].toLocalFile()), Path(directory))

    def test_open_is_disabled_when_neither_file_nor_parent_exists(self) -> None:
        missing = Path(tempfile.gettempdir()) / "missing-parent" / "file.zip"
        dialog = DuplicateWarningDialog("file.zip", 4, str(missing))
        self.assertFalse(dialog.open_button.isEnabled())
        dialog.cancel_button.click()
        self.assertEqual(dialog.result(), dialog.DialogCode.Rejected)


if __name__ == "__main__":
    unittest.main()
