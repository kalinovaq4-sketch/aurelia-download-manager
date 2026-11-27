from __future__ import annotations

import hashlib
import math
import os
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path

_CAPTURE_DB_LOCK = threading.RLock()


def capture_db_path() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Aurelia"
    else:
        base = Path.home() / ".download_manager"
    base.mkdir(parents=True, exist_ok=True)
    return base / "capture_registry.sqlite"


def parse_start_time(value: object) -> float:
    if isinstance(value, (int, float)):
        numeric = float(value)
        if numeric > 100_000_000_000:
            numeric /= 1000.0
        return numeric
    text = str(value or "").strip()
    if not text:
        return 0.0
    try:
        return float(text)
    except ValueError:
        try:
            from datetime import datetime

            normalized = text[:-1] + "+00:00" if text.endswith("Z") else text
            return datetime.fromisoformat(normalized).timestamp()
        except (TypeError, ValueError, OverflowError):
            return 0.0


class CaptureRegistry:
    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else capture_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path, timeout=30)
        connection.execute("PRAGMA busy_timeout=30000")
        return connection

    def _initialize(self) -> None:
        with _CAPTURE_DB_LOCK, closing(self._connect()) as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("PRAGMA synchronous=NORMAL")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS captured_events (
                    fingerprint TEXT PRIMARY KEY,
                    browser_download_id TEXT NOT NULL DEFAULT '',
                    url TEXT NOT NULL,
                    start_time TEXT NOT NULL DEFAULT '',
                    start_time_epoch REAL NOT NULL DEFAULT 0,
                    captured_at REAL NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS capture_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    enabled INTEGER NOT NULL DEFAULT 0,
                    capture_enabled_at REAL NOT NULL DEFAULT 0
                )
                """
            )
            connection.execute(
                "INSERT OR IGNORE INTO capture_state(id, enabled, capture_enabled_at) VALUES (1, 0, 0)"
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS eula_acceptance (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    accepted INTEGER NOT NULL DEFAULT 0,
                    accepted_at REAL NOT NULL DEFAULT 0,
                    eula_version TEXT NOT NULL DEFAULT '1.0'
                )
                """
            )
            connection.execute(
                "INSERT OR IGNORE INTO eula_acceptance(id, accepted, accepted_at, eula_version) VALUES (1, 0, 0, '1.0')"
            )
            connection.commit()

    @staticmethod
    def fingerprint(browser_download_id: object, url: str, start_time: object) -> str:
        raw = "\x1f".join((str(browser_download_id or ""), url, str(start_time or "")))
        return hashlib.sha256(raw.encode("utf-8", errors="replace")).hexdigest()

    def is_eula_accepted(self) -> bool:
        with closing(self._connect()) as connection:
            row = connection.execute("SELECT accepted FROM eula_acceptance WHERE id = 1").fetchone()
        return bool(row and row[0])

    def accept_eula(self, eula_version: str = "1.0") -> None:
        with _CAPTURE_DB_LOCK, closing(self._connect()) as connection:
            connection.execute(
                """
                UPDATE eula_acceptance
                SET accepted = 1, accepted_at = ?, eula_version = ?
                WHERE id = 1
                """,
                (time.time(), eula_version),
            )
            connection.commit()

    def set_capture_enabled(self, enabled: bool, capture_enabled_at: float | None = None) -> float:
        watermark = float(capture_enabled_at if capture_enabled_at is not None else time.time())
        if not enabled:
            watermark = 0.0
        elif not math.isfinite(watermark) or watermark <= 0:
            watermark = time.time()
        with _CAPTURE_DB_LOCK, closing(self._connect()) as connection:
            connection.execute(
                "UPDATE capture_state SET enabled = ?, capture_enabled_at = ? WHERE id = 1",
                (1 if enabled else 0, watermark),
            )
            connection.commit()
        return watermark

    def get_capture_state(self) -> tuple[bool, float]:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT enabled, capture_enabled_at FROM capture_state WHERE id = 1"
            ).fetchone()
        if row is None:
            return False, 0.0
        return bool(row[0]), float(row[1])

    def is_event_allowed(
        self,
        browser_download_id: object = "",
        start_time: object = "",
        state: object = "",
    ) -> bool:
        enabled, watermark = self.get_capture_state()
        if not enabled:
            return False
        if str(state).lower() not in {"", "in_progress", "0", "in-progress"}:
            return False
        start_epoch = parse_start_time(start_time)
        if (browser_download_id or state) and not start_epoch:
            return False
        return not (start_epoch and watermark and start_epoch <= watermark)

    def claim_event(
        self,
        url: str,
        browser_download_id: object = "",
        start_time: object = "",
        state: object = "",
    ) -> tuple[bool, str]:
        with _CAPTURE_DB_LOCK:
            enabled, watermark = self.get_capture_state()
            if not enabled:
                return False, "disabled"

            if str(state).lower() not in {"", "in_progress", "0", "in-progress"}:
                return False, "not_in_progress"

            start_epoch = parse_start_time(start_time)
            if (browser_download_id or state) and not start_epoch:
                return False, "invalid_start_time"
            if start_epoch and watermark and start_epoch <= watermark:
                return False, "before_watermark"

            fingerprint = self.fingerprint(browser_download_id, url, start_time)
            try:
                with closing(self._connect()) as connection:
                    connection.execute(
                        """
                        INSERT INTO captured_events(
                            fingerprint, browser_download_id, url, start_time,
                            start_time_epoch, captured_at
                        ) VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            fingerprint,
                            str(browser_download_id or ""),
                            url,
                            str(start_time or ""),
                            start_epoch,
                            time.time(),
                        ),
                    )
                    connection.commit()
                return True, fingerprint
            except sqlite3.IntegrityError:
                return False, fingerprint

    def has_fingerprint(self, fingerprint: str) -> bool:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT 1 FROM captured_events WHERE fingerprint = ?",
                (fingerprint,),
            ).fetchone()
        return row is not None
