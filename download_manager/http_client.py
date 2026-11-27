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

import logging
import ssl
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .bandwidth import BandwidthLimiter
from .config import (
    DEFAULT_CHUNK_SIZE,
    DEFAULT_COOKIE_JAR_PATH,
    DEFAULT_FOLLOW_REDIRECTS,
    DEFAULT_MAX_REDIRECTS,
    DEFAULT_TIMEOUT,
    DEFAULT_USER_AGENT,
    DEFAULT_VERIFY_SSL,
    ensure_cookie_jar_path,
    parse_custom_headers,
    parse_proxy_config,
    parse_rate_limit_domains,
)

logger = logging.getLogger(__name__)


def _import_httpx() -> Any:
    """Lazily import httpx to avoid hard dependency at module load time."""
    try:
        import httpx

        return httpx
    except ImportError as exc:
        raise RuntimeError(
            "httpx is required for advanced HTTP features. Install with: pip install httpx[http2]"
        ) from exc


class DomainRateLimiter:
    """Rate limiter per domain."""

    def __init__(self) -> None:
        self._limits: dict[str, tuple[float, int]] = {}
        self._lock = threading.Lock()

    def set_limit(self, domain: str, bytes_per_second: int) -> None:
        with self._lock:
            if bytes_per_second > 0:
                self._limits[domain.lower()] = (time.monotonic(), bytes_per_second)
            elif domain.lower() in self._limits:
                del self._limits[domain.lower()]

    def wait_if_needed(self, domain: str, byte_count: int) -> None:
        with self._lock:
            if domain.lower() not in self._limits:
                return
            last_time, limit = self._limits[domain.lower()]
            now = time.monotonic()
            min_interval = byte_count / limit
            elapsed = now - last_time
            if elapsed < min_interval:
                time.sleep(min_interval - elapsed)
            self._limits[domain.lower()] = (time.monotonic(), limit)


class HTTPClient:
    """Advanced HTTP client with HTTP/2, HTTP/3, proxy, auth, and cookie support."""

    def __init__(
        self,
        timeout: int = DEFAULT_TIMEOUT,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        verify_ssl: bool = DEFAULT_VERIFY_SSL,
        follow_redirects: bool = DEFAULT_FOLLOW_REDIRECTS,
        max_redirects: int = DEFAULT_MAX_REDIRECTS,
        user_agent: str = DEFAULT_USER_AGENT,
        proxy: str | None = None,
        proxy_auth: str | None = None,
        cookie_jar_path: str | Path | None = None,
        rate_limit_domains: str | None = None,
        custom_headers: str | None = None,
    ):
        self.timeout = timeout
        self.chunk_size = chunk_size
        self.verify_ssl = verify_ssl
        self.follow_redirects = follow_redirects
        self.max_redirects = max_redirects
        self.user_agent = user_agent
        self.proxy = proxy
        self.proxy_auth = proxy_auth
        self.cookie_jar_path = Path(cookie_jar_path) if cookie_jar_path else DEFAULT_COOKIE_JAR_PATH
        self.rate_limiter = DomainRateLimiter()
        self.custom_headers = parse_custom_headers(custom_headers) if custom_headers else {}
        self._client: Any = None
        self._client_lock = threading.Lock()
        self._setup_rate_limits(rate_limit_domains)
        self._load_cookies()

    def _setup_rate_limits(self, rate_limit_domains: str | None) -> None:
        limits = parse_rate_limit_domains(rate_limit_domains) if rate_limit_domains else {}
        for domain, limit in limits.items():
            self.rate_limiter.set_limit(domain, limit * 1024)

    def _load_cookies(self) -> None:
        ensure_cookie_jar_path(self.cookie_jar_path)
        try:
            import sqlite3

            conn = sqlite3.connect(self.cookie_jar_path)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS cookies (
                    domain TEXT,
                    name TEXT,
                    value TEXT,
                    path TEXT,
                    expires INTEGER,
                    secure INTEGER,
                    httponly INTEGER,
                    PRIMARY KEY (domain, name, path)
                )
            """)
            conn.commit()
            conn.close()
            logger.debug("Cookie jar initialized at %s", self.cookie_jar_path)
        except Exception as exc:
            logger.warning("Failed to initialize cookie jar: %s", exc)

    def _save_cookies(self, cookies: Any) -> None:
        try:
            import sqlite3

            conn = sqlite3.connect(self.cookie_jar_path)
            for cookie in cookies.jar:
                if not cookie.domain:
                    continue
                conn.execute(
                    """
                    INSERT OR REPLACE INTO cookies (domain, name, value, path, expires, secure, httponly)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        cookie.domain,
                        cookie.name,
                        cookie.value,
                        cookie.path,
                        int(cookie.expires) if cookie.expires else 0,
                        1 if cookie.secure else 0,
                        1 if cookie.has_nonstandard_attr("HttpOnly") else 0,
                    ),
                )
            conn.commit()
            conn.close()
        except Exception as exc:
            logger.warning("Failed to save cookies: %s", exc)

    def _get_client(self) -> Any:
        with self._client_lock:
            if self._client is None or self._client.is_closed:
                httpx = _import_httpx()
                proxy_config = parse_proxy_config(self.proxy) if self.proxy else None
                proxy_auth = None
                if self.proxy_auth and ":" in self.proxy_auth:
                    user, pwd = self.proxy_auth.split(":", 1)
                    proxy_auth = httpx.BasicAuth(user, pwd)

                limits = httpx.Limits(
                    max_connections=100,
                    max_keepalive_connections=20,
                    keepalive_expiry=30.0,
                )
                ssl_context = ssl.create_default_context()
                if not self.verify_ssl:
                    ssl_context.check_hostname = False
                    ssl_context.verify_mode = ssl.CERT_NONE

                self._client = httpx.Client(
                    timeout=httpx.Timeout(self.timeout, connect=10.0),
                    follow_redirects=self.follow_redirects,
                    max_redirects=self.max_redirects,
                    headers={"User-Agent": self.user_agent, **self.custom_headers},
                    proxy=proxy_config,
                    auth=proxy_auth,
                    verify=ssl_context if not self.verify_ssl else True,
                    limits=limits,
                    http2=True,
                )
            return self._client

    def close(self) -> None:
        with self._client_lock:
            if self._client is not None and not self._client.is_closed:
                self._save_cookies(self._client.cookies)
                self._client.close()
                self._client = None

    def head(self, url: str, extra_headers: dict[str, str] | None = None) -> Any:
        client = self._get_client()
        headers = {"Accept-Encoding": "identity"}
        if extra_headers:
            headers.update(extra_headers)
        parsed = urlparse(url)
        domain = parsed.netloc.lower()
        self.rate_limiter.wait_if_needed(domain, 0)
        return client.head(url, headers=headers)

    def get(
        self,
        url: str,
        range_start: int | None = None,
        range_end: int | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> Any:
        client = self._get_client()
        headers = {"Accept-Encoding": "identity"}
        if range_start is not None and range_end is not None:
            headers["Range"] = f"bytes={range_start}-{range_end}"
        elif range_start is not None:
            headers["Range"] = f"bytes={range_start}-"
        if extra_headers:
            headers.update(extra_headers)
        return client.get(url, headers=headers)

    def download_file(
        self,
        url: str,
        target_path: Path,
        range_start: int = 0,
        range_end: int | None = None,
        extra_headers: dict[str, str] | None = None,
        cancel_event: threading.Event | None = None,
        progress_callback: Callable[[int, int], None] | None = None,
        bandwidth_limiter: BandwidthLimiter | None = None,
    ) -> int:
        target_path.parent.mkdir(parents=True, exist_ok=True)
        mode = "ab" if range_start > 0 and target_path.exists() else "wb"
        downloaded = range_start

        client = self._get_client()
        headers = {"Accept-Encoding": "identity"}
        if range_start > 0:
            headers["Range"] = (
                f"bytes={range_start}-{range_end}" if range_end else f"bytes={range_start}-"
            )
        if extra_headers:
            headers.update(extra_headers)

        parsed = urlparse(url)
        domain = parsed.netloc.lower()

        with client.stream("GET", url, headers=headers) as response:
            response.raise_for_status()
            total_size = int(response.headers.get("Content-Length", 0))
            if range_start > 0:
                total_size += range_start

            with target_path.open(mode) as handle:
                if mode == "ab":
                    handle.seek(0, 2)
                for chunk in response.iter_bytes(chunk_size=self.chunk_size):
                    if cancel_event and cancel_event.is_set():
                        raise InterruptedError("Download cancelled")
                    if bandwidth_limiter:
                        bandwidth_limiter.wait_for_chunk(len(chunk), cancel_event)
                    self.rate_limiter.wait_if_needed(domain, len(chunk))
                    handle.write(chunk)
                    downloaded += len(chunk)
                    if progress_callback:
                        progress_callback(downloaded, total_size)

        self._save_cookies(client.cookies)
        return downloaded


class HTTPClientPool:
    """Pool of HTTP clients for concurrent downloads."""

    def __init__(self, max_clients: int = 10, **client_kwargs: Any):
        self.max_clients = max_clients
        self.client_kwargs = client_kwargs
        self._clients: list[HTTPClient] = []
        self._available: list[HTTPClient] = []
        self._lock = threading.Lock()
        self._initialize_pool()

    def _initialize_pool(self) -> None:
        for _ in range(self.max_clients):
            client = HTTPClient(**self.client_kwargs)
            self._clients.append(client)
            self._available.append(client)

    def acquire(self) -> HTTPClient:
        with self._lock:
            if self._available:
                return self._available.pop()
            client = HTTPClient(**self.client_kwargs)
            self._clients.append(client)
            return client

    def release(self, client: HTTPClient) -> None:
        with self._lock:
            if client in self._clients:
                self._available.append(client)

    def close_all(self) -> None:
        with self._lock:
            for client in self._clients:
                client.close()
            self._clients.clear()
            self._available.clear()

    def __enter__(self) -> HTTPClientPool:
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close_all()


def create_http_client(
    timeout: int = DEFAULT_TIMEOUT,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    verify_ssl: bool = DEFAULT_VERIFY_SSL,
    follow_redirects: bool = DEFAULT_FOLLOW_REDIRECTS,
    max_redirects: int = DEFAULT_MAX_REDIRECTS,
    user_agent: str = DEFAULT_USER_AGENT,
    proxy: str | None = None,
    proxy_auth: str | None = None,
    cookie_jar_path: str | Path | None = None,
    rate_limit_domains: str | None = None,
    custom_headers: str | None = None,
) -> HTTPClient:
    """Factory function to create an HTTP client with the given configuration."""
    return HTTPClient(
        timeout=timeout,
        chunk_size=chunk_size,
        verify_ssl=verify_ssl,
        follow_redirects=follow_redirects,
        max_redirects=max_redirects,
        user_agent=user_agent,
        proxy=proxy,
        proxy_auth=proxy_auth,
        cookie_jar_path=cookie_jar_path,
        rate_limit_domains=rate_limit_domains,
        custom_headers=custom_headers,
    )
