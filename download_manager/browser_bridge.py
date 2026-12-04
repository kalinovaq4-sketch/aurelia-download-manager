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

import json
import secrets
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

MAX_PAYLOAD_BYTES = 64 * 1024
MAX_BATCH_URLS = 250
MAX_CAPTURE_URL_LENGTH = 8192
DEFAULT_TOKEN_ENV = "DOWNLOAD_MANAGER_BRIDGE_TOKEN"
EXTENSION_ORIGIN_PREFIXES = ("chrome-extension://", "moz-extension://", "safari-web-extension://")


def _is_extension_origin(origin: str | None) -> bool:
    """Return ``True`` for a browser-extension origin.

    A normal web page cannot forge one of these in an ``Origin`` header, which is
    what makes the token endpoint safe to expose.
    """
    return bool(origin) and origin.startswith(EXTENSION_ORIGIN_PREFIXES)  # type: ignore[union-attr]


class BrowserCaptureServer:
    """Local HTTP bridge that lets the browser extension queue downloads.

    The server binds to loopback, but loopback alone is not enough protection:
    any web page the user visits can issue a cross-origin POST to
    ``http://127.0.0.1:<port>/capture`` and queue arbitrary downloads.  A shared
    secret token is therefore required on every mutating request, and CORS is
    restricted to explicitly allowed origins instead of ``*``.
    """

    def __init__(
        self,
        on_url: Callable[..., str | None] | None = None,
        host: str = "127.0.0.1",
        port: int = 8765,
        token: str | None = None,
        allowed_origins: tuple[str, ...] = (),
        on_probe: Callable[[str], dict[str, object]] | None = None,
        on_open_app: Callable[[], bool] | None = None,
    ):
        self.on_url = on_url
        self.host = host
        self.port = port
        self.token = token if token is not None else secrets.token_urlsafe(32)
        self.allowed_origins = allowed_origins
        self.on_probe = on_probe
        self.on_open_app = on_open_app
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def is_running(self) -> bool:
        """Whether this instance owns the listening socket."""
        return self._server is not None

    def _is_request_allowed(self, handler: BaseHTTPRequestHandler) -> bool:
        """Decide whether a request may proceed, based on browser-supplied hints.

        A web page cannot forge or omit the ``Origin`` header on a cross-origin
        fetch, so any request carrying a web origin, or marked
        ``Sec-Fetch-Site: cross-site``, is rejected. A missing ``Origin`` is
        allowed: browsers legitimately omit it for some requests, and rejecting
        it would break the extension itself.
        """
        origin = handler.headers.get("Origin")
        if origin:
            if origin not in self.allowed_origins and not _is_extension_origin(origin):
                return False
        elif (handler.headers.get("Sec-Fetch-Site") or "").lower() == "cross-site":
            return False
        return True

    def _cors_origin(self, handler: BaseHTTPRequestHandler) -> str | None:
        """Return the origin to echo in CORS headers, if any."""
        origin = handler.headers.get("Origin")
        if origin and (origin in self.allowed_origins or _is_extension_origin(origin)):
            return origin
        return None

    def start(self) -> None:
        if self._server is not None:
            return

        callback = self.on_url
        token = self.token
        request_allowed = self._is_request_allowed
        cors_origin = self._cors_origin
        probe = self.on_probe
        open_app = self.on_open_app

        def _authorized(handler: BaseHTTPRequestHandler) -> bool:
            if not request_allowed(handler):
                handler._respond(403, {"error": "origin not allowed"})  # type: ignore[attr-defined]
                return False
            if not secrets.compare_digest(handler.headers.get("X-Aurelia-Token", ""), token):
                handler._respond(403, {"error": "invalid or missing token"})  # type: ignore[attr-defined]
                return False
            return True

        def _read_payload(handler: BaseHTTPRequestHandler) -> dict[str, Any]:
            length = int(handler.headers.get("Content-Length", "0"))
            if length <= 0 or length > MAX_PAYLOAD_BYTES:
                raise ValueError("invalid payload length")
            parsed: Any = json.loads(handler.rfile.read(length))
            if not isinstance(parsed, dict):
                raise ValueError("payload must be an object")
            return parsed

        class Handler(BaseHTTPRequestHandler):
            def _respond(self, status: int, payload: dict[str, Any]) -> None:
                body = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store, max-age=0")
                origin = cors_origin(self)
                if origin:
                    self.send_header("Access-Control-Allow-Origin", origin)
                    self.send_header("Vary", "Origin")
                    self.send_header(
                        "Access-Control-Allow-Headers", "Content-Type, X-Aurelia-Token"
                    )
                    self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_OPTIONS(self) -> None:
                self._respond(204, {})

            def do_GET(self) -> None:
                if self.path == "/health":
                    self._respond(200, {"status": "ready"})
                    return
                if self.path == "/token":
                    # Hands out the shared secret to the extension. A web page
                    # cannot reach this: it would have to send a web Origin (or
                    # Sec-Fetch-Site: cross-site), both of which are rejected.
                    if not request_allowed(self):
                        self._respond(403, {"error": "origin not allowed"})
                        return
                    self._respond(200, {"token": token})
                    return
                self._respond(404, {"error": "not found"})

            def do_POST(self) -> None:
                if self.path == "/open_app":
                    if not _authorized(self):
                        return
                    if open_app is None:
                        self._respond(501, {"error": "desktop app launcher is not available"})
                        return
                    try:
                        _read_payload(self)
                    except (ValueError, TypeError, json.JSONDecodeError):
                        self._respond(400, {"error": "invalid open-app payload"})
                        return
                    try:
                        if not open_app():
                            self._respond(503, {"error": "desktop app could not be started"})
                            return
                    except OSError:
                        self._respond(503, {"error": "desktop app could not be started"})
                        return
                    self._respond(202, {"status": "opening"})
                    return

                if self.path == "/capture/state":
                    if not _authorized(self):
                        return
                    try:
                        from .capture_registry import CaptureRegistry

                        payload = _read_payload(self)
                        enabled = bool(payload.get("enabled", False))
                        raw_watermark = payload.get("capture_enabled_at")
                        if raw_watermark in (None, ""):
                            watermark = None
                        elif isinstance(raw_watermark, (int, float, str)) and not isinstance(
                            raw_watermark, bool
                        ):
                            watermark = float(raw_watermark)
                        else:
                            raise ValueError("invalid capture watermark")
                        registry = CaptureRegistry()
                        resolved = registry.set_capture_enabled(enabled, watermark)
                        self._respond(
                            200,
                            {"enabled": enabled, "capture_enabled_at": resolved},
                        )
                    except (ValueError, TypeError, json.JSONDecodeError, OSError):
                        self._respond(400, {"error": "invalid capture state"})
                    return

                if self.path == "/formats":
                    if not _authorized(self):
                        return
                    if probe is None:
                        self._respond(501, {"error": "probing is not available"})
                        return
                    try:
                        payload = _read_payload(self)
                        url = str(payload.get("url", "")).strip()
                        if not url.startswith(("http://", "https://")):
                            raise ValueError("Only HTTP(S) URLs are supported")
                        request_id = payload.get("requestId")
                        if request_id is not None and (
                            type(request_id) is not int or request_id < 0
                        ):
                            raise ValueError("invalid requestId")
                        result = probe(url)
                        if request_id is not None:
                            result = {**result, "requestId": request_id}
                        self._respond(200, result)
                    except (ValueError, TypeError, json.JSONDecodeError):
                        self._respond(400, {"error": "invalid URL payload"})
                    except Exception as exc:
                        # Probing failures are reported to the caller rather than
                        # raised, so the browser can show a useful message.
                        self._respond(502, {"error": str(exc)})
                    return

                if self.path == "/capture/batch":
                    if not _authorized(self):
                        return
                    try:
                        payload = _read_payload(self)
                        raw_urls = payload.get("urls")
                        if not isinstance(raw_urls, list) or not raw_urls:
                            raise ValueError("urls must be a non-empty list")
                        if len(raw_urls) > MAX_BATCH_URLS:
                            raise ValueError("too many URLs in batch")

                        urls: list[str] = []
                        seen: set[str] = set()
                        for raw_url in raw_urls:
                            if not isinstance(raw_url, str):
                                raise ValueError("each URL must be a string")
                            url = raw_url.strip()
                            parsed = urlsplit(url)
                            if (
                                len(url) > MAX_CAPTURE_URL_LENGTH
                                or parsed.scheme not in {"http", "https"}
                                or not parsed.hostname
                            ):
                                raise ValueError("only valid HTTP(S) URLs are supported")
                            if url not in seen:
                                seen.add(url)
                                urls.append(url)

                        if callback is not None:
                            for url in urls:
                                callback(url, None)
                        self._respond(202, {"status": "queued", "count": len(urls)})
                    except (ValueError, TypeError, json.JSONDecodeError):
                        self._respond(400, {"error": "invalid URL batch payload"})
                    return

                if self.path == "/open_download_dialog":
                    if not _authorized(self):
                        return
                    if callback is None:
                        self._respond(501, {"error": "download dialog handler not available"})
                        return
                    try:
                        payload = _read_payload(self)
                        url = str(payload.get("url", "")).strip()
                        if not url.startswith(("http://", "https://")):
                            raise ValueError("Only HTTP(S) URLs are supported")
                        title = str(payload.get("title", "") or "")
                        media_format = str(payload.get("format", "") or "").strip() or None
                        ext = str(payload.get("ext", "") or "").strip()
                        resolution = str(payload.get("resolution", "") or "").strip()
                        quality_label = str(payload.get("quality_label", "") or "").strip()
                        estimated_size = payload.get("estimated_size")
                        if estimated_size is not None and (
                            type(estimated_size) is not int or estimated_size < 0
                        ):
                            raise ValueError("invalid estimated_size")
                        has_video = bool(payload.get("has_video", False))
                        request_id = payload.get("requestId")
                        if request_id is not None and (
                            type(request_id) is not int or request_id < 0
                        ):
                            raise ValueError("invalid requestId")

                        capture_result = callback(
                            url,
                            media_format,
                            "",
                            "",
                            title=title,
                            ext=ext,
                            resolution=resolution,
                            quality_label=quality_label,
                            estimated_size=estimated_size,
                            has_video=has_video,
                            request_id=request_id,
                        )
                        if capture_result == "rejected":
                            self._respond(409, {"error": "dialog was not accepted"})
                            return
                        queued: dict[str, str | int] = {"status": "dialog_opened"}
                        if request_id is not None:
                            queued["requestId"] = request_id
                        self._respond(200, queued)
                    except (ValueError, TypeError, json.JSONDecodeError):
                        self._respond(400, {"error": "invalid dialog payload"})
                    return

                if self.path != "/capture":
                    self._respond(404, {"error": "not found"})
                    return
                if not _authorized(self):
                    return
                try:
                    payload = _read_payload(self)
                    url = str(payload.get("url", "")).strip()
                    if not url.startswith(("http://", "https://")):
                        raise ValueError("Only HTTP(S) URLs are supported")
                    media_format = str(payload.get("format", "") or "").strip() or None
                    convert_profile = str(payload.get("convert_profile", "") or "").strip()
                    convert_quality = str(payload.get("convert_quality", "") or "").strip()
                    request_id = payload.get("requestId")
                    if request_id is not None and (type(request_id) is not int or request_id < 0):
                        raise ValueError("invalid requestId")
                    browser_download_id = str(payload.get("browser_download_id", "") or "")
                    start_time = str(payload.get("start_time", "") or "")
                    download_state = str(payload.get("state", "") or "")
                    raw_request_headers = payload.get("request_headers")
                    request_headers = (
                        {
                            str(name).lower(): str(value)
                            for name, value in raw_request_headers.items()
                            if str(name).lower() in {"referer", "origin", "user-agent"}
                            and isinstance(value, str)
                        }
                        if isinstance(raw_request_headers, dict)
                        else None
                    )
                    capture_result = None
                    if callback is not None:
                        if browser_download_id or start_time or download_state:
                            capture_result = callback(
                                url,
                                media_format,
                                convert_profile,
                                convert_quality,
                                browser_download_id=browser_download_id,
                                start_time=start_time,
                                state=download_state,
                                request_headers=request_headers,
                            )
                        elif convert_profile:
                            if request_headers:
                                capture_result = callback(
                                    url,
                                    media_format,
                                    convert_profile,
                                    convert_quality,
                                    request_headers=request_headers,
                                )
                            else:
                                capture_result = callback(
                                    url, media_format, convert_profile, convert_quality
                                )
                        else:
                            if request_headers:
                                capture_result = callback(
                                    url, media_format, request_headers=request_headers
                                )
                            else:
                                capture_result = callback(url, media_format)
                        if capture_result == "rejected":
                            self._respond(409, {"error": "capture was not accepted"})
                            return
                    capture_response: dict[str, str | int] = {"status": "queued"}
                    if request_id is not None:
                        capture_response["requestId"] = request_id
                    self._respond(202, capture_response)
                except (ValueError, TypeError, json.JSONDecodeError):
                    self._respond(400, {"error": "invalid URL payload"})

            def log_message(self, format: str, *args: object) -> None:
                return

        self._server = ThreadingHTTPServer((self.host, self.port), Handler)
        self._thread = threading.Thread(
            target=self._server.serve_forever, name="browser-capture", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        if self._server is None:
            return
        self._server.shutdown()
        self._server.server_close()
        self._server = None
        self._thread = None
