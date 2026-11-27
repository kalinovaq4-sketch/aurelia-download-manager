from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .categories import category_for_url, normalize_category
from .database import DownloadDatabase, normalize_download_url
from .filename import filename_from_url, sanitize_filename


@dataclass(frozen=True)
class DuplicateResult:
    is_duplicate: bool
    match_reason: str = ""
    existing_file_path: str = ""
    downloaded_date: str = ""
    file_size: int = 0


def category_target_path(
    output_dir: str | Path,
    filename: str,
    category: str = "",
    destination: str | Path | None = None,
) -> Path:
    """Resolve a file path without creating folders or choosing a collision suffix."""
    safe_name = sanitize_filename(filename)
    if destination:
        target = Path(destination).expanduser()
        if target.is_dir() or not target.suffix:
            if target.name == "Aurelia Download Manager":
                return (
                    target / normalize_category(category or category_for_url(safe_name)) / safe_name
                )
            if target.resolve() == Path(output_dir).expanduser().resolve():
                return (
                    target
                    / "Aurelia Download Manager"
                    / normalize_category(category or category_for_url(safe_name))
                    / safe_name
                )
            return target / safe_name
        return target
    resolved_category = normalize_category(category or category_for_url(safe_name))
    return (
        Path(output_dir).expanduser() / "Aurelia Download Manager" / resolved_category / safe_name
    )


def next_renamed_path(path: str | Path) -> Path:
    target = Path(path)
    for number in range(1, 10000):
        candidate = target.with_name(f"{target.stem} ({number}){target.suffix}")
        if not candidate.exists():
            return candidate
    raise RuntimeError("Could not find an unused filename for the duplicate download.")


def check_duplicate(
    url: str,
    *,
    filename: str = "",
    file_size: int = 0,
    output_dir: str | Path,
    database: DownloadDatabase,
    category: str = "",
    destination: str | Path | None = None,
) -> DuplicateResult:
    resolved_name = sanitize_filename(filename or filename_from_url(url))
    target = category_target_path(output_dir, resolved_name, category, destination)
    record = database.find_duplicate(url, resolved_name, max(0, int(file_size)))
    if record is not None:
        stored_size = record.get("file_size")
        existing_size = int(stored_size) if isinstance(stored_size, int | float) else 0
        reason = (
            "Exact URL match"
            if str(record.get("normalized_url")) == normalize_download_url(url)
            else "File already exists on disk"
        )
        return DuplicateResult(
            True,
            reason,
            str(record.get("file_path") or target),
            str(record.get("downloaded_at") or ""),
            existing_size,
        )

    if target.is_file():
        size = target.stat().st_size
        if size > 0:
            historical = database.find_by_path(target)
            return DuplicateResult(
                True,
                "File already exists on disk",
                str(target),
                str(historical.get("downloaded_at") or "") if historical else "",
                size,
            )
    return DuplicateResult(False)
