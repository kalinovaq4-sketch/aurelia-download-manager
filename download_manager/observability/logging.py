from __future__ import annotations

import logging
from pathlib import Path
from typing import Any


class StructuredLogger:
    def __init__(self, name: str):
        self._logger = logging.getLogger(name)

    def log_event(self, level: int, event: str, **fields: Any) -> None:
        extra = {"structured": True, "event": event, "fields": fields}
        self._logger.log(level, event, extra=extra)

    def debug(self, event: str, **fields: Any) -> None:
        self.log_event(logging.DEBUG, event, **fields)

    def info(self, event: str, **fields: Any) -> None:
        self.log_event(logging.INFO, event, **fields)

    def warning(self, event: str, **fields: Any) -> None:
        self.log_event(logging.WARNING, event, **fields)

    def error(self, event: str, **fields: Any) -> None:
        self.log_event(logging.ERROR, event, **fields)

    def exception(self, event: str, **fields: Any) -> None:
        self.log_event(logging.ERROR, event, **fields)

    def download_started(self, url: str, destination: Path, workers: int):
        self.info("download.started", url=url, destination=str(destination), workers=workers)

    def download_progress(self, url: str, downloaded: int, total: int, speed: float):
        self.debug("download.progress", url=url, downloaded=downloaded, total=total, speed=speed)

    def download_completed(self, url: str, path: Path, duration: float, size: int):
        self.info("download.completed", url=url, path=str(path), duration=duration, size=size)

    def download_failed(self, url: str, error: Exception, retryable: bool):
        self.warning(
            "download.failed",
            url=url,
            error=str(error),
            type=type(error).__name__,
            retryable=retryable,
        )

    def extraction_started(self, url: str, extractor: str):
        self.info("extraction.started", url=url, extractor=extractor)

    def extraction_completed(self, url: str, path: Path, duration: float):
        self.info("extraction.completed", url=url, path=str(path), duration=duration)

    def extraction_failed(self, url: str, error: Exception, retryable: bool):
        self.warning(
            "extraction.failed",
            url=url,
            error=str(error),
            type=type(error).__name__,
            retryable=retryable,
        )

    def conversion_started(self, source: Path, profile: str):
        self.info("conversion.started", source=str(source), profile=profile)

    def conversion_completed(self, source: Path, target: Path, profile: str, duration: float):
        self.info(
            "conversion.completed",
            source=str(source),
            target=str(target),
            profile=profile,
            duration=duration,
        )

    def conversion_failed(self, source: Path, profile: str, error: Exception):
        self.error("conversion.failed", source=str(source), profile=profile, error=str(error))

    def queue_item_added(self, item_id: str, url: str):
        self.info("queue.item_added", item_id=item_id, url=url)

    def queue_item_removed(self, item_id: str):
        self.info("queue.item_removed", item_id=item_id)

    def queue_started(self, count: int):
        self.info("queue.started", count=count)

    def queue_completed(self, succeeded: int, failed: int):
        self.info("queue.completed", succeeded=succeeded, failed=failed)
