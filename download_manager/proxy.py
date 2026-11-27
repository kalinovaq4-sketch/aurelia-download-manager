"""Proxy support for HTTP/HTTPS downloads, mirroring IDM's proxy settings."""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlparse


@dataclass
class ProxyConfig:
    enabled: bool = False
    host: str = ""
    port: int = 8080
    username: str = ""
    password: str = ""
    proxy_type: str = "http"  # http | https | socks4 | socks5

    def url(self) -> str | None:
        if not self.enabled or not self.host:
            return None
        auth = ""
        if self.username:
            auth = f"{self.username}:{self.password}@"
        scheme = "socks5" if self.proxy_type.startswith("socks5") else self.proxy_type
        return f"{scheme}://{auth}{self.host}:{self.port}"

    def applies_to(self, target_url: str) -> bool:
        if not self.enabled:
            return False
        try:
            parsed = urlparse(target_url)
        except ValueError:
            return False
        return parsed.scheme in {"http", "https"}
