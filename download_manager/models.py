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

import inspect
import json
import logging
import math
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast
from urllib.error import HTTPError, URLError

from .categories import normalize_category
from .config import ensure_queue_path
from .database import DownloadDatabase
from .duplicate_checker import category_target_path
from .filename import filename_from_url
from .url_validation import validate_url
from .usage_stats import UsageStore

logger = logging.getLogger(__name__)


def _classify_category(url: str) -> str:
    try:
        from .categories import category_for_url

        return normalize_category(category_for_url(url))
    except Exception:
        return "General"


PERSIST_INTERVAL_SECONDS = 1.0


def _coerce_int(value: object, default: int = 0) -> int:
    """Best-effort integer conversion for values read back from the queue file.

    Externally derived numbers can be persisted as floats or strings, so a plain
    ``int()`` raises; unparseable values fall back to ``default``.
    """
    if value is None or value == "":
        return default
    if isinstance(value, int | float):
        try:
            return int(value)
        except (OverflowError, ValueError):
            return default
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            try:
                return int(float(value))
            except ValueError:
                return default
    return default


@dataclass
class DownloadSegment:
    """Represents a contiguous byte-range segment within a download."""

    start: int
    end: int
    file_path: str | None = None


@dataclass
class DownloadStatus:
    """Tracks the live state of a single download item in the queue."""

    url: str
    destination: str = ""
    total_size: int = 0
    downloaded: int = 0
    percent_complete: float = 0.0
    speed: float = 0.0
    eta_seconds: float = 0.0
    is_complete: bool = False
    is_paused: bool = False
    is_running: bool = False
    error: str = ""
    priority: int = 0
    max_retries: int = 3
    retry_count: int = 0
    attempts: int = 0
    resume_offset: int = 0
    created_at: float = 0.0
    scheduled_at: float = 0.0
    metadata: dict[str, object] = field(default_factory=dict)
    media_format: str = ""
    #: Output profile applied automatically once the bytes land, e.g. ``mp3``.
    #: Empty means keep the downloaded file as-is. Set before the download
    #: starts so the whole job is download-then-convert with no second step.
    convert_profile: str = ""
    #: Audio bitrate choice for profiles that have one; ignored otherwise.
    convert_quality: str = ""
    #: ``pending`` -> ``running`` -> ``done`` / ``failed`` while converting.
    conversion_state: str = ""
    conversion_error: str = ""
    #: Set when the item arrived from somewhere that already means "fetch it",
    #: such as a browser capture or a dragged URL, so it starts without waiting
    #: for the Start button. Cleared once a run picks the item up.
    auto_start: bool = False
    category: str = ""
    cancel_event: threading.Event | None = field(default=None, repr=False, compare=False)
    #: Stable unique identifier for this download item.
    #: Used as a dictionary key instead of ``id()`` because CPython reuses
    #: object ids after garbage collection.
    uuid: str = field(default_factory=lambda: str(uuid.uuid4()))

    def ensure_cancel_event(self) -> threading.Event:
        """Return this item's cancel event, creating it on first use.

        The event lives on the item itself rather than in an ``id()``-keyed map:
        CPython reuses object ids after garbage collection, which could otherwise
        route a pause signal to an unrelated download.
        """
        if self.cancel_event is None:
            self.cancel_event = threading.Event()
        return self.cancel_event

    def to_dict(self) -> dict[str, object]:
        return {
            "url": self.url,
            "destination": self.destination,
            "total_size": self.total_size,
            "downloaded": self.downloaded,
            "percent_complete": self.percent_complete,
            "speed": self.speed,
            "eta_seconds": self.eta_seconds,
            "is_complete": self.is_complete,
            "is_paused": self.is_paused,
            "is_running": self.is_running,
            "error": self.error,
            "priority": self.priority,
            "max_retries": self.max_retries,
            "retry_count": self.retry_count,
            "attempts": self.attempts,
            "resume_offset": self.resume_offset,
            "created_at": self.created_at,
            "scheduled_at": self.scheduled_at,
            "metadata": self.metadata,
            "media_format": self.media_format,
            "convert_profile": self.convert_profile,
            "convert_quality": self.convert_quality,
            "conversion_state": self.conversion_state,
            "conversion_error": self.conversion_error,
            "auto_start": self.auto_start,
            "category": self.category,
            "uuid": self.uuid,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, object]) -> DownloadStatus:
        metadata_value = payload.get("metadata", {})
        metadata = (
            cast(dict[str, object], metadata_value) if isinstance(metadata_value, dict) else {}
        )
        category = normalize_category(
            str(payload.get("category") or _classify_category(str(payload.get("url", ""))))
        )
        convert_profile = str(payload.get("convert_profile", "") or "")
        convert_quality = str(payload.get("convert_quality", "") or "")
        if category == "Music" and not convert_profile:
            convert_profile = "mp3"
            convert_quality = convert_quality or "192k"
        return cls(
            url=str(payload.get("url", "")),
            destination=str(payload.get("destination", "")),
            total_size=_coerce_int(payload.get("total_size")),
            downloaded=_coerce_int(payload.get("downloaded")),
            percent_complete=float(str(payload.get("percent_complete", 0.0) or 0.0)),
            speed=float(str(payload.get("speed", 0.0) or 0.0)),
            eta_seconds=float(str(payload.get("eta_seconds", 0.0) or 0.0)),
            is_complete=bool(payload.get("is_complete", False)),
            is_paused=bool(payload.get("is_paused", False)),
            is_running=bool(payload.get("is_running", False)),
            error=str(payload.get("error", "") or ""),
            priority=_coerce_int(payload.get("priority")),
            max_retries=_coerce_int(payload.get("max_retries"), 3),
            retry_count=_coerce_int(payload.get("retry_count")),
            attempts=_coerce_int(payload.get("attempts")),
            resume_offset=_coerce_int(payload.get("resume_offset")),
            created_at=float(str(payload.get("created_at", time.time()) or time.time())),
            scheduled_at=float(str(payload.get("scheduled_at", 0.0) or 0.0)),
            metadata=metadata,
            media_format=str(payload.get("media_format", "") or ""),
            convert_profile=convert_profile,
            convert_quality=convert_quality,
            conversion_state=str(payload.get("conversion_state", "") or ""),
            conversion_error=str(payload.get("conversion_error", "") or ""),
            auto_start=bool(payload.get("auto_start", False)),
            category=category,
            uuid=str(payload.get("uuid", "")) or str(uuid.uuid4()),
        )

    @property
    def state_label(self) -> str:
        if self.error:
            return "Failed"
        if self.is_complete:
            return "Complete"
        if self.is_paused:
            return "Paused"
        if self.is_running:
            return "Running"
        if self.is_scheduled:
            return "Scheduled"
        return "Queued"

    @property
    def is_scheduled(self) -> bool:
        return self.scheduled_at > time.time() and not (
            self.error or self.is_complete or self.is_paused or self.is_running
        )


class DownloadQueue:
    """Manages a persistent queue of download items with priority ordering.

    Provides methods to add, pause, resume, queue, and execute downloads.
    State is persisted to a JSON file so the queue survives application restarts.
    """

    def __init__(
        self,
        storage_path: str | os.PathLike[str] | None = None,
        *,
        duplicate_detection: bool = True,
    ):
        self.storage_path = str(ensure_queue_path(storage_path))
        self.items: list[DownloadStatus] = []
        self._save_lock = threading.Lock()
        self.duplicate_detection = bool(duplicate_detection)
        self.database = DownloadDatabase(Path(self.storage_path).with_name("downloads.sqlite3"))

    def _apply_conversion(
        self, status: DownloadStatus, cancel_event: threading.Event
    ) -> str | None:
        """Convert the freshly downloaded file to the user's chosen target.

        Runs as the final step of the job rather than as a separate manual
        action, so picking a target at queue time is all the user has to do.

        A conversion failure must not fail the download: the bytes arrived, so
        the item is genuinely complete. The error is recorded on the item and
        the original file is kept.

        Returns the converted path, or None if conversion did not produce one.
        """
        from download_manager.audio_converter import convert_to_mp3
        from download_manager.converter import ConversionError, MediaConverter

        if status.convert_profile == "mp3":
            source = Path(status.destination)
            if not source.is_file():
                status.conversion_state = "failed"
                status.conversion_error = f"No file to convert at {source}"
                return None

            status.conversion_state = "running"
            status.conversion_error = ""
            status.metadata.pop("conversion_percent", None)
            self.save_to_file(self.storage_path)
            try:
                converted = convert_to_mp3(
                    source,
                    quality=status.convert_quality or "192k",
                    cancel_event=cancel_event,
                )
            except InterruptedError:
                status.conversion_state = "cancelled"
                return None
            except (RuntimeError, OSError) as exc:
                status.conversion_state = "failed"
                status.conversion_error = str(exc)
                return str(source)

            status.conversion_state = "done"
            status.metadata.pop("conversion_percent", None)
            status.destination = str(converted)
            status.total_size = converted.stat().st_size
            status.downloaded = converted.stat().st_size
            return str(converted)

        source = Path(status.destination)
        if not source.is_file():
            status.conversion_state = "failed"
            status.conversion_error = f"No file to convert at {source}"
            return None

        def on_progress(fraction: float) -> None:
            status.metadata["conversion_percent"] = round(fraction * 100)

        status.conversion_state = "running"
        status.conversion_error = ""
        self.save_to_file(self.storage_path)

        try:
            converted = MediaConverter().run(
                source,
                status.convert_profile,
                progress_callback=on_progress,
                cancel_event=cancel_event,
                overwrite=True,
                audio_bitrate=status.convert_quality or None,
            )
        except InterruptedError:
            status.conversion_state = "cancelled"
            status.metadata.pop("conversion_percent", None)
            return None
        except (ConversionError, OSError) as exc:
            status.conversion_state = "failed"
            status.conversion_error = str(exc)
            status.metadata.pop("conversion_percent", None)
            logger.warning("Conversion failed for %s: %s", status.url, exc)
            return None
        except Exception as exc:  # never let a conversion exception kill the job
            status.conversion_state = "failed"
            status.conversion_error = str(exc)
            status.metadata.pop("conversion_percent", None)
            logger.warning("Conversion failed for %s: %s", status.url, exc)
            return None

        status.conversion_state = "done"
        status.metadata.pop("conversion_percent", None)
        # The intermediate download is replaced by what the user actually asked
        # for. Leaving it behind would strand a full-size duplicate that the
        # queue no longer references and the UI gives no way to reclaim.
        if converted != source and source.exists():
            try:
                source.unlink()
            except OSError:
                logger.warning("Could not remove intermediate file %s", source)

        converted_size = converted.stat().st_size
        status.destination = str(converted)
        status.total_size = converted_size
        status.downloaded = converted_size
        return str(converted)

    def add_url(
        self,
        url: str,
        destination: str = "",
        priority: int = 0,
        max_retries: int = 3,
        media_format: str = "",
        scheduled_at: float = 0.0,
        convert_profile: str = "",
        convert_quality: str = "",
        auto_start: bool = False,
        category: str = "",
        metadata: dict[str, object] | None = None,
        allow_duplicate: bool = False,
    ) -> DownloadStatus:
        if not url:
            raise ValueError("A download URL is required.")
        if not math.isfinite(scheduled_at) or scheduled_at < 0:
            raise ValueError("Scheduled start time must be a finite, non-negative timestamp.")

        # Validated here rather than at transfer time: everything downstream --
        # the filename, the details panel, the row itself -- assumes an HTTP(S)
        # URL, and a rejected link has to be refused before it reaches any of them.
        # Every caller already handles this ValueError.
        try:
            url = validate_url(url)
        except ValueError as exc:
            raise ValueError(str(exc)) from exc

        resolved_category = (
            "Music"
            if convert_profile == "mp3"
            else normalize_category(category or _classify_category(url))
        )
        if resolved_category == "Music" and not convert_profile:
            convert_profile = "mp3"
            convert_quality = convert_quality or "192k"

        if self.duplicate_detection and not allow_duplicate:
            for item in self.items:
                if (
                    item.url.strip() == url
                    and item.media_format == media_format
                    and item.convert_profile == convert_profile
                    and item.convert_quality == convert_quality
                ):
                    return item

        status = DownloadStatus(
            url=url,
            destination=destination,
            priority=priority,
            max_retries=max_retries,
            created_at=time.time(),
            scheduled_at=scheduled_at,
            media_format=media_format,
            convert_profile=convert_profile,
            convert_quality=convert_quality,
            metadata=dict(metadata or {}),
            conversion_state="pending" if convert_profile else "",
            # A scheduled item waits for its own time, so asking for an immediate
            # start would only race the scheduler.
            auto_start=bool(auto_start) and not scheduled_at,
            category=resolved_category,
        )
        self.items.append(status)
        self.save_to_file(self.storage_path)
        return status

    def has_url(
        self,
        url: str,
        *,
        media_format: str | None = None,
        convert_profile: str | None = None,
        convert_quality: str | None = None,
    ) -> bool:
        candidate = url.strip()
        return any(
            item.url.strip() == candidate
            and (media_format is None or item.media_format == media_format)
            and (convert_profile is None or item.convert_profile == convert_profile)
            and (convert_quality is None or item.convert_quality == convert_quality)
            for item in self.items
        )

    def has_existing_file(self, url: str, output_dir: str | os.PathLike[str]) -> bool:
        """Return True if a file for *url* already exists on disk under *output_dir*.

        Used to avoid re-queueing a download whose target file is already
        present, even when the queue no longer tracks the original item.
        """
        try:
            validated = validate_url(url)
        except ValueError:
            return False
        filename = filename_from_url(validated)
        target = Path(output_dir) / filename
        return target.is_file() and target.stat().st_size > 0

    def ordered_items(self) -> list[DownloadStatus]:
        return sorted(self.items, key=lambda item: (-int(item.priority), float(item.created_at)))

    def ready_items(
        self, now: float | None = None, *, include_scheduled: bool = False
    ) -> list[DownloadStatus]:
        """Return runnable items without occupying workers for future schedules."""
        instant = time.time() if now is None else now
        return [
            item
            for item in self.ordered_items()
            if not item.is_paused
            and not item.is_complete
            and not item.is_running
            and (include_scheduled or item.scheduled_at <= instant)
        ]

    def due_scheduled_items(self, now: float | None = None) -> list[DownloadStatus]:
        """Return scheduled items whose start time has arrived."""
        instant = time.time() if now is None else now
        return [item for item in self.ready_items(now=instant) if 0 < item.scheduled_at <= instant]

    def auto_start_items(self, now: float | None = None) -> list[DownloadStatus]:
        """Return ready items that asked to be started without a Start click."""
        instant = time.time() if now is None else now
        return [item for item in self.ready_items(now=instant) if item.auto_start]

    def should_retry(self, item: DownloadStatus) -> bool:
        if not bool(item.error) or item.is_complete:
            return False
        if item.retry_count < item.max_retries:
            item.attempts = max(item.attempts, 1)
            return True
        return False

    def resume_incomplete_items(self) -> list[DownloadStatus]:
        resumed: list[DownloadStatus] = []
        for item in self.items:
            if not item.is_complete and (item.downloaded > 0 or item.resume_offset > 0):
                item.resume_offset = max(item.resume_offset, item.downloaded)
                item.is_paused = False
                item.error = ""
                resumed.append(item)
        self.save_to_file(self.storage_path)
        return resumed

    def clear(self) -> None:
        self.items.clear()
        self.save_to_file(self.storage_path)

    def clear_completed(self) -> None:
        """Remove every completed item from the queue."""
        self.items = [item for item in self.items if not item.is_complete]
        self.save_to_file(self.storage_path)

    def remove_failed(self) -> None:
        """Remove every failed item from the queue."""
        self.items = [item for item in self.items if not item.error]
        self.save_to_file(self.storage_path)

    def pause_all(self) -> None:
        for item in self.items:
            self.pause_item(item)
        self.save_to_file(self.storage_path)

    def resume_all(self) -> None:
        for item in self.items:
            self.resume_item(item)
        self.save_to_file(self.storage_path)

    def pause_item(self, status: DownloadStatus) -> None:
        """Pause a single item, signalling its worker thread to stop.

        Setting ``is_paused`` alone is not enough: the running download only
        stops when its cancel event is set.
        """
        status.is_paused = True
        if status.is_running:
            status.ensure_cancel_event().set()

    def resume_item(self, status: DownloadStatus) -> None:
        """Resume a single paused item and clear any pending cancel signal."""
        status.is_paused = False
        status.error = ""
        if status.cancel_event is not None:
            status.cancel_event.clear()
        self.save_to_file(self.storage_path)

    def remove_item(self, index: int) -> DownloadStatus | None:
        if 0 <= index < len(self.items):
            removed = self.items.pop(index)
            self.save_to_file(self.storage_path)
            return removed
        return None

    def remove_status(self, status: DownloadStatus) -> bool:
        if status not in self.items:
            return False
        self.items.remove(status)
        self.save_to_file(self.storage_path)
        return True

    def requeue_failed_items(self) -> list[DownloadStatus]:
        requeued: list[DownloadStatus] = []
        for item in self.items:
            if self.should_retry(item):
                item.retry_count += 1
                item.error = ""
                item.is_paused = False
                item.is_running = False
                requeued.append(item)
        self.save_to_file(self.storage_path)
        return requeued

    def retry_item(self, status: DownloadStatus) -> bool:
        """Re-arm one failed item so it can be started again.

        The progress panel offers a retry on a failed download, and a panel that
        can report an error but not act on it leaves the user with nothing to
        click. Returns False when the item is not failed or has used up its
        retries, so the caller can say so rather than silently doing nothing.
        """
        if status not in self.items or not self.should_retry(status):
            return False
        status.retry_count += 1
        status.error = ""
        status.is_paused = False
        status.is_running = False
        if status.cancel_event is not None:
            status.cancel_event.clear()
        self.save_to_file(self.storage_path)
        return True

    def save_to_file(self, path: str | os.PathLike[str] | None = None) -> str:
        """Persist the queue atomically and thread-safely.

        Worker threads and the GUI thread both persist progress, so the write is
        serialised and staged through a temporary file. Without this, concurrent
        writers could interleave and leave a truncated or unparsable queue.
        """
        resolved_path = Path(path) if path is not None else Path(self.storage_path)
        resolved_path.parent.mkdir(parents=True, exist_ok=True)
        with self._save_lock:
            payload = [item.to_dict() for item in self.items]
            temp_path = resolved_path.with_name(resolved_path.name + ".tmp")
            try:
                with temp_path.open("w", encoding="utf-8") as handle:
                    json.dump(payload, handle, indent=2)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temp_path, resolved_path)
            except OSError as exc:
                logger.warning("Could not persist queue to %s: %s", resolved_path, exc)
                temp_path.unlink(missing_ok=True)
        return str(resolved_path)

    @classmethod
    def load_from_file(cls, path: str | os.PathLike[str]) -> DownloadQueue:
        resolved_path = Path(path)
        queue = cls(storage_path=resolved_path)
        if not resolved_path.exists():
            return queue

        with resolved_path.open("r", encoding="utf-8") as handle:
            content = json.load(handle)

        queue.items = [DownloadStatus.from_dict(item) for item in content]
        for item in queue.items:
            item.auto_start = False
            if item.is_running:
                item.is_running = False
                item.is_paused = True
        return queue

    def start_all(
        self,
        manager: Any,
        output_dir: str | os.PathLike[str] | None = None,
        *,
        include_scheduled: bool = False,
    ) -> list[str]:
        """Execute all non-paused, non-complete downloads concurrently.

        Downloads are ordered by priority.  Each download runs in its own
        thread with progress callbacks updating the ``DownloadStatus`` in real
        time.  Results (file paths) are returned for successful downloads.
        """
        if not self.items:
            return []

        active_items = self.ready_items(include_scheduled=include_scheduled)
        if not active_items:
            return []
        return self._execute(manager, active_items, output_dir)

    def start_auto(
        self, manager: Any, output_dir: str | os.PathLike[str] | None = None
    ) -> list[str]:
        """Run only the items that were queued with ``auto_start`` set.

        This is what removes the extra click: a link captured from the browser
        or dropped onto the window starts as soon as it lands in the queue. The
        flag is cleared before the transfer so a later failure is never retried
        by the next capture.
        """
        active_items = self.auto_start_items()
        if not active_items:
            return []
        for item in active_items:
            item.auto_start = False
        self.save_to_file(self.storage_path)
        return self._execute(manager, active_items, output_dir)

    def start_item(
        self, manager: Any, status: DownloadStatus, output_dir: str | os.PathLike[str] | None = None
    ) -> list[str]:
        """Run exactly one item, ignoring the automatic-start bookkeeping.

        This backs an explicit request from the progress panel. Two things have
        to give way for it: the flag that stops repeated automatic runs must not
        swallow the user's own click, and the rest of the queue must not be
        dragged along by an item they did not ask for.
        """
        if status not in self.items or status.is_complete:
            return []
        status.auto_start = False
        status.is_paused = False
        self.save_to_file(self.storage_path)
        return self._execute(manager, [status], output_dir)

    def _execute_single(
        self,
        manager: Any,
        status: DownloadStatus,
        output_dir: str | os.PathLike[str] | None = None,
    ) -> str:
        """Run a single download item and return the result path."""
        active_items = [status]
        results = self._execute(manager, active_items, output_dir)
        return results[0] if results else ""

    def _execute(
        self,
        manager: Any,
        active_items: list[DownloadStatus],
        output_dir: str | os.PathLike[str] | None = None,
    ) -> list[str]:
        """Run *active_items* concurrently and return the finished file paths."""
        if not active_items:
            return []

        resolved_dir = (
            output_dir
            if output_dir is not None
            else getattr(manager, "output_dir", str(Path.cwd()))
        )

        def run_item(status: DownloadStatus) -> str:
            cancel_event = status.ensure_cancel_event()
            cancel_event.clear()
            status.attempts += 1
            status.is_running = True
            status.is_paused = False
            status.scheduled_at = 0.0
            status.destination = status.destination or str(resolved_dir)
            status.error = ""
            status.speed = 0.0
            status.eta_seconds = 0.0
            if status.downloaded == 0:
                status.downloaded = max(0, status.resume_offset)
            self.save_to_file(self.storage_path)

            history_filename = str(status.metadata.get("filename") or filename_from_url(status.url))
            history_target = category_target_path(
                str(resolved_dir),
                history_filename,
                status.category,
                destination=status.destination,
            )

            def record_history(state: str, path: str | Path, size: int) -> None:
                self.database.record_download(
                    status.url,
                    Path(path).name,
                    path,
                    size,
                    state,
                )

            record_history("active", history_target, status.total_size)

            last_sample_time = time.monotonic()
            last_sample_downloaded = status.downloaded
            last_usage_downloaded = status.downloaded
            last_persist_time = last_sample_time
            usage_store = UsageStore()

            # UI update throttling: batch progress signals to 200ms to prevent
            # GUI thread drag from 32 concurrent background workers.
            last_ui_update = 0.0
            UI_THROTTLE_SECONDS = 0.2

            def update_progress(downloaded: int, total_size: int) -> None:
                nonlocal \
                    last_sample_time, \
                    last_sample_downloaded, \
                    last_usage_downloaded, \
                    last_persist_time, \
                    last_ui_update
                now = time.monotonic()
                elapsed = now - last_sample_time
                if elapsed >= 0.2:
                    status.speed = max(0.0, (downloaded - last_sample_downloaded) / elapsed)
                    last_sample_time = now
                    last_sample_downloaded = downloaded
                usage_delta = max(0, downloaded - last_usage_downloaded)
                if usage_delta:
                    usage_store.add_downloaded(usage_delta)
                    last_usage_downloaded = downloaded
                status.downloaded = downloaded
                status.resume_offset = max(status.resume_offset, downloaded)
                status.total_size = total_size or downloaded
                if total_size and total_size > 0:
                    status.percent_complete = min(100.0, (downloaded / total_size) * 100.0)
                elif downloaded > 0:
                    status.percent_complete = 100.0
                status.eta_seconds = (
                    0.0
                    if total_size <= 0
                    else max(0.0, (float(total_size) - float(downloaded)) / max(status.speed, 0.01))
                )
                # Throttle UI-visible updates to 200ms to prevent GUI thread saturation
                if now - last_ui_update >= UI_THROTTLE_SECONDS:
                    last_ui_update = now
                    # The status object is observed by the UI; updating it here
                    # at a controlled rate keeps the PySide6 interface responsive.
                    pass
                # Persist on a timer: this callback fires per chunk, and with
                # many concurrent workers an unconditional write saturates the disk.
                if now - last_persist_time >= PERSIST_INTERVAL_SECONDS:
                    last_persist_time = now
                    self.save_to_file(self.storage_path)

            try:
                download_kwargs: dict[str, object] = {
                    "workers": worker_limit,
                    "progress_callback": update_progress,
                    "cancel_event": cancel_event,
                    "destination": status.destination,
                }
                # Only forwarded when chosen, so managers that predate explicit
                # format selection keep working unchanged.
                if status.media_format:
                    download_kwargs["media_format"] = status.media_format
                if status.convert_profile:
                    download_kwargs["convert_profile"] = status.convert_profile
                if status.convert_quality:
                    download_kwargs["convert_quality"] = status.convert_quality
                request_headers = status.metadata.get("request_headers")
                if isinstance(request_headers, dict):
                    download_kwargs["request_headers"] = {
                        str(name).lower(): str(value)
                        for name, value in request_headers.items()
                        if str(name).lower() in {"referer", "origin", "user-agent"}
                        and isinstance(value, str)
                    }
                try:
                    download_parameters = inspect.signature(manager.download).parameters
                except (TypeError, ValueError):
                    download_parameters = {}  # type: ignore[assignment]
                if "apply_profile" in download_parameters:
                    download_kwargs["apply_profile"] = False
                result = manager.download(status.url, **download_kwargs)
                status.destination = result
                final_size = max(0, os.path.getsize(result))
                status.downloaded = final_size
                status.total_size = final_size if final_size > 0 else status.total_size
                status.percent_complete = 100.0
                status.is_complete = False
                status.is_running = True
                status.is_paused = False
                status.error = ""
                status.resume_offset = 0
                status.retry_count = 0
                converted: str | None = None
                if status.convert_profile:
                    converted = self._apply_conversion(status, cancel_event)
                    if converted:
                        result = converted
                if status.conversion_state == "cancelled":
                    status.is_complete = False
                    status.is_running = False
                    status.is_paused = True
                else:
                    status.is_complete = True
                    status.is_running = False
                    status.is_paused = False
                    record_history(
                        "completed",
                        result,
                        max(0, os.path.getsize(result)),
                    )
                self.save_to_file(self.storage_path)
                return str(result)
            except (InterruptedError, HTTPError, URLError, OSError, TimeoutError) as exc:
                was_cancelled = cancel_event.is_set() or status.is_paused
                if not was_cancelled:
                    logger.warning(
                        "Download failed for %s (attempt %d): %s",
                        status.url,
                        status.attempts,
                        exc,
                    )
                status.error = "" if was_cancelled else str(exc)
                status.is_complete = False
                status.is_running = False
                status.resume_offset = max(status.resume_offset, status.downloaded)
                record_history("active", history_target, status.downloaded)
                if was_cancelled:
                    status.is_paused = True
                else:
                    status.retry_count += 1
                    if status.retry_count >= status.max_retries:
                        status.is_paused = True
                    else:
                        status.is_paused = False
                self.save_to_file(self.storage_path)
                return ""
            except RuntimeError as exc:
                was_cancelled = cancel_event.is_set() or status.is_paused
                if not was_cancelled:
                    logger.warning(
                        "Download failed for %s (attempt %d): %s",
                        status.url,
                        status.attempts,
                        exc,
                    )
                status.error = "" if was_cancelled else str(exc)
                status.is_complete = False
                status.is_running = False
                record_history("active", history_target, status.downloaded)
                if was_cancelled:
                    status.is_paused = True
                else:
                    status.retry_count += 1
                    if status.retry_count >= status.max_retries:
                        status.is_paused = True
                    else:
                        status.is_paused = False
                self.save_to_file(self.storage_path)
                return ""
            except Exception as exc:
                was_cancelled = cancel_event.is_set() or status.is_paused
                if not was_cancelled:
                    logger.error(
                        "Unexpected error downloading %s (attempt %d): %s",
                        status.url,
                        status.attempts,
                        exc,
                        exc_info=True,
                    )
                status.error = "" if was_cancelled else f"{type(exc).__name__}: {exc}"
                status.is_complete = False
                status.is_running = False
                record_history("active", history_target, status.downloaded)
                if was_cancelled:
                    status.is_paused = True
                else:
                    status.retry_count += 1
                    if status.retry_count >= status.max_retries:
                        status.is_paused = True
                    else:
                        status.is_paused = False
                self.save_to_file(self.storage_path)
                return ""

        worker_limit = max(1, int(getattr(manager, "workers", 4)))
        concurrent_downloads = max(1, int(getattr(manager, "max_concurrent_downloads", 16)))
        logger.info(
            "Starting %d downloads with %d concurrent files (each using up to %d segment workers)",
            len(active_items),
            concurrent_downloads,
            worker_limit,
        )
        with ThreadPoolExecutor(
            max_workers=min(len(active_items), concurrent_downloads)
        ) as executor:
            results = list(executor.map(lambda item: run_item(item), active_items))

        for item in active_items:
            if not item.is_paused:
                item.is_running = False
        self.save_to_file(self.storage_path)
        logger.info("Download batch complete: %d succeeded", sum(1 for r in results if r))
        return [result for result in results if result]
