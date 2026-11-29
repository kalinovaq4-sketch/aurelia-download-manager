from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class NetworkConfig:
    timeout: int = 300
    chunk_size: int = 16 * 1024 * 1024
    max_workers: int = 512
    default_workers: int = 256
    max_concurrent_downloads: int = 1024
    user_agent: str = "AureliaDownloadManager/1.0"
    verify_ssl: bool = True
    follow_redirects: bool = True
    max_redirects: int = 20
    proxy: str | None = None
    proxy_auth: str | None = None
    custom_headers: dict[str, str] = field(default_factory=dict)
    rate_limit_domains: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class YtDlpConfig:
    concurrent_fragments: int = 128
    buffer_size: int = 16 * 1024 * 1024
    http_chunk_size: int = 200 * 1024 * 1024
    retries: int = 10


@dataclass(frozen=True)
class ConversionConfig:
    watermark_removal: bool = False
    watermark_position: str = "bottom-right"
    watermark_ratio: float = 0.20
    default_profile: str | None = None


@dataclass(frozen=True)
class QueueConfig:
    duplicate_detection: bool = True
    auto_start: bool = False
    smart_queue: bool = True
    persistence_interval: float = 1.0


@dataclass(frozen=True)
class UIConfig:
    theme: str = "light"
    language: str = "en"
    minimize_to_tray: bool = True
    close_to_tray: bool = False
    show_notifications: bool = True
    auto_open_folder: bool = False


@dataclass(frozen=True)
class BandwidthWindow:
    start: str
    end: str
    limit_kibps: int


@dataclass(frozen=True)
class DownloadConfig:
    network: NetworkConfig = field(default_factory=NetworkConfig)
    yt_dlp: YtDlpConfig = field(default_factory=YtDlpConfig)
    conversion: ConversionConfig = field(default_factory=ConversionConfig)
    queue: QueueConfig = field(default_factory=QueueConfig)
    ui: UIConfig = field(default_factory=UIConfig)
    output_directory: Path = Path.home() / "Downloads"
    queue_path: Path = Path.home() / ".download_manager" / "queue.json"
    cookie_jar_path: Path = Path.home() / ".download_manager" / "cookies.sqlite"
    checksum_algorithm: str = "sha256"
    webhook_url: str | None = None
    bandwidth_schedule: list[BandwidthWindow] = field(default_factory=list)
