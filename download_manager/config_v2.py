from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class NetworkSettings(BaseModel):
    timeout: int = Field(default=300, ge=5, le=600, description="Request timeout in seconds")
    chunk_size: int = Field(
        default=16 * 1024 * 1024,
        ge=64 * 1024,
        le=64 * 1024 * 1024,
        description="Download chunk size in bytes",
    )
    max_workers: int = Field(default=512, ge=1, le=1024, description="Maximum parallel workers")
    default_workers: int = Field(
        default=256, ge=1, le=512, description="Default parallel workers per download"
    )
    max_concurrent_downloads: int = Field(
        default=1024, ge=1, le=4096, description="Maximum concurrent file downloads"
    )
    user_agent: str = Field(
        default="AureliaDownloadManager/1.0", min_length=1, description="HTTP User-Agent header"
    )
    verify_ssl: bool = Field(default=True, description="Verify SSL certificates")
    follow_redirects: bool = Field(default=True, description="Follow HTTP redirects")
    max_redirects: int = Field(default=20, ge=0, le=100, description="Maximum redirect hops")
    proxy: str | None = Field(default=None, description="Proxy URL (http://host:port)")
    proxy_auth: str | None = Field(default=None, description="Proxy authentication (user:pass)")
    custom_headers: dict[str, str] = Field(default_factory=dict, description="Custom HTTP headers")
    rate_limit_domains: dict[str, int] = Field(
        default_factory=dict, description="Per-domain rate limits in bytes/sec"
    )

    @field_validator("proxy")
    @classmethod
    def validate_proxy(cls, v: str | None) -> str | None:
        if v and not (
            v.startswith("http://") or v.startswith("https://") or v.startswith("socks5://")
        ):
            raise ValueError("Proxy must start with http://, https://, or socks5://")
        return v


class YtDlpSettings(BaseModel):
    concurrent_fragments: int = Field(
        default=128, ge=1, le=256, description="Concurrent fragment downloads"
    )
    buffer_size: int = Field(
        default=16 * 1024 * 1024,
        ge=64 * 1024,
        le=64 * 1024 * 1024,
        description="Buffer size in bytes",
    )
    http_chunk_size: int = Field(
        default=200 * 1024 * 1024,
        ge=1024 * 1024,
        le=500 * 1024 * 1024,
        description="HTTP chunk size in bytes",
    )
    retries: int = Field(default=10, ge=0, le=50, description="Number of retry attempts")


class ConversionSettings(BaseModel):
    watermark_removal: bool = Field(default=False, description="Enable watermark removal")
    watermark_position: str = Field(
        default="bottom-right", pattern="^(top|bottom|center)-(left|right|center)$"
    )
    watermark_ratio: float = Field(
        default=0.20, ge=0.01, le=1.0, description="Watermark area ratio"
    )
    default_profile: str | None = Field(default=None, description="Default conversion profile")


class QueueSettings(BaseModel):
    duplicate_detection: bool = Field(default=True, description="Detect duplicate downloads")
    auto_start: bool = Field(default=False, description="Auto-start captured downloads")
    smart_queue: bool = Field(default=True, description="Enable smart queue prioritization")
    persistence_interval: float = Field(
        default=1.0, ge=0.1, le=60.0, description="Queue save interval in seconds"
    )


class UISettings(BaseModel):
    theme: str = Field(default="light", pattern="^(light|dark|system)$")
    language: str = Field(default="en", min_length=2, max_length=5)
    minimize_to_tray: bool = Field(default=True)
    close_to_tray: bool = Field(default=False)
    show_notifications: bool = Field(default=True)
    auto_open_folder: bool = Field(default=False)


class BandwidthWindow(BaseModel):
    start: str = Field(pattern=r"^([01]?[0-9]|2[0-3]):[0-5][0-9]$")
    end: str = Field(pattern=r"^([01]?[0-9]|2[0-3]):[0-5][0-9]$")
    limit_kibps: int = Field(ge=0, description="Limit in KiB/s")


class DownloadSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="DOWNLOAD_MANAGER_",
        env_nested_delimiter="__",
        case_sensitive=False,
        extra="ignore",
        env_file=".env",
        env_file_encoding="utf-8",
    )

    network: NetworkSettings = Field(default_factory=NetworkSettings)
    yt_dlp: YtDlpSettings = Field(default_factory=YtDlpSettings)
    conversion: ConversionSettings = Field(default_factory=ConversionSettings)
    queue: QueueSettings = Field(default_factory=QueueSettings)
    ui: UISettings = Field(default_factory=UISettings)
    output_directory: Path = Field(default=Path.home() / "Downloads")
    queue_path: Path = Field(default=Path.home() / ".download_manager" / "queue.json")
    cookie_jar_path: Path = Field(default=Path.home() / ".download_manager" / "cookies.sqlite")
    checksum_algorithm: str = Field(default="sha256", pattern="^(md5|sha1|sha256|sha512)$")
    webhook_url: str | None = Field(default=None)
    bandwidth_schedule: list[BandwidthWindow] = Field(default_factory=list)

    @model_validator(mode="after")
    def create_directories(self) -> DownloadSettings:
        self.output_directory.mkdir(parents=True, exist_ok=True)
        self.queue_path.parent.mkdir(parents=True, exist_ok=True)
        self.cookie_jar_path.parent.mkdir(parents=True, exist_ok=True)
        return self

    def to_legacy_config(self) -> LegacyConfig:
        """Convert to legacy config format for backward compatibility."""
        return LegacyConfig(
            timeout=self.network.timeout,
            chunk_size=self.network.chunk_size,
            max_workers=self.network.max_workers,
            workers=self.network.default_workers,
            user_agent=self.network.user_agent,
            verify_ssl=self.network.verify_ssl,
            follow_redirects=self.network.follow_redirects,
            max_redirects=self.network.max_redirects,
            proxy=self.network.proxy,
            proxy_auth=self.network.proxy_auth,
            custom_headers=self.network.custom_headers,
            rate_limit_domains=self.network.rate_limit_domains,
            yt_dlp_concurrent_fragments=self.yt_dlp.concurrent_fragments,
            yt_dlp_buffer_size=self.yt_dlp.buffer_size,
            yt_dlp_http_chunk_size=self.yt_dlp.http_chunk_size,
            yt_dlp_retries=self.yt_dlp.retries,
            watermark_removal=self.conversion.watermark_removal,
            watermark_position=self.conversion.watermark_position,
            watermark_ratio=self.conversion.watermark_ratio,
            duplicate_detection=self.queue.duplicate_detection,
            auto_start=self.queue.auto_start,
            smart_queue=self.queue.smart_queue,
            theme=self.ui.theme,
            language=self.ui.language,
            minimize_to_tray=self.ui.minimize_to_tray,
            close_to_tray=self.ui.close_to_tray,
            notifications=self.ui.show_notifications,
            auto_open_folder=self.ui.auto_open_folder,
            output_directory=self.output_directory,
            queue_path=self.queue_path,
            cookie_jar_path=self.cookie_jar_path,
            checksum_algorithm=self.checksum_algorithm,
            webhook_url=self.webhook_url,
            bandwidth_schedule=[
                {"start": w.start, "end": w.end, "limit_kibps": w.limit_kibps}
                for w in self.bandwidth_schedule
            ],
        )


class LegacyConfig:
    """Legacy config object for backward compatibility with existing code."""

    def __init__(self, **kwargs):
        for k, v in kwargs.items():
            setattr(self, k, v)


# Global settings instance
_settings: DownloadSettings | None = None


def get_settings() -> DownloadSettings:
    global _settings
    if _settings is None:
        _settings = DownloadSettings()
    return _settings


def reload_settings() -> DownloadSettings:
    global _settings
    _settings = DownloadSettings()
    return _settings
