from __future__ import annotations

import hmac
import html
import re
import secrets
import time
from pathlib import Path
from urllib.parse import urlparse

from .exceptions import SecurityError, ValidationError

# Security constants
MAX_URL_LENGTH = 8192
MAX_FILENAME_LENGTH = 255
MAX_HEADER_VALUE_LENGTH = 8192
ALLOWED_URL_SCHEMES = {"http", "https"}
BLOCKED_HOSTS = {
    "localhost",
    "127.0.0.1",
    "::1",
    "0.0.0.0",
    "169.254.169.254",  # AWS metadata
    "metadata.google.internal",  # GCP metadata
}
BLOCKED_IP_RANGES = [
    ("10.0.0.0", "10.255.255.255"),  # Private Class A
    ("172.16.0.0", "172.31.255.255"),  # Private Class B
    ("192.168.0.0", "192.168.255.255"),  # Private Class C
    ("127.0.0.0", "127.255.255.255"),  # Loopback
    ("169.254.0.0", "169.254.255.255"),  # Link-local
    ("224.0.0.0", "239.255.255.255"),  # Multicast
    ("240.0.0.0", "255.255.255.255"),  # Reserved
]


class SecurityValidator:
    """Security validation utilities."""

    @staticmethod
    def validate_url(url: str) -> str:
        """Validate and sanitize URL."""
        if not url or not isinstance(url, str):
            raise ValidationError("URL is required")

        url = url.strip()
        if len(url) > MAX_URL_LENGTH:
            raise ValidationError(f"URL exceeds maximum length of {MAX_URL_LENGTH}")

        parsed = urlparse(url)

        # Validate scheme
        if parsed.scheme.lower() not in ALLOWED_URL_SCHEMES:
            raise ValidationError(f"Invalid URL scheme: {parsed.scheme}. Only HTTP/HTTPS allowed")

        # Validate hostname
        if not parsed.hostname:
            raise ValidationError("URL must have a hostname")

        hostname = parsed.hostname.lower()

        # Check blocked hosts
        if hostname in BLOCKED_HOSTS:
            raise SecurityError(f"Access to {hostname} is blocked")

        # Check for private IP ranges
        if SecurityValidator._is_private_ip(hostname):
            raise SecurityError(f"Access to private IP {hostname} is blocked")

        # Validate port
        if parsed.port is not None:
            if not (1 <= parsed.port <= 65535):
                raise ValidationError(f"Invalid port: {parsed.port}")

        return url

    @staticmethod
    def _is_private_ip(hostname: str) -> bool:
        """Check if hostname resolves to a private IP."""
        import socket

        try:
            # Try to parse as IP directly
            import ipaddress

            ip = ipaddress.ip_address(hostname)
            return (
                ip.is_private
                or ip.is_loopback
                or ip.is_link_local
                or ip.is_multicast
                or ip.is_reserved
            )
        except ValueError:
            # Not an IP address, try to resolve
            try:
                ips = socket.getaddrinfo(hostname, None, socket.AF_INET)
                for ip_info in ips:
                    ip_str = ip_info[4][0]
                    if SecurityValidator._ip_in_ranges(ip_str, BLOCKED_IP_RANGES):
                        return True
            except socket.gaierror:
                pass
        return False

    @staticmethod
    def _ip_in_ranges(ip: str, ranges: list[tuple[str, str]]) -> bool:
        import ipaddress

        ip_addr = ipaddress.IPv4Address(ip)
        for start, end in ranges:
            if ipaddress.IPv4Address(start) <= ip_addr <= ipaddress.IPv4Address(end):
                return True
        return False

    @staticmethod
    def sanitize_filename(filename: str) -> str:
        """Sanitize filename for safe filesystem usage."""
        if not filename:
            return "unnamed"

        # Remove dangerous characters
        filename = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", filename)
        filename = filename.strip(". ")

        # Limit length
        if len(filename) > MAX_FILENAME_LENGTH:
            name, ext = filename.rsplit(".", 1) if "." in filename else (filename, "")
            max_name = MAX_FILENAME_LENGTH - len(ext) - 1
            filename = name[:max_name] + ("." + ext if ext else "")

        # Prevent reserved names on Windows
        reserved = {
            "CON",
            "PRN",
            "AUX",
            "NUL",
            "COM1",
            "COM2",
            "COM3",
            "COM4",
            "COM5",
            "COM6",
            "COM7",
            "COM8",
            "COM9",
            "LPT1",
            "LPT2",
            "LPT3",
            "LPT4",
            "LPT5",
            "LPT6",
            "LPT7",
            "LPT8",
            "LPT9",
        }
        name_part = filename.split(".")[0].upper()
        if name_part in reserved:
            filename = "_" + filename

        return filename

    @staticmethod
    def sanitize_header_value(value: str) -> str:
        """Sanitize HTTP header value."""
        if not isinstance(value, str):
            value = str(value)

        # Remove newlines and carriage returns (header injection prevention)
        value = value.replace("\r", "").replace("\n", "")

        # Limit length
        if len(value) > MAX_HEADER_VALUE_LENGTH:
            value = value[:MAX_HEADER_VALUE_LENGTH]

        return value

    @staticmethod
    def sanitize_html(text: str) -> str:
        """Escape HTML for safe display."""
        return html.escape(text)

    @staticmethod
    def validate_path(path: Path, base_dir: Path) -> Path:
        """Validate path is within base directory (path traversal prevention)."""
        try:
            resolved = path.resolve()
            base_resolved = base_dir.resolve()

            # Check if path is within base directory
            if not resolved.is_relative_to(base_resolved):
                raise SecurityError(f"Path {path} is outside allowed directory {base_dir}")

            return resolved
        except (ValueError, RuntimeError) as e:
            raise SecurityError(f"Invalid path: {e}")

    @staticmethod
    def generate_secure_token(length: int = 32) -> str:
        """Generate cryptographically secure token."""
        return secrets.token_urlsafe(length)

    @staticmethod
    def constant_time_compare(a: str, b: str) -> bool:
        """Constant-time string comparison to prevent timing attacks."""
        return hmac.compare_digest(a, b)

    @staticmethod
    def hash_password(password: str, salt: bytes | None = None) -> tuple[str, str]:
        """Hash password with PBKDF2."""
        if salt is None:
            salt = secrets.token_bytes(16)

        from hashlib import pbkdf2_hmac

        key = pbkdf2_hmac("sha256", password.encode(), salt, 100000)
        return key.hex(), salt.hex()

    @staticmethod
    def verify_password(password: str, key_hex: str, salt_hex: str) -> bool:
        """Verify password against hash."""
        key, _ = SecurityValidator.hash_password(password, bytes.fromhex(salt_hex))
        return SecurityValidator.constant_time_compare(key, key_hex)


class RateLimiter:
    """Token bucket rate limiter."""

    def __init__(self, rate: float, burst: int = 1):
        self._rate = rate  # tokens per second
        self._burst = burst
        self._tokens = float(burst)
        self._last_update = time.monotonic()
        self._lock = None  # Would use asyncio.Lock in async context

    def consume(self, tokens: int = 1) -> bool:
        """Try to consume tokens. Returns True if successful."""
        now = time.monotonic()
        elapsed = now - self._last_update
        self._tokens = min(self._burst, self._tokens + elapsed * self._rate)
        self._last_update = now

        if self._tokens >= tokens:
            self._tokens -= tokens
            return True
        return False

    def wait_for_tokens(self, tokens: int = 1) -> float:
        """Calculate time to wait for tokens to be available."""
        now = time.monotonic()
        elapsed = now - self._last_update
        self._tokens = min(self._burst, self._tokens + elapsed * self._rate)
        self._last_update = now

        if self._tokens >= tokens:
            return 0.0

        needed = tokens - self._tokens
        return needed / self._rate


class InputSanitizer:
    """Input sanitization for various contexts."""

    # SQL injection patterns (basic)
    SQL_PATTERNS = [
        r"(?i)\b(SELECT|INSERT|UPDATE|DELETE|DROP|UNION|OR|AND)\b",
        r"(?i)(--|;|\/\*|\*\/)",
        r"(?i)(\bOR\b\s+\d+\s*=\s*\d+)",
    ]

    # XSS patterns
    XSS_PATTERNS = [
        r"<script[^>]*>.*?</script>",
        r"javascript:",
        r"on\w+\s*=",
        r"<iframe",
        r"<object",
        r"<embed",
    ]

    @classmethod
    def sanitize_sql(cls, value: str) -> str:
        """Basic SQL sanitization (use parameterized queries instead!)."""
        for pattern in cls.SQL_PATTERNS:
            value = re.sub(pattern, "", value)
        return value

    @classmethod
    def sanitize_xss(cls, value: str) -> str:
        """Basic XSS sanitization."""
        for pattern in cls.XSS_PATTERNS:
            value = re.sub(pattern, "", value, flags=re.IGNORECASE)
        return html.escape(value)

    @classmethod
    def sanitize_for_log(cls, value: str) -> str:
        """Sanitize for safe logging (remove newlines, control chars)."""
        value = re.sub(r"[\r\n\t]", " ", value)
        value = re.sub(r"[\x00-\x1f\x7f]", "", value)
        return value[:1000]  # Limit length


# Security headers for HTTP responses
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "X-XSS-Protection": "1; mode=block",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'",
    "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
}


def apply_security_headers(headers: dict[str, str]) -> dict[str, str]:
    """Apply security headers to response."""
    result = headers.copy()
    for key, value in SECURITY_HEADERS.items():
        result[key] = value
    return result
