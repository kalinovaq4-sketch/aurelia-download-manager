from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable

from .core.cancel_token import CancelToken


@dataclass(frozen=True)
class DownloadResult:
    path: Path
    size: int
    url: str
    metadata: dict | None = None


@dataclass(frozen=True)
class FormatChoice:
    format_id: str
    label: str
    ext: str
    height: int | None
    vcodec: str
    acodec: str
    has_video: bool
    filesize: int
    size_is_approximate: bool
    selector: str
    compatible: bool


@dataclass(frozen=True)
class FormatProbeResult:
    title: str
    duration: float
    thumbnail: str
    extractor: str
    formats: list[FormatChoice]


@runtime_checkable
class HttpDownloaderProtocol(Protocol):
    async def download(
        self,
        url: str,
        destination: Path,
        progress: Callable[[int, int], None] | None = None,
        cancel: CancelToken | None = None,
        resume_from: int = 0,
        request_headers: dict[str, str] | None = None,
    ) -> DownloadResult: ...


@runtime_checkable
class MediaExtractorProtocol(Protocol):
    async def extract(
        self,
        url: str,
        destination: Path,
        format_selector: str | None = None,
        progress: Callable[[int, int], None] | None = None,
        cancel: CancelToken | None = None,
        convert_profile: str | None = None,
        convert_quality: str | None = None,
        request_headers: dict[str, str] | None = None,
    ) -> DownloadResult: ...

    async def probe_formats(self, url: str) -> FormatProbeResult: ...


@runtime_checkable
class ManifestDownloaderProtocol(Protocol):
    async def download(
        self,
        url: str,
        destination: Path,
        progress: Callable[[int, int], None] | None = None,
        cancel: CancelToken | None = None,
        audio_only: bool = False,
        audio_quality: str = "192k",
        request_headers: dict[str, str] | None = None,
    ) -> DownloadResult: ...


@runtime_checkable
class FormatProberProtocol(Protocol):
    async def probe(self, url: str) -> FormatProbeResult: ...


@runtime_checkable
class ConverterProtocol(Protocol):
    async def convert(
        self,
        source: Path,
        profile: str,
        progress: Callable[[float], None] | None = None,
        cancel: CancelToken | None = None,
        audio_bitrate: str | None = None,
    ) -> Path: ...

    def is_available(self) -> bool: ...

    def suggest_profiles(self, source: Path) -> list[str]: ...


@runtime_checkable
class WatermarkServiceProtocol(Protocol):
    def should_process(self, file_path: Path) -> bool: ...

    def remove_watermark(self, file_path: Path) -> Path: ...


@runtime_checkable
class QueueStorageProtocol(Protocol):
    async def save(self, items: list) -> None: ...

    async def load(self) -> list: ...


@runtime_checkable
class SchedulerProtocol(Protocol):
    def is_in_window(self) -> bool: ...

    def get_next_window(self) -> tuple[str, str] | None: ...
