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
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import Any

logger = logging.getLogger(__name__)


class NotificationEvent(Enum):
    DOWNLOAD_STARTED = "download_started"
    DOWNLOAD_PROGRESS = "download_progress"
    DOWNLOAD_COMPLETED = "download_completed"
    DOWNLOAD_FAILED = "download_failed"
    DOWNLOAD_PAUSED = "download_paused"
    DOWNLOAD_RESUMED = "download_resumed"
    QUEUE_STARTED = "queue_started"
    QUEUE_COMPLETED = "queue_completed"
    QUEUE_PAUSED = "queue_paused"
    QUEUE_RESUMED = "queue_resumed"


@dataclass
class WebhookConfig:
    url: str
    events: list[NotificationEvent] = field(
        default_factory=lambda: [
            NotificationEvent.DOWNLOAD_COMPLETED,
            NotificationEvent.DOWNLOAD_FAILED,
        ]
    )
    secret: str | None = None
    timeout: int = 10
    retry_count: int = 3
    retry_delay: float = 1.0
    headers: dict[str, str] = field(default_factory=dict)
    enabled: bool = True


class WebhookManager:
    """Manages webhook notifications for download events."""

    def __init__(self) -> None:
        self.webhooks: list[WebhookConfig] = []
        self._lock = threading.Lock()
        self._pending: list[tuple[WebhookConfig, dict[str, Any]]] = []
        self._worker_thread: threading.Thread | None = None
        self._stop_event = threading.Event()

    def add_webhook(self, config: WebhookConfig) -> None:
        with self._lock:
            self.webhooks.append(config)
            logger.info("Added webhook for %s: %s", config.url, [e.value for e in config.events])

    def remove_webhook(self, url: str) -> bool:
        with self._lock:
            for i, wh in enumerate(self.webhooks):
                if wh.url == url:
                    self.webhooks.pop(i)
                    return True
        return False

    def notify(self, event: NotificationEvent, data: dict[str, Any]) -> None:
        with self._lock:
            for webhook in self.webhooks:
                if webhook.enabled and event in webhook.events:
                    payload = {
                        "event": event.value,
                        "timestamp": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
                        "data": data,
                    }
                    self._pending.append((webhook, payload))

        if self._worker_thread is None or not self._worker_thread.is_alive():
            self._start_worker()

    def _start_worker(self) -> None:
        self._stop_event.clear()
        self._worker_thread = threading.Thread(target=self._worker_loop, daemon=True)
        self._worker_thread.start()

    def _worker_loop(self) -> None:
        while not self._stop_event.is_set():
            pending: list[tuple[WebhookConfig, dict[str, Any]]] = []
            with self._lock:
                if self._pending:
                    pending = self._pending[:]
                    self._pending.clear()

            for webhook, payload in pending:
                self._deliver(webhook, payload)

            time.sleep(0.5)

    def _deliver(self, webhook: WebhookConfig, payload: dict[str, Any]) -> None:
        headers = {"Content-Type": "application/json"}
        if webhook.secret:
            import hashlib
            import hmac

            signature = hmac.new(
                webhook.secret.encode(),
                json.dumps(payload, separators=(",", ":")).encode(),
                hashlib.sha256,
            ).hexdigest()
            headers["X-Aurelia-Signature"] = f"sha256={signature}"
        if webhook.headers:
            headers.update(webhook.headers)

        for attempt in range(webhook.retry_count):
            try:
                import httpx

                with httpx.Client(timeout=webhook.timeout) as client:
                    response = client.post(webhook.url, json=payload, headers=headers)
                    response.raise_for_status()
                    logger.debug("Webhook delivered to %s: %s", webhook.url, response.status_code)
                    return
            except ImportError:
                logger.warning("httpx not available for webhook delivery")
                return
            except Exception as exc:
                logger.warning(
                    "Webhook delivery failed (attempt %d/%d): %s",
                    attempt + 1,
                    webhook.retry_count,
                    exc,
                )
                if attempt < webhook.retry_count - 1:
                    time.sleep(webhook.retry_delay * (attempt + 1))

        logger.error("Webhook delivery failed permanently: %s", webhook.url)

    def shutdown(self) -> None:
        self._stop_event.set()
        if self._worker_thread is not None:
            self._worker_thread.join(timeout=5.0)


class NotificationManager:
    """High-level notification manager with multiple channels."""

    def __init__(self, webhook_manager: WebhookManager | None = None):
        self.webhook_manager = webhook_manager or WebhookManager()
        self._local_handlers: list[Callable[[NotificationEvent, dict[str, Any]], None]] = []

    def add_local_handler(
        self, handler: Callable[[NotificationEvent, dict[str, Any]], None]
    ) -> None:
        self._local_handlers.append(handler)

    def notify(self, event: NotificationEvent, **data: Any) -> None:
        # Local handlers
        for handler in self._local_handlers:
            try:
                handler(event, data)
            except Exception as exc:
                logger.warning("Local notification handler failed: %s", exc)

        # Webhooks
        self.webhook_manager.notify(event, data)

    def notify_download_started(self, url: str, destination: str, **extra: Any) -> None:
        self.notify(
            NotificationEvent.DOWNLOAD_STARTED,
            **{"url": url, "destination": destination, **extra},
        )

    def notify_download_progress(
        self, url: str, downloaded: int, total: int, speed: float, **extra: Any
    ) -> None:
        self.notify(
            NotificationEvent.DOWNLOAD_PROGRESS,
            **{
                "url": url,
                "downloaded": downloaded,
                "total": total,
                "speed": speed,
                **extra,
            },
        )

    def notify_download_completed(
        self, url: str, destination: str, size: int, duration: float, **extra: Any
    ) -> None:
        self.notify(
            NotificationEvent.DOWNLOAD_COMPLETED,
            **{
                "url": url,
                "destination": destination,
                "size": size,
                "duration": duration,
                **extra,
            },
        )

    def notify_download_failed(self, url: str, error: str, **extra: Any) -> None:
        self.notify(
            NotificationEvent.DOWNLOAD_FAILED,
            **{"url": url, "error": error, **extra},
        )

    def notify_download_paused(self, url: str, **extra: Any) -> None:
        self.notify(NotificationEvent.DOWNLOAD_PAUSED, **{"url": url, **extra})

    def notify_download_resumed(self, url: str, **extra: Any) -> None:
        self.notify(NotificationEvent.DOWNLOAD_RESUMED, **{"url": url, **extra})

    def notify_queue_started(self, count: int, **extra: Any) -> None:
        self.notify(NotificationEvent.QUEUE_STARTED, **{"count": count, **extra})

    def notify_queue_completed(self, succeeded: int, failed: int, **extra: Any) -> None:
        self.notify(
            NotificationEvent.QUEUE_COMPLETED,
            **{"succeeded": succeeded, "failed": failed, **extra},
        )

    def notify_queue_paused(self, **extra: Any) -> None:
        self.notify(NotificationEvent.QUEUE_PAUSED, **extra)

    def notify_queue_resumed(self, **extra: Any) -> None:
        self.notify(NotificationEvent.QUEUE_RESUMED, **extra)


def create_webhook_config(
    url: str,
    events: list[str] | None = None,
    secret: str | None = None,
    timeout: int = 10,
    retry_count: int = 3,
    headers: dict[str, str] | None = None,
) -> WebhookConfig:
    """Factory function to create a webhook config."""
    event_list = (
        [NotificationEvent(e) for e in events]
        if events
        else [
            NotificationEvent.DOWNLOAD_COMPLETED,
            NotificationEvent.DOWNLOAD_FAILED,
        ]
    )
    return WebhookConfig(
        url=url,
        events=event_list,
        secret=secret,
        timeout=timeout,
        retry_count=retry_count,
        headers=headers or {},
    )
