from __future__ import annotations

import contextlib
import os
from pathlib import Path
from typing import Any

from .config_models import (
    BandwidthWindow,
    ConversionConfig,
    DownloadConfig,
    NetworkConfig,
    QueueConfig,
    UIConfig,
    YtDlpConfig,
)


class ConfigLoader:
    @staticmethod
    def from_env() -> DownloadConfig:
        return DownloadConfig(
            network=NetworkConfig(
                timeout=int(os.getenv("DOWNLOAD_MANAGER_TIMEOUT", "300")),
                chunk_size=int(os.getenv("DOWNLOAD_MANAGER_CHUNK_SIZE", str(16 * 1024 * 1024))),
                max_workers=int(os.getenv("DOWNLOAD_MANAGER_MAX_WORKERS", "512")),
                default_workers=int(os.getenv("DOWNLOAD_MANAGER_WORKERS", "256")),
                max_concurrent_downloads=int(
                    os.getenv("DOWNLOAD_MANAGER_MAX_CONCURRENT_DOWNLOADS", "1024")
                ),
                user_agent=os.getenv("DOWNLOAD_MANAGER_USER_AGENT", "AureliaDownloadManager/1.0"),
                verify_ssl=os.getenv("DOWNLOAD_MANAGER_VERIFY_SSL", "1") == "1",
                follow_redirects=os.getenv("DOWNLOAD_MANAGER_FOLLOW_REDIRECTS", "1") == "1",
                max_redirects=int(os.getenv("DOWNLOAD_MANAGER_MAX_REDIRECTS", "20")),
                proxy=os.getenv("DOWNLOAD_MANAGER_PROXY") or None,
                proxy_auth=os.getenv("DOWNLOAD_MANAGER_PROXY_AUTH") or None,
                custom_headers=ConfigLoader._parse_custom_headers(
                    os.getenv("DOWNLOAD_MANAGER_CUSTOM_HEADERS", "")
                ),
                rate_limit_domains=ConfigLoader._parse_rate_limit_domains(
                    os.getenv("DOWNLOAD_MANAGER_RATE_LIMIT_DOMAINS", "")
                ),
            ),
            yt_dlp=YtDlpConfig(
                concurrent_fragments=int(
                    os.getenv("DOWNLOAD_MANAGER_YTDLP_CONCURRENT_FRAGMENTS", "128")
                ),
                buffer_size=int(
                    os.getenv("DOWNLOAD_MANAGER_YTDLP_BUFFER_SIZE", str(16 * 1024 * 1024))
                ),
                http_chunk_size=int(
                    os.getenv("DOWNLOAD_MANAGER_YTDLP_HTTP_CHUNK_SIZE", str(200 * 1024 * 1024))
                ),
                retries=int(os.getenv("DOWNLOAD_MANAGER_YTDLP_RETRIES", "10")),
            ),
            conversion=ConversionConfig(
                watermark_removal=os.getenv("DOWNLOAD_MANAGER_WATERMARK_REMOVAL", "0") == "1",
                watermark_position=os.getenv("DOWNLOAD_MANAGER_WATERMARK_POSITION", "bottom-right"),
                watermark_ratio=float(os.getenv("DOWNLOAD_MANAGER_WATERMARK_RATIO", "0.20")),
                default_profile=os.getenv("DOWNLOAD_MANAGER_DEFAULT_PROFILE") or None,
            ),
            queue=QueueConfig(
                duplicate_detection=os.getenv("DOWNLOAD_MANAGER_DUPLICATE_DETECTION", "1") == "1",
                auto_start=os.getenv("DOWNLOAD_MANAGER_AUTO_START", "0") == "1",
                smart_queue=os.getenv("DOWNLOAD_MANAGER_SMART_QUEUE", "1") == "1",
                persistence_interval=1.0,
            ),
            ui=UIConfig(
                theme=os.getenv("DOWNLOAD_MANAGER_THEME", "light"),
                language=os.getenv("DOWNLOAD_MANAGER_LANGUAGE", "en"),
                minimize_to_tray=os.getenv("DOWNLOAD_MANAGER_MINIMIZE_TO_TRAY", "1") == "1",
                close_to_tray=os.getenv("DOWNLOAD_MANAGER_CLOSE_TO_TRAY", "0") == "1",
                show_notifications=os.getenv("DOWNLOAD_MANAGER_NOTIFICATIONS", "1") == "1",
                auto_open_folder=os.getenv("DOWNLOAD_MANAGER_AUTO_OPEN", "0") == "1",
            ),
            output_directory=Path(
                os.getenv("DOWNLOAD_MANAGER_DIR", str(Path.home() / "Downloads"))
            ),
            queue_path=Path(
                os.getenv(
                    "DOWNLOAD_MANAGER_QUEUE_PATH",
                    str(Path.home() / ".download_manager" / "queue.json"),
                )
            ),
            cookie_jar_path=Path(
                os.getenv(
                    "DOWNLOAD_MANAGER_COOKIE_JAR",
                    str(Path.home() / ".download_manager" / "cookies.sqlite"),
                )
            ),
            checksum_algorithm=os.getenv("DOWNLOAD_MANAGER_CHECKSUM", "sha256"),
            webhook_url=os.getenv("DOWNLOAD_MANAGER_WEBHOOK") or None,
            bandwidth_schedule=ConfigLoader._parse_bandwidth_schedule(
                os.getenv("DOWNLOAD_MANAGER_BANDWIDTH_SCHEDULE", "")
            ),
        )

    @staticmethod
    def _parse_custom_headers(headers_str: str) -> dict[str, str]:
        result: dict[str, str] = {}
        if not headers_str:
            return result
        for part in headers_str.split(";"):
            part = part.strip()
            if ":" in part:
                key, value = part.split(":", 1)
                result[key.strip()] = value.strip()
        return result

    @staticmethod
    def _parse_rate_limit_domains(rate_str: str) -> dict[str, int]:
        result: dict[str, int] = {}
        if not rate_str:
            return result
        for part in rate_str.split(","):
            part = part.strip()
            if ":" in part:
                domain, limit = part.split(":", 1)
                with contextlib.suppress(ValueError):
                    result[domain.strip().lower()] = max(0, int(limit.strip()))
        return result

    @staticmethod
    def _parse_bandwidth_schedule(schedule_str: str) -> list[BandwidthWindow]:
        result: list[BandwidthWindow] = []
        if not schedule_str:
            return result
        for part in schedule_str.split(";"):
            part = part.strip()
            if not part:
                continue
            try:
                time_range, limit = part.split("=", 1)
                start_str, end_str = time_range.split("-")
                result.append(
                    BandwidthWindow(
                        start=start_str.strip(),
                        end=end_str.strip(),
                        limit_kibps=max(0, int(limit.strip()) * 1024),
                    )
                )
            except (ValueError, IndexError):
                pass
        return result

    @staticmethod
    def from_file(path: Path) -> DownloadConfig:
        import json

        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        return ConfigLoader._from_dict(data)

    @staticmethod
    def _from_dict(data: dict[str, Any]) -> DownloadConfig:
        def parse_network(d: dict) -> NetworkConfig:
            return NetworkConfig(
                timeout=d.get("timeout", 300),
                chunk_size=d.get("chunk_size", 16 * 1024 * 1024),
                max_workers=d.get("max_workers", 512),
                default_workers=d.get("default_workers", 256),
                max_concurrent_downloads=d.get("max_concurrent_downloads", 64),
                user_agent=d.get("user_agent", "AureliaDownloadManager/1.0"),
                verify_ssl=d.get("verify_ssl", True),
                follow_redirects=d.get("follow_redirects", True),
                max_redirects=d.get("max_redirects", 20),
                proxy=d.get("proxy"),
                proxy_auth=d.get("proxy_auth"),
                custom_headers=d.get("custom_headers", {}),
                rate_limit_domains=d.get("rate_limit_domains", {}),
            )

        def parse_yt_dlp(d: dict) -> YtDlpConfig:
            return YtDlpConfig(
                concurrent_fragments=d.get("concurrent_fragments", 128),
                buffer_size=d.get("buffer_size", 16 * 1024 * 1024),
                http_chunk_size=d.get("http_chunk_size", 200 * 1024 * 1024),
                retries=d.get("retries", 10),
            )

        def parse_conversion(d: dict) -> ConversionConfig:
            return ConversionConfig(
                watermark_removal=d.get("watermark_removal", False),
                watermark_position=d.get("watermark_position", "bottom-right"),
                watermark_ratio=d.get("watermark_ratio", 0.20),
                default_profile=d.get("default_profile"),
            )

        def parse_queue(d: dict) -> QueueConfig:
            return QueueConfig(
                duplicate_detection=d.get("duplicate_detection", True),
                auto_start=d.get("auto_start", False),
                smart_queue=d.get("smart_queue", True),
                persistence_interval=d.get("persistence_interval", 1.0),
            )

        def parse_ui(d: dict) -> UIConfig:
            return UIConfig(
                theme=d.get("theme", "light"),
                language=d.get("language", "en"),
                minimize_to_tray=d.get("minimize_to_tray", True),
                close_to_tray=d.get("close_to_tray", False),
                show_notifications=d.get("show_notifications", True),
                auto_open_folder=d.get("auto_open_folder", False),
            )

        return DownloadConfig(
            network=parse_network(data.get("network", {})),
            yt_dlp=parse_yt_dlp(data.get("yt_dlp", {})),
            conversion=parse_conversion(data.get("conversion", {})),
            queue=parse_queue(data.get("queue", {})),
            ui=parse_ui(data.get("ui", {})),
            output_directory=Path(data.get("output_directory", str(Path.home() / "Downloads"))),
            queue_path=Path(
                data.get("queue_path", str(Path.home() / ".download_manager" / "queue.json"))
            ),
            cookie_jar_path=Path(
                data.get(
                    "cookie_jar_path", str(Path.home() / ".download_manager" / "cookies.sqlite")
                )
            ),
            checksum_algorithm=data.get("checksum_algorithm", "sha256"),
            webhook_url=data.get("webhook_url"),
            bandwidth_schedule=[BandwidthWindow(**w) for w in data.get("bandwidth_schedule", [])],
        )

    @staticmethod
    def merge(*configs: DownloadConfig) -> DownloadConfig:
        if not configs:
            return ConfigLoader.from_env()
        base = configs[0]
        for cfg in configs[1:]:
            base = DownloadConfig(
                network=ConfigLoader._merge_network(base.network, cfg.network),
                yt_dlp=ConfigLoader._merge_yt_dlp(base.yt_dlp, cfg.yt_dlp),
                conversion=ConfigLoader._merge_conversion(base.conversion, cfg.conversion),
                queue=ConfigLoader._merge_queue(base.queue, cfg.queue),
                ui=ConfigLoader._merge_ui(base.ui, cfg.ui),
                output_directory=cfg.output_directory or base.output_directory,
                queue_path=cfg.queue_path or base.queue_path,
                cookie_jar_path=cfg.cookie_jar_path or base.cookie_jar_path,
                checksum_algorithm=cfg.checksum_algorithm or base.checksum_algorithm,
                webhook_url=cfg.webhook_url or base.webhook_url,
                bandwidth_schedule=cfg.bandwidth_schedule or base.bandwidth_schedule,
            )
        return base

    @staticmethod
    def _merge_network(base: NetworkConfig, override: NetworkConfig) -> NetworkConfig:
        return NetworkConfig(
            timeout=override.timeout or base.timeout,
            chunk_size=override.chunk_size or base.chunk_size,
            max_workers=override.max_workers or base.max_workers,
            default_workers=override.default_workers or base.default_workers,
            user_agent=override.user_agent or base.user_agent,
            verify_ssl=override.verify_ssl if override.verify_ssl is not None else base.verify_ssl,
            follow_redirects=override.follow_redirects
            if override.follow_redirects is not None
            else base.follow_redirects,
            max_redirects=override.max_redirects or base.max_redirects,
            proxy=override.proxy or base.proxy,
            proxy_auth=override.proxy_auth or base.proxy_auth,
            custom_headers=override.custom_headers or base.custom_headers,
            rate_limit_domains=override.rate_limit_domains or base.rate_limit_domains,
        )

    @staticmethod
    def _merge_yt_dlp(base: YtDlpConfig, override: YtDlpConfig) -> YtDlpConfig:
        return YtDlpConfig(
            concurrent_fragments=override.concurrent_fragments or base.concurrent_fragments,
            buffer_size=override.buffer_size or base.buffer_size,
            http_chunk_size=override.http_chunk_size or base.http_chunk_size,
            retries=override.retries or base.retries,
        )

    @staticmethod
    def _merge_conversion(base: ConversionConfig, override: ConversionConfig) -> ConversionConfig:
        return ConversionConfig(
            watermark_removal=override.watermark_removal
            if override.watermark_removal is not None
            else base.watermark_removal,
            watermark_position=override.watermark_position or base.watermark_position,
            watermark_ratio=override.watermark_ratio or base.watermark_ratio,
            default_profile=override.default_profile or base.default_profile,
        )

    @staticmethod
    def _merge_queue(base: QueueConfig, override: QueueConfig) -> QueueConfig:
        return QueueConfig(
            duplicate_detection=override.duplicate_detection
            if override.duplicate_detection is not None
            else base.duplicate_detection,
            auto_start=override.auto_start if override.auto_start is not None else base.auto_start,
            smart_queue=override.smart_queue
            if override.smart_queue is not None
            else base.smart_queue,
            persistence_interval=override.persistence_interval or base.persistence_interval,
        )

    @staticmethod
    def _merge_ui(base: UIConfig, override: UIConfig) -> UIConfig:
        return UIConfig(
            theme=override.theme or base.theme,
            language=override.language or base.language,
            minimize_to_tray=override.minimize_to_tray
            if override.minimize_to_tray is not None
            else base.minimize_to_tray,
            close_to_tray=override.close_to_tray
            if override.close_to_tray is not None
            else base.close_to_tray,
            show_notifications=override.show_notifications
            if override.show_notifications is not None
            else base.show_notifications,
            auto_open_folder=override.auto_open_folder
            if override.auto_open_folder is not None
            else base.auto_open_folder,
        )
