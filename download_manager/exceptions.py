from __future__ import annotations

from pathlib import Path


class AureliaError(Exception):
    """Base exception for all Aurelia errors."""

    def __init__(self, message: str, *, cause: Exception | None = None):
        super().__init__(message)
        self.cause = cause


class DownloadError(AureliaError):
    """Download-specific errors."""

    def __init__(
        self,
        message: str,
        url: str,
        *,
        cause: Exception | None = None,
        retryable: bool = False,
    ):
        super().__init__(message, cause=cause)
        self.url = url
        self.retryable = retryable


class NetworkError(DownloadError):
    """Network-level failures (DNS, timeout, connection reset)."""


class HTTPError(DownloadError):
    """HTTP protocol errors with status code."""

    def __init__(
        self,
        message: str,
        url: str,
        status_code: int,
        *,
        cause: Exception | None = None,
    ):
        super().__init__(
            message,
            url,
            cause=cause,
            retryable=status_code in {408, 425, 429, 500, 502, 503, 504},
        )
        self.status_code = status_code


class ValidationError(AureliaError):
    """Input validation failures."""


class ConversionError(AureliaError):
    """Media conversion failures."""

    def __init__(
        self,
        message: str,
        source: Path | None = None,
        profile: str | None = None,
        *,
        cause: Exception | None = None,
    ):
        super().__init__(message, cause=cause)
        self.source = source
        self.profile = profile


class ExtractionError(AureliaError):
    """Media extraction (yt-dlp) failures."""

    def __init__(
        self,
        message: str,
        url: str,
        extractor: str,
        *,
        cause: Exception | None = None,
        retryable: bool = False,
    ):
        super().__init__(message, cause=cause)
        self.url = url
        self.extractor = extractor
        self.retryable = retryable


class ConfigurationError(AureliaError):
    """Configuration problems."""


class SecurityError(AureliaError):
    """Security-related failures."""


class CancelledError(AureliaError):
    """Operation cancelled by user."""


class QueueError(AureliaError):
    """Queue operation failures."""


class SchedulerError(AureliaError):
    """Scheduler-related failures."""


class WatermarkError(AureliaError):
    """Watermark processing failures."""
