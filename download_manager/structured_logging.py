from __future__ import annotations

import contextvars
import json
import logging
import sys
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

# Context variable for correlation ID
correlation_id_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "correlation_id", default=""
)


@dataclass
class LogContext:
    """Structured log context with correlation tracking."""

    correlation_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    operation: str = ""
    component: str = ""
    user_id: str | None = None
    download_id: str | None = None
    url: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "correlation_id": self.correlation_id,
            "operation": self.operation,
            "component": self.component,
            "user_id": self.user_id,
            "download_id": self.download_id,
            "url": self.url,
            **self.metadata,
        }


class StructuredFormatter(logging.Formatter):
    """JSON formatter with correlation ID support."""

    def format(self, record: logging.LogRecord) -> str:
        log_data = {
            "timestamp": time.time(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "correlation_id": getattr(record, "correlation_id", correlation_id_var.get()),
        }

        # Add extra fields
        for key, value in record.__dict__.items():
            if key not in {
                "name",
                "msg",
                "args",
                "created",
                "filename",
                "funcName",
                "levelname",
                "levelno",
                "lineno",
                "module",
                "msecs",
                "message",
                "pathname",
                "process",
                "processName",
                "relativeCreated",
                "thread",
                "threadName",
                "exc_info",
                "exc_text",
                "stack_info",
                "correlation_id",
            }:
                log_data[key] = value

        if record.exc_info:
            log_data["exception"] = self.formatException(record.exc_info)

        return json.dumps(log_data, default=str)


class StructuredLogger:
    """Structured logger with correlation ID tracking."""

    def __init__(self, name: str):
        self._logger = logging.getLogger(name)
        self._context = LogContext()

    @property
    def context(self) -> LogContext:
        return self._context

    def bind(self, **kwargs: Any) -> StructuredLogger:
        """Create a new logger with additional context."""
        new_logger = StructuredLogger(self._logger.name)
        new_logger._context = LogContext(
            correlation_id=self._context.correlation_id,
            operation=self._context.operation,
            component=self._context.component,
            user_id=self._context.user_id,
            download_id=self._context.download_id,
            url=self._context.url,
            metadata={**self._context.metadata, **kwargs},
        )
        return new_logger

    def with_correlation(self, correlation_id: str) -> StructuredLogger:
        """Create logger with specific correlation ID."""
        new_logger = self.bind()
        new_logger._context.correlation_id = correlation_id
        return new_logger

    def with_operation(self, operation: str) -> StructuredLogger:
        """Create logger with operation context."""
        return self.bind(operation=operation)

    def with_download(self, download_id: str, url: str = "") -> StructuredLogger:
        """Create logger with download context."""
        return self.bind(download_id=download_id, url=url)

    def _log(self, level: int, event: str, **fields: Any) -> None:
        extra = {
            "correlation_id": self._context.correlation_id,
            **self._context.to_dict(),
            **fields,
        }
        self._logger.log(level, event, extra=extra)

    def debug(self, event: str, **fields: Any) -> None:
        self._log(logging.DEBUG, event, **fields)

    def info(self, event: str, **fields: Any) -> None:
        self._log(logging.INFO, event, **fields)

    def warning(self, event: str, **fields: Any) -> None:
        self._log(logging.WARNING, event, **fields)

    def error(self, event: str, **fields: Any) -> None:
        self._log(logging.ERROR, event, **fields)

    def exception(self, event: str, **fields: Any) -> None:
        self._log(logging.ERROR, event, **fields)

    # Convenience methods for common events
    def download_started(self, url: str, destination: str, workers: int):
        self.info("download.started", url=url, destination=destination, workers=workers)

    def download_progress(self, url: str, downloaded: int, total: int, speed: float):
        self.debug("download.progress", url=url, downloaded=downloaded, total=total, speed=speed)

    def download_completed(self, url: str, path: str, duration: float, size: int):
        self.info("download.completed", url=url, path=path, duration=duration, size=size)

    def download_failed(self, url: str, error: str, retryable: bool = False):
        self.warning("download.failed", url=url, error=error, retryable=retryable)

    def extraction_started(self, url: str, extractor: str):
        self.info("extraction.started", url=url, extractor=extractor)

    def extraction_completed(self, url: str, path: str, duration: float):
        self.info("extraction.completed", url=url, path=path, duration=duration)

    def extraction_failed(self, url: str, error: str, retryable: bool = False):
        self.warning("extraction.failed", url=url, error=error, retryable=retryable)

    def conversion_started(self, source: str, profile: str):
        self.info("conversion.started", source=source, profile=profile)

    def conversion_completed(self, source: str, target: str, profile: str, duration: float):
        self.info(
            "conversion.completed", source=source, target=target, profile=profile, duration=duration
        )

    def conversion_failed(self, source: str, profile: str, error: str):
        self.error("conversion.failed", source=source, profile=profile, error=error)

    def queue_item_added(self, item_id: str, url: str):
        self.info("queue.item_added", item_id=item_id, url=url)

    def queue_item_removed(self, item_id: str):
        self.info("queue.item_removed", item_id=item_id)

    def queue_started(self, count: int):
        self.info("queue.started", count=count)

    def queue_completed(self, succeeded: int, failed: int):
        self.info("queue.completed", succeeded=succeeded, failed=failed)

    def api_request(self, method: str, path: str, client_ip: str = ""):
        self.info("api.request", method=method, path=path, client_ip=client_ip)

    def api_response(self, method: str, path: str, status: int, duration_ms: float):
        self.info("api.response", method=method, path=path, status=status, duration_ms=duration_ms)


# Context manager for correlation ID
@contextmanager
def correlation_context(correlation_id: str = ""):
    """Set correlation ID for the current context."""
    cid = correlation_id or str(uuid.uuid4())[:8]
    token = correlation_id_var.set(cid)
    try:
        yield cid
    finally:
        correlation_id_var.reset(token)


def setup_logging(level: int = logging.INFO, json_output: bool = True) -> None:
    """Configure structured logging for the application."""
    root_logger = logging.getLogger()
    root_logger.setLevel(level)

    # Remove existing handlers
    for handler in root_logger.handlers[:]:
        root_logger.removeHandler(handler)

    handler = logging.StreamHandler(sys.stdout)
    if json_output:
        handler.setFormatter(StructuredFormatter())
    else:
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s | %(levelname)-8s | %(name)s | %(correlation_id)s | %(message)s"
            )
        )

    root_logger.addHandler(handler)

    # Set specific loggers
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    logging.getLogger("aiohttp").setLevel(logging.WARNING)
    logging.getLogger("yt_dlp").setLevel(logging.WARNING)


def get_logger(name: str) -> StructuredLogger:
    """Get a structured logger instance."""
    return StructuredLogger(name)
