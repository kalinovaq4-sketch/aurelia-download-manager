from __future__ import annotations

import os
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path

_USAGE_DB_LOCK = threading.RLock()


def usage_db_path() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Aurelia"
    else:
        base = Path.home() / ".download_manager"
    base.mkdir(parents=True, exist_ok=True)
    return base / "usage.sqlite3"


class UsageStore:
    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else usage_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._available = True
        try:
            self._initialize()
        except (OSError, sqlite3.Error):
            self._available = False

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path, timeout=30)
        connection.execute("PRAGMA busy_timeout=30000")
        return connection

    def _initialize(self) -> None:
        with _USAGE_DB_LOCK, closing(self._connect()) as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("PRAGMA synchronous=NORMAL")
            connection.execute(
                "CREATE TABLE IF NOT EXISTS usage_totals (key TEXT PRIMARY KEY, bytes INTEGER NOT NULL)"
            )
            connection.execute(
                "INSERT OR IGNORE INTO usage_totals(key, bytes) VALUES ('all_time', 0)"
            )
            connection.commit()

    @staticmethod
    def _today_key() -> str:
        return time.strftime("%Y-%m-%d", time.localtime())

    def add_downloaded(self, byte_count: int) -> None:
        if not self._available:
            return
        byte_count = max(0, int(byte_count))
        if byte_count == 0:
            return
        today = self._today_key()
        try:
            with _USAGE_DB_LOCK, closing(self._connect()) as connection:
                connection.execute(
                    "INSERT INTO usage_totals(key, bytes) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET bytes = bytes + excluded.bytes",
                    (today, byte_count),
                )
                connection.execute(
                    "INSERT INTO usage_totals(key, bytes) VALUES ('all_time', ?) "
                    "ON CONFLICT(key) DO UPDATE SET bytes = bytes + excluded.bytes",
                    (byte_count,),
                )
                connection.commit()
        except (OSError, sqlite3.Error):
            self._available = False

    def totals(self) -> tuple[int, int]:
        if not self._available:
            return (0, 0)
        today = self._today_key()
        try:
            with closing(self._connect()) as connection:
                today_row = connection.execute(
                    "SELECT bytes FROM usage_totals WHERE key = ?", (today,)
                ).fetchone()
                all_row = connection.execute(
                    "SELECT bytes FROM usage_totals WHERE key = 'all_time'"
                ).fetchone()
            return (
                int(today_row[0]) if today_row else 0,
                int(all_row[0]) if all_row else 0,
            )
        except (OSError, sqlite3.Error):
            self._available = False
            return (0, 0)
