# MIT License
#
# Copyright (c) 2025 AditSoft Technologies Ltd.
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

from __future__ import annotations

import csv
import json
import logging
from datetime import UTC, datetime
from html import escape
from pathlib import Path

from .models import DownloadQueue, DownloadStatus

logger = logging.getLogger(__name__)


def export_queue_json(queue: DownloadQueue, path: str | Path, pretty: bool = True) -> str:
    """Export queue to JSON file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "version": "1.0",
        "exported_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "items": [item.to_dict() for item in queue.items],
    }
    path.write_text(json.dumps(data, indent=2 if pretty else None), encoding="utf-8")
    logger.info("Exported queue to JSON: %s (%d items)", path, len(queue.items))
    return str(path)


def import_queue_json(queue: DownloadQueue, path: str | Path) -> int:
    """Import queue from JSON file."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Import file not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    imported = 0
    for item_data in data.get("items", []):
        try:
            status = DownloadStatus.from_dict(item_data)
            # Reset runtime state
            status.is_running = False
            status.is_paused = False
            status.error = ""
            status.downloaded = 0
            status.percent_complete = 0.0
            status.speed = 0.0
            status.eta_seconds = 0.0
            queue.items.append(status)
            imported += 1
        except Exception as exc:
            logger.warning("Failed to import item: %s", exc)
    queue.save_to_file(queue.storage_path)
    logger.info("Imported %d items from JSON: %s", imported, path)
    return imported


def export_queue_csv(queue: DownloadQueue, path: str | Path) -> str:
    """Export queue to CSV file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "url",
                "destination",
                "priority",
                "max_retries",
                "media_format",
                "convert_profile",
                "convert_quality",
                "category",
                "tags",
                "scheduled_at",
                "created_at",
                "metadata",
            ]
        )
        for item in queue.items:
            metadata = item.metadata
            raw_tags = metadata.get("tags", [])
            tags = (
                [tag for tag in raw_tags if isinstance(tag, str)]
                if isinstance(raw_tags, list)
                else []
            )
            writer.writerow(
                [
                    item.url,
                    item.destination,
                    item.priority,
                    item.max_retries,
                    item.media_format,
                    item.convert_profile,
                    item.convert_quality,
                    metadata.get("category", ""),
                    ";".join(tags),
                    datetime.fromtimestamp(item.scheduled_at).isoformat()
                    if item.scheduled_at > 0
                    else "",
                    datetime.fromtimestamp(item.created_at).isoformat()
                    if item.created_at > 0
                    else "",
                    json.dumps(
                        {k: v for k, v in metadata.items() if k not in {"category", "tags"}}
                    ),
                ]
            )
    logger.info("Exported queue to CSV: %s (%d items)", path, len(queue.items))
    return str(path)


def import_queue_csv(queue: DownloadQueue, path: str | Path) -> int:
    """Import queue from CSV file."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Import file not found: {path}")
    imported = 0
    with path.open("r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            try:
                url = row.get("url", "").strip()
                if not url:
                    continue
                metadata = {}
                if row.get("metadata"):
                    try:
                        metadata = json.loads(row["metadata"])
                    except json.JSONDecodeError:
                        pass
                if row.get("category"):
                    metadata["category"] = row["category"]
                if row.get("tags"):
                    metadata["tags"] = [t.strip() for t in row["tags"].split(";") if t.strip()]

                scheduled_at = 0.0
                if row.get("scheduled_at"):
                    try:
                        scheduled_at = datetime.fromisoformat(row["scheduled_at"]).timestamp()
                    except ValueError:
                        pass

                status = DownloadStatus(
                    url=url,
                    destination=row.get("destination", ""),
                    priority=int(row.get("priority", 0) or 0),
                    max_retries=int(row.get("max_retries", 3) or 3),
                    media_format=row.get("media_format", ""),
                    convert_profile=row.get("convert_profile", "") or "",
                    convert_quality=row.get("convert_quality", "") or "",
                    scheduled_at=scheduled_at,
                    metadata=metadata,
                )
                queue.items.append(status)
                imported += 1
            except Exception as exc:
                logger.warning("Failed to import CSV row: %s", exc)
    queue.save_to_file(queue.storage_path)
    logger.info("Imported %d items from CSV: %s", imported, path)
    return imported


def export_queue_html(
    queue: DownloadQueue, path: str | Path, title: str = "Aurelia Download Queue"
) -> str:
    """Export queue to HTML file with a nice table."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    safe_title = escape(title)

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{safe_title}</title>
    <style>
        body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; margin: 2rem; background: #1a1d21; color: #eef3ef; }}
        h1 {{ color: #55d2be; border-bottom: 1px solid #4d5b51; padding-bottom: 0.5rem; }}
        .meta {{ color: #b1bcb5; margin-bottom: 1rem; }}
        table {{ width: 100%; border-collapse: collapse; }}
        th, td {{ padding: 0.75rem; text-align: left; border-bottom: 1px solid #4d5b51; }}
        th {{ background: #191f1b; color: #55d2be; font-weight: 600; }}
        tr:hover {{ background: rgba(85, 210, 190, 0.05); }}
        .url {{ font-family: monospace; font-size: 0.875rem; word-break: break-all; }}
        .status-badge {{ display: inline-block; padding: 0.25rem 0.5rem; border-radius: 4px; font-size: 0.75rem; font-weight: 600; }}
        .status-queued {{ background: rgba(155, 161, 174, 0.2); color: #9ba1ae; }}
        .status-running {{ background: rgba(85, 210, 190, 0.2); color: #a4f3e5; }}
        .status-paused {{ background: rgba(247, 200, 91, 0.2); color: #f7c85b; }}
        .status-complete {{ background: rgba(84, 201, 149, 0.2); color: #54c995; }}
        .status-failed {{ background: rgba(240, 113, 113, 0.2); color: #f07171; }}
        .priority {{ display: inline-block; padding: 0.125rem 0.375rem; border-radius: 3px; font-size: 0.7rem; font-weight: 700; }}
        .priority-1 {{ background: rgba(84, 201, 149, 0.2); color: #54c995; }}
        .priority-2 {{ background: rgba(247, 200, 91, 0.2); color: #f7c85b; }}
        .priority-3 {{ background: rgba(240, 113, 113, 0.2); color: #f07171; }}
        .progress-bar {{ width: 100px; height: 8px; background: #303c34; border-radius: 4px; overflow: hidden; }}
        .progress-fill {{ height: 100%; background: linear-gradient(180deg, #a4f3e5, #55d2be, #258f82); border-radius: 4px; }}
    </style>
</head>
<body>
    <h1>{safe_title}</h1>
    <p class="meta">Exported: {datetime.now(UTC).isoformat()} | Items: {len(queue.items)}</p>
    <table>
        <thead>
            <tr>
                <th>#</th>
                <th>URL</th>
                <th>Destination</th>
                <th>Status</th>
                <th>Progress</th>
                <th>Priority</th>
                <th>Category</th>
                <th>Created</th>
            </tr>
        </thead>
        <tbody>
"""

    for i, item in enumerate(queue.items, 1):
        status_class = {
            "Queued": "status-queued",
            "Running": "status-running",
            "Paused": "status-paused",
            "Complete": "status-complete",
            "Failed": "status-failed",
        }.get(item.state_label, "status-queued")

        priority_level = "1"
        if item.priority >= 50:
            priority_level = "3"
        elif item.priority >= 20:
            priority_level = "2"

        category = item.metadata.get("category", "General")
        safe_url = escape(item.url)
        safe_destination = escape(item.destination or "—")
        safe_state_label = escape(item.state_label)
        safe_category = escape(str(category))
        created = (
            datetime.fromtimestamp(item.created_at).strftime("%Y-%m-%d %H:%M")
            if item.created_at > 0
            else "—"
        )

        html += f"""            <tr>
                <td>{i}</td>
                <td class="url">{safe_url}</td>
                <td>{safe_destination}</td>
                <td><span class="status-badge {status_class}">{safe_state_label}</span></td>
                <td>
                    <div class="progress-bar">
                        <div class="progress-fill" style="width: {item.percent_complete}%"></div>
                    </div>
                    <span style="font-size: 0.75rem; color: #b1bcb5;">{item.percent_complete:.1f}%</span>
                </td>
                <td><span class="priority priority-{priority_level}">P{item.priority}</span></td>
                <td>{safe_category}</td>
                <td>{created}</td>
            </tr>
"""

    html += """        </tbody>
    </table>
</body>
</html>"""

    path.write_text(html, encoding="utf-8")
    logger.info("Exported queue to HTML: %s (%d items)", path, len(queue.items))
    return str(path)


def export_queue(queue: DownloadQueue, path: str | Path, format: str = "json") -> str:
    """Export queue to file in specified format (json, csv, html)."""
    format = format.lower()
    if format == "json":
        return export_queue_json(queue, path)
    elif format == "csv":
        return export_queue_csv(queue, path)
    elif format == "html":
        return export_queue_html(queue, path)
    else:
        raise ValueError(f"Unsupported export format: {format}")


def import_queue(queue: DownloadQueue, path: str | Path) -> int:
    """Import queue from file, auto-detecting format from extension."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".json":
        return import_queue_json(queue, path)
    elif suffix == ".csv":
        return import_queue_csv(queue, path)
    else:
        raise ValueError(f"Unsupported import format: {suffix}")


def main() -> int:
    """CLI entry point for importing/exporting queue files."""
    import argparse

    parser = argparse.ArgumentParser(description="Aurelia Download Manager Queue Import/Export")
    subparsers = parser.add_subparsers(dest="command", required=True)

    export_parser = subparsers.add_parser("export", help="Export queue to file")
    export_parser.add_argument("path", help="Output file path (.json, .csv, or .html)")
    export_parser.add_argument("--queue-path", default=None, help="Queue file to export")

    import_parser = subparsers.add_parser("import", help="Import queue from file")
    import_parser.add_argument("path", help="Input file path (.json or .csv)")
    import_parser.add_argument("--queue-path", default=None, help="Queue file to merge into")

    args = parser.parse_args()

    from .models import DownloadQueue

    queue = DownloadQueue.load_from_file(args.queue_path) if args.queue_path else DownloadQueue()

    if args.command == "export":
        result = export_queue(queue, args.path)
        print(f"Exported to: {result}")
    elif args.command == "import":
        count = import_queue(queue, args.path)
        print(f"Imported {count} items")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
