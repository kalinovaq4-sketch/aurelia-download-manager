from __future__ import annotations

import json
import os
import sqlite3
import threading
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_TRACKING_PARAMETERS = {
    "dclid",
    "fbclid",
    "gclid",
    "igshid",
    "mc_cid",
    "mc_eid",
    "msclkid",
    "ref",
    "ref_src",
}
_LOCKS_GUARD = threading.Lock()
_DATABASE_LOCKS: dict[str, threading.RLock] = {}


def _lock_for(path: Path) -> threading.RLock:
    key = str(path.resolve())
    with _LOCKS_GUARD:
        return _DATABASE_LOCKS.setdefault(key, threading.RLock())


def normalize_download_url(url: str) -> str:
    """Normalize a URL while removing common, non-semantic tracking parameters."""
    parsed = urlsplit(url.strip())
    scheme = parsed.scheme.lower()
    hostname = (parsed.hostname or "").lower()
    if not hostname:
        return url.strip()
    try:
        port = parsed.port
    except ValueError:
        port = None
    if ":" in hostname and not hostname.startswith("["):
        hostname = f"[{hostname}]"
    default_port = (scheme == "http" and port == 80) or (scheme == "https" and port == 443)
    netloc = hostname if port is None or default_port else f"{hostname}:{port}"
    query = sorted(
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if key.lower() not in _TRACKING_PARAMETERS and not key.lower().startswith("utm_")
    )
    return urlunsplit((scheme, netloc, parsed.path, urlencode(query), ""))


def database_path() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Aurelia"
    else:
        base = Path.home() / ".download_manager"
    base.mkdir(parents=True, exist_ok=True)
    return base / "downloads.sqlite3"


class DownloadDatabase:
    """SQLite-backed download history and feature settings."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else database_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = _lock_for(self.db_path)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.db_path, timeout=30)
        connection.execute("PRAGMA busy_timeout=30000")
        connection.row_factory = sqlite3.Row
        # A worker may outlive a test window or an app directory that was
        # recreated after teardown. Reassert the schema on every connection
        # so a stale worker cannot receive an empty, table-less database.
        connection.execute(
            """CREATE TABLE IF NOT EXISTS downloads (
                id INTEGER PRIMARY KEY,
                normalized_url TEXT NOT NULL,
                url TEXT NOT NULL,
                filename TEXT NOT NULL,
                filename_key TEXT NOT NULL,
                file_path TEXT NOT NULL DEFAULT '',
                file_size INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL,
                downloaded_at TEXT,
                updated_at TEXT NOT NULL,
                UNIQUE(normalized_url, filename_key)
            )"""
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS downloads_filename_size "
            "ON downloads(filename_key, file_size)"
        )
        connection.execute(
            """CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )"""
        )
        connection.commit()
        return connection

    def _initialize(self) -> None:
        with self._lock, closing(self._connect()) as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("PRAGMA synchronous=NORMAL")
            connection.execute(
                """CREATE TABLE IF NOT EXISTS downloads (
                    id INTEGER PRIMARY KEY,
                    normalized_url TEXT NOT NULL,
                    url TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    filename_key TEXT NOT NULL,
                    file_path TEXT NOT NULL DEFAULT '',
                    file_size INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL,
                    downloaded_at TEXT,
                    updated_at TEXT NOT NULL,
                    UNIQUE(normalized_url, filename_key)
                )"""
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS downloads_filename_size "
                "ON downloads(filename_key, file_size)"
            )
            connection.execute(
                """CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )"""
            )
            connection.commit()

    def get_setting(self, key: str, default: object = None) -> object:
        with closing(self._connect()) as connection:
            row = connection.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        if row is None:
            return default
        try:
            return json.loads(row["value"])
        except (TypeError, json.JSONDecodeError):
            return default

    def set_setting(self, key: str, value: object) -> None:
        serialized = json.dumps(value, ensure_ascii=True)
        with self._lock, closing(self._connect()) as connection:
            connection.execute(
                "INSERT INTO settings(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, serialized),
            )
            connection.commit()

    def record_download(
        self,
        url: str,
        filename: str,
        file_path: str | Path,
        file_size: int,
        status: str,
    ) -> None:
        if status not in {"active", "in_progress", "downloading", "paused", "completed"}:
            raise ValueError("Unsupported download history status.")
        now = datetime.now(UTC).isoformat(timespec="microseconds")
        normalized = normalize_download_url(url)
        filename = Path(filename).name
        filename_key = filename.casefold()
        downloaded_at = now if status == "completed" else None
        with self._lock, closing(self._connect()) as connection:
            connection.execute(
                """INSERT INTO downloads(
                    normalized_url, url, filename, filename_key, file_path,
                    file_size, status, downloaded_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(normalized_url, filename_key) DO UPDATE SET
                    url = excluded.url,
                    filename = excluded.filename,
                    file_path = CASE WHEN excluded.file_path != '' THEN excluded.file_path
                                     ELSE downloads.file_path END,
                    file_size = CASE WHEN excluded.file_size > 0 THEN excluded.file_size
                                     ELSE downloads.file_size END,
                    status = excluded.status,
                    downloaded_at = CASE WHEN excluded.status = 'completed'
                                         THEN COALESCE(downloads.downloaded_at, excluded.downloaded_at)
                                         ELSE downloads.downloaded_at END,
                    updated_at = excluded.updated_at""",
                (
                    normalized,
                    url,
                    filename,
                    filename_key,
                    str(file_path),
                    max(0, int(file_size)),
                    status,
                    downloaded_at,
                    now,
                ),
            )
            connection.commit()

    def get_interrupted_downloads(self) -> list[dict[str, object]]:
        with self._lock, closing(self._connect()) as connection:
            rows = connection.execute(
                """SELECT * FROM downloads
                   WHERE status IN ('in_progress', 'downloading', 'active')
                   ORDER BY updated_at DESC"""
            ).fetchall()
        return [dict(row) for row in rows]

    def find_interrupted_downloads(self) -> list[dict[str, object]]:
        return self.get_interrupted_downloads()

    def get_incomplete_downloads(self) -> list[dict[str, object]]:
        return self.get_interrupted_downloads()

    def mark_download_status(self, normalized_url: str, status: str) -> bool:
        if status not in {"active", "in_progress", "downloading", "paused", "completed"}:
            return False
        normalized = normalize_download_url(normalized_url)
        with self._lock, closing(self._connect()) as connection:
            cursor = connection.execute(
                """UPDATE downloads SET status = ?, updated_at = ?
                   WHERE normalized_url = ?""",
                (status, datetime.now(UTC).isoformat(timespec="microseconds"), normalized),
            )
            connection.commit()
            return cursor.rowcount > 0

    def mark_interrupted_paused(self) -> int:
        with self._lock, closing(self._connect()) as connection:
            cursor = connection.execute(
                """UPDATE downloads SET status = 'paused', updated_at = ?
                   WHERE status IN ('in_progress', 'downloading', 'active')""",
                (datetime.now(UTC).isoformat(timespec="microseconds"),),
            )
            connection.commit()
            return int(cursor.rowcount)

    def mark_downloads_paused(self) -> int:
        return self.mark_interrupted_paused()

    def mark_download_paused(self, normalized_url: str) -> bool:
        normalized = normalize_download_url(normalized_url)
        with self._lock, closing(self._connect()) as connection:
            cursor = connection.execute(
                """UPDATE downloads SET status = 'paused', updated_at = ?
                   WHERE normalized_url = ? AND status IN ('in_progress', 'downloading', 'active')""",
                (datetime.now(UTC).isoformat(timespec="microseconds"), normalized),
            )
            connection.commit()
            return cursor.rowcount > 0

    def find_duplicate(
        self, url: str, filename: str, file_size: int = 0
    ) -> dict[str, object] | None:
        normalized = normalize_download_url(url)
        filename_key = Path(filename).name.casefold()
        with closing(self._connect()) as connection:
            exact = connection.execute(
                """SELECT * FROM downloads
                   WHERE normalized_url = ? AND status IN ('active', 'completed')
                   ORDER BY updated_at DESC LIMIT 1""",
                (normalized,),
            ).fetchone()
            if exact is not None:
                return dict(exact)
            if file_size <= 0:
                return None
            candidates = connection.execute(
                """SELECT * FROM downloads
                   WHERE filename_key = ? AND file_size > 0
                     AND status IN ('active', 'completed')
                   ORDER BY updated_at DESC""",
                (filename_key,),
            ).fetchall()
        for candidate in candidates:
            previous_size = int(candidate["file_size"])
            if abs(previous_size - file_size) / previous_size <= 0.01:
                return dict(candidate)
        return None

    def find_by_path(self, file_path: str | Path) -> dict[str, object] | None:
        with closing(self._connect()) as connection:
            row = connection.execute(
                """SELECT * FROM downloads WHERE file_path = ?
                   ORDER BY updated_at DESC LIMIT 1""",
                (str(file_path),),
            ).fetchone()
        return dict(row) if row is not None else None
