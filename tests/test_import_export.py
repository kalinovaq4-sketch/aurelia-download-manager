import csv
import json
import tempfile
import unittest
from pathlib import Path

from download_manager.import_export import (
    export_queue,
    export_queue_csv,
    export_queue_html,
    import_queue,
)
from download_manager.models import DownloadQueue, DownloadStatus


class ImportExportTests(unittest.TestCase):
    def test_csv_export_ignores_malformed_tags(self):
        with tempfile.TemporaryDirectory() as directory:
            queue = DownloadQueue(Path(directory) / "queue.json")
            queue.items.append(
                DownloadStatus(
                    url="https://example.com/file.zip",
                    metadata={"tags": 12},
                )
            )
            export_path = Path(directory) / "queue.csv"

            export_queue_csv(queue, export_path)

            with export_path.open(newline="", encoding="utf-8") as csv_file:
                rows = list(csv.DictReader(csv_file))

        self.assertEqual(rows[0]["tags"], "")

    def test_html_export_escapes_queue_content(self):
        with tempfile.TemporaryDirectory() as directory:
            queue = DownloadQueue(Path(directory) / "queue.json")
            queue.items.append(
                DownloadStatus(
                    url="https://example.com/<script>alert(1)</script>",
                    destination="<b>downloads</b>",
                    metadata={"category": "<img src=x onerror=alert(1)>"},
                )
            )
            export_path = Path(directory) / "queue.html"

            export_queue_html(queue, export_path, title="<script>title</script>")

            html = export_path.read_text(encoding="utf-8")

        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;title&lt;/script&gt;", html)
        self.assertIn("&lt;b&gt;downloads&lt;/b&gt;", html)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", html)

    def test_json_and_csv_dispatch_round_trip_queue_items(self):
        with tempfile.TemporaryDirectory() as directory:
            source = DownloadQueue(Path(directory) / "source.json")
            source.items.append(
                DownloadStatus(
                    url="https://example.com/file.zip",
                    destination="downloads/file.zip",
                    priority=25,
                    metadata={"category": "archives", "tags": ["daily", "important"]},
                )
            )
            json_path = Path(directory) / "queue.json"
            csv_path = Path(directory) / "queue.csv"
            export_queue(source, json_path)
            export_queue(source, csv_path, "csv")

            imported_json = DownloadQueue(Path(directory) / "json-import.json")
            imported_csv = DownloadQueue(Path(directory) / "csv-import.json")
            self.assertEqual(import_queue(imported_json, json_path), 1)
            self.assertEqual(import_queue(imported_csv, csv_path), 1)

        self.assertEqual(imported_json.items[0].url, source.items[0].url)
        self.assertEqual(imported_json.items[0].downloaded, 0)
        self.assertEqual(imported_csv.items[0].priority, 25)
        self.assertEqual(imported_csv.items[0].metadata["tags"], ["daily", "important"])

    def test_import_rejects_missing_and_unsupported_files(self):
        with tempfile.TemporaryDirectory() as directory:
            queue = DownloadQueue(Path(directory) / "queue.json")

            with self.assertRaises(FileNotFoundError):
                import_queue(queue, Path(directory) / "missing.json")
            with self.assertRaises(ValueError):
                import_queue(queue, Path(directory) / "queue.html")

    def test_csv_import_skips_invalid_rows_and_recovers_metadata(self):
        headers = [
            "url",
            "destination",
            "priority",
            "max_retries",
            "media_format",
            "category",
            "tags",
            "scheduled_at",
            "created_at",
            "metadata",
        ]
        rows = [
            {"url": "", "priority": "0"},
            {
                "url": "https://example.com/good",
                "priority": "2",
                "category": "video",
                "tags": "one; two",
                "scheduled_at": "not-a-time",
                "metadata": "{broken-json",
            },
            {"url": "https://example.com/bad", "priority": "not-an-integer"},
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "input.csv"
            with path.open("w", newline="", encoding="utf-8") as csv_file:
                writer = csv.DictWriter(csv_file, fieldnames=headers)
                writer.writeheader()
                writer.writerows(rows)
            queue = DownloadQueue(Path(directory) / "queue.json")

            imported = import_queue(queue, path)

        self.assertEqual(imported, 1)
        self.assertEqual(queue.items[0].metadata, {"category": "video", "tags": ["one", "two"]})
        self.assertEqual(queue.items[0].scheduled_at, 0)

    def test_json_import_skips_invalid_items(self):
        with tempfile.TemporaryDirectory() as directory:
            queue = DownloadQueue(Path(directory) / "queue.json")
            path = Path(directory) / "invalid.json"
            path.write_text(json.dumps({"items": [None]}), encoding="utf-8")

            self.assertEqual(import_queue(queue, path), 0)


if __name__ == "__main__":
    unittest.main()
