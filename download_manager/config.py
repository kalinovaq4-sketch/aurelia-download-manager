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

import contextlib
import os
from pathlib import Path
from typing import Any

WINDOWS_DOWNLOAD_DIRECTORY = Path(os.environ.get("USERPROFILE", Path.home())) / "Downloads"
DEFAULT_DOWNLOAD_DIRECTORY = Path(
    os.environ.get("DOWNLOAD_MANAGER_DIR", WINDOWS_DOWNLOAD_DIRECTORY)
)
DEFAULT_QUEUE_PATH = Path(
    os.environ.get("DOWNLOAD_MANAGER_QUEUE_PATH", Path.home() / ".download_manager" / "queue.json")
)

# Hyper-speed engine defaults (SUPERLUMINAL MODE - UNLIMITED)
DEFAULT_WORKERS = int(os.environ.get("DOWNLOAD_MANAGER_WORKERS", "256"))
DEFAULT_MAX_WORKERS = int(os.environ.get("DOWNLOAD_MANAGER_MAX_WORKERS", "512"))
# Max concurrent FILE downloads (separate from workers = segments per file)
DEFAULT_MAX_CONCURRENT_DOWNLOADS = int(
    os.environ.get("DOWNLOAD_MANAGER_MAX_CONCURRENT_DOWNLOADS", "1024")
)
DEFAULT_TIMEOUT = int(os.environ.get("DOWNLOAD_MANAGER_TIMEOUT", "300"))
# 16 MB chunk size for maximum throughput (aligned reads/writes)
DEFAULT_CHUNK_SIZE = int(os.environ.get("DOWNLOAD_MANAGER_CHUNK_SIZE", str(16 * 1024 * 1024)))
DEFAULT_CONCAT_BUFFER = int(os.environ.get("DOWNLOAD_MANAGER_CONCAT_BUFFER", str(64 * 1024 * 1024)))
DEFAULT_MAX_DOWNLOAD_SPEED = max(0, int(os.environ.get("DOWNLOAD_MANAGER_MAX_SPEED", "0")))

# yt-dlp accelerated fragment download settings (superluminal)
DEFAULT_YT_DLP_CONCURRENT_FRAGMENTS = int(
    os.environ.get("DOWNLOAD_MANAGER_YTDLP_CONCURRENT_FRAGMENTS", "128")
)
DEFAULT_YT_DLP_BUFFER_SIZE = int(
    os.environ.get("DOWNLOAD_MANAGER_YTDLP_BUFFER_SIZE", str(16 * 1024 * 1024))
)
DEFAULT_YT_DLP_HTTP_CHUNK_SIZE = int(
    os.environ.get("DOWNLOAD_MANAGER_YTDLP_HTTP_CHUNK_SIZE", str(200 * 1024 * 1024))
)
DEFAULT_YT_DLP_RETRIES = int(os.environ.get("DOWNLOAD_MANAGER_YTDLP_RETRIES", "10"))

DEFAULT_AUTO_START = os.environ.get("DOWNLOAD_MANAGER_AUTO_START", "0") == "1"
DEFAULT_WATERMARK_REMOVAL = os.environ.get("DOWNLOAD_MANAGER_WATERMARK_REMOVAL", "0") == "1"
DEFAULT_WATERMARK_POSITION = os.environ.get("DOWNLOAD_MANAGER_WATERMARK_POSITION", "bottom-right")
DEFAULT_WATERMARK_RATIO = float(os.environ.get("DOWNLOAD_MANAGER_WATERMARK_RATIO", "0.20"))

DEFAULT_PROXY = os.environ.get("DOWNLOAD_MANAGER_PROXY", "")
DEFAULT_PROXY_AUTH = os.environ.get("DOWNLOAD_MANAGER_PROXY_AUTH", "")
DEFAULT_VERIFY_SSL = os.environ.get("DOWNLOAD_MANAGER_VERIFY_SSL", "1") == "1"
DEFAULT_FOLLOW_REDIRECTS = os.environ.get("DOWNLOAD_MANAGER_FOLLOW_REDIRECTS", "1") == "1"
DEFAULT_MAX_REDIRECTS = int(os.environ.get("DOWNLOAD_MANAGER_MAX_REDIRECTS", "20"))
DEFAULT_USER_AGENT = os.environ.get(
    "DOWNLOAD_MANAGER_USER_AGENT",
    "AureliaDownloadManager/1.0",
)
DEFAULT_COOKIE_JAR_PATH = Path(
    os.environ.get(
        "DOWNLOAD_MANAGER_COOKIE_JAR", Path.home() / ".download_manager" / "cookies.sqlite"
    )
)
DEFAULT_CHECKSUM_ALGORITHM = os.environ.get("DOWNLOAD_MANAGER_CHECKSUM", "sha256")
DEFAULT_DUPLICATE_DETECTION = os.environ.get("DOWNLOAD_MANAGER_DUPLICATE_DETECTATION", "1") == "1"
DEFAULT_BANDWIDTH_SCHEDULE = os.environ.get("DOWNLOAD_MANAGER_BANDWIDTH_SCHEDULE", "")
DEFAULT_WEBHOOK_URL = os.environ.get("DOWNLOAD_MANAGER_WEBHOOK", "")
DEFAULT_RATE_LIMIT_DOMAINS = os.environ.get("DOWNLOAD_MANAGER_RATE_LIMIT_DOMAINS", "")
DEFAULT_CUSTOM_HEADERS = os.environ.get("DOWNLOAD_MANAGER_CUSTOM_HEADERS", "")
DEFAULT_CATEGORY = os.environ.get("DOWNLOAD_MANAGER_DEFAULT_CATEGORY", "General")
DEFAULT_THEME = os.environ.get("DOWNLOAD_MANAGER_THEME", "light")
DEFAULT_LANGUAGE = os.environ.get("DOWNLOAD_MANAGER_LANGUAGE", "en")
DEFAULT_MINIMIZE_TO_TRAY = os.environ.get("DOWNLOAD_MANAGER_MINIMIZE_TO_TRAY", "1") == "1"
DEFAULT_CLOSE_TO_TRAY = os.environ.get("DOWNLOAD_MANAGER_CLOSE_TO_TRAY", "0") == "1"
DEFAULT_SHOW_NOTIFICATIONS = os.environ.get("DOWNLOAD_MANAGER_NOTIFICATIONS", "1") == "1"
DEFAULT_AUTO_OPEN_FOLDER = os.environ.get("DOWNLOAD_MANAGER_AUTO_OPEN", "0") == "1"
DEFAULT_SMART_QUEUE = os.environ.get("DOWNLOAD_MANAGER_SMART_QUEUE", "1") == "1"


def ensure_download_directory(path: str | os.PathLike[str] | None = None) -> Path:
    target = Path(path) if path is not None else DEFAULT_DOWNLOAD_DIRECTORY
    target.mkdir(parents=True, exist_ok=True)
    return target


def ensure_queue_path(path: str | os.PathLike[str] | None = None) -> Path:
    target = Path(path) if path is not None else DEFAULT_QUEUE_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


def ensure_cookie_jar_path(path: str | os.PathLike[str] | None = None) -> Path:
    target = Path(path) if path is not None else DEFAULT_COOKIE_JAR_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


def parse_proxy_config(proxy_str: str) -> dict[str, str] | None:
    if not proxy_str:
        return None
    proxies = {}
    for part in proxy_str.split(","):
        part = part.strip()
        if "=" in part:
            scheme, url = part.split("=", 1)
            proxies[scheme.strip().lower()] = url.strip()
        else:
            proxies["http"] = proxies["https"] = part
    return proxies or None


def parse_rate_limit_domains(rate_str: str) -> dict[str, int]:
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


def parse_custom_headers(headers_str: str) -> dict[str, str]:
    result: dict[str, str] = {}
    if not headers_str:
        return result
    for part in headers_str.split(";"):
        part = part.strip()
        if ":" in part:
            key, value = part.split(":", 1)
            result[key.strip()] = value.strip()
    return result


def parse_bandwidth_schedule(schedule_str: str) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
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
                {
                    "start": start_str.strip(),
                    "end": end_str.strip(),
                    "limit_bytes_per_sec": max(0, int(limit.strip()) * 1024),
                }
            )
        except (ValueError, IndexError):
            pass
    return result
