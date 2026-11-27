import hashlib
import hmac
import json
import sys
import unittest
from unittest.mock import MagicMock, patch

from download_manager.webhook import (
    NotificationEvent,
    NotificationManager,
    WebhookConfig,
    WebhookManager,
    create_webhook_config,
)


class NotificationManagerTests(unittest.TestCase):
    def test_convenience_methods_forward_event_and_payload(self):
        cases = [
            (
                "notify_download_started",
                ("url", "file"),
                {},
                NotificationEvent.DOWNLOAD_STARTED,
                {"url": "url", "destination": "file"},
            ),
            (
                "notify_download_progress",
                ("url", 1, 2, 3.0),
                {},
                NotificationEvent.DOWNLOAD_PROGRESS,
                {"url": "url", "downloaded": 1, "total": 2, "speed": 3.0},
            ),
            (
                "notify_download_completed",
                ("url", "file", 2, 1.0),
                {},
                NotificationEvent.DOWNLOAD_COMPLETED,
                {"url": "url", "destination": "file", "size": 2, "duration": 1.0},
            ),
            (
                "notify_download_failed",
                ("url", "error"),
                {},
                NotificationEvent.DOWNLOAD_FAILED,
                {"url": "url", "error": "error"},
            ),
            (
                "notify_download_paused",
                ("url",),
                {},
                NotificationEvent.DOWNLOAD_PAUSED,
                {"url": "url"},
            ),
            (
                "notify_download_resumed",
                ("url",),
                {},
                NotificationEvent.DOWNLOAD_RESUMED,
                {"url": "url"},
            ),
            (
                "notify_queue_started",
                (1,),
                {},
                NotificationEvent.QUEUE_STARTED,
                {"count": 1},
            ),
            (
                "notify_queue_completed",
                (1, 0),
                {},
                NotificationEvent.QUEUE_COMPLETED,
                {"succeeded": 1, "failed": 0},
            ),
            (
                "notify_queue_paused",
                (),
                {"reason": "manual"},
                NotificationEvent.QUEUE_PAUSED,
                {"reason": "manual"},
            ),
            (
                "notify_queue_resumed",
                (),
                {"reason": "manual"},
                NotificationEvent.QUEUE_RESUMED,
                {"reason": "manual"},
            ),
        ]

        for method_name, args, kwargs, event, payload in cases:
            with self.subTest(method=method_name):
                webhook_manager = MagicMock()
                manager = NotificationManager(webhook_manager)

                getattr(manager, method_name)(*args, **kwargs)

                webhook_manager.notify.assert_called_once_with(event, payload)


class WebhookManagerTests(unittest.TestCase):
    def test_notify_queues_only_enabled_subscribed_webhooks(self):
        manager = WebhookManager()
        subscribed = WebhookConfig(
            "https://example.com/hook", events=[NotificationEvent.QUEUE_STARTED]
        )
        disabled = WebhookConfig(
            "https://example.com/disabled", events=[NotificationEvent.QUEUE_STARTED], enabled=False
        )
        manager.add_webhook(subscribed)
        manager.add_webhook(disabled)

        with patch.object(manager, "_start_worker") as start_worker:
            manager.notify(NotificationEvent.QUEUE_STARTED, {"count": 2})

        self.assertEqual(len(manager._pending), 1)
        self.assertIs(manager._pending[0][0], subscribed)
        self.assertEqual(manager._pending[0][1]["data"], {"count": 2})
        start_worker.assert_called_once()
        self.assertTrue(manager.remove_webhook(subscribed.url))
        self.assertFalse(manager.remove_webhook("https://missing.example"))

    def test_deliver_signs_payload_and_merges_custom_headers(self):
        manager = WebhookManager()
        webhook = WebhookConfig(
            "https://example.com/hook",
            secret="secret",
            headers={"X-Custom": "value"},
        )
        payload = {"event": "download_completed", "data": {"url": "https://example.com/file"}}
        client = MagicMock()
        client.__enter__.return_value = client

        with patch("httpx.Client", return_value=client):
            manager._deliver(webhook, payload)

        sent_headers = client.post.call_args.kwargs["headers"]
        expected_signature = hmac.new(
            b"secret", json.dumps(payload, separators=(",", ":")).encode(), hashlib.sha256
        ).hexdigest()
        self.assertEqual(sent_headers["X-Aurelia-Signature"], f"sha256={expected_signature}")
        self.assertEqual(sent_headers["X-Custom"], "value")
        client.post.return_value.raise_for_status.assert_called_once()

    def test_delivery_retries_then_succeeds(self):
        manager = WebhookManager()
        webhook = WebhookConfig("https://example.com/hook", retry_count=2, retry_delay=0)
        client = MagicMock()
        client.__enter__.return_value = client
        client.post.return_value.raise_for_status.side_effect = [RuntimeError("retry"), None]

        with (
            patch("httpx.Client", return_value=client),
            patch("download_manager.webhook.time.sleep") as sleep,
        ):
            manager._deliver(webhook, {"event": "test"})

        self.assertEqual(client.post.call_count, 2)
        sleep.assert_called_once_with(0)

    def test_delivery_stops_when_httpx_is_unavailable(self):
        manager = WebhookManager()
        webhook = WebhookConfig("https://example.com/hook")

        with (
            patch.dict(sys.modules, {"httpx": None}),
            self.assertLogs("download_manager.webhook", level="WARNING") as logs,
        ):
            manager._deliver(webhook, {"event": "test"})

        self.assertIn("httpx not available", logs.output[0])

    def test_delivery_logs_permanent_failure_after_retries(self):
        manager = WebhookManager()
        webhook = WebhookConfig("https://example.com/hook", retry_count=2, retry_delay=0)
        client = MagicMock()
        client.__enter__.return_value = client
        client.post.return_value.raise_for_status.side_effect = RuntimeError("rejected")

        with (
            patch("httpx.Client", return_value=client),
            patch("download_manager.webhook.time.sleep") as sleep,
            self.assertLogs("download_manager.webhook", level="ERROR") as logs,
        ):
            manager._deliver(webhook, {"event": "test"})

        self.assertEqual(client.post.call_count, 2)
        sleep.assert_called_once_with(0)
        self.assertIn("failed permanently", logs.output[-1])

    def test_local_handler_exception_does_not_skip_webhook_notification(self):
        webhook_manager = MagicMock()
        manager = NotificationManager(webhook_manager)

        def fail_handler(_event, _data):
            raise RuntimeError("local handler failed")

        manager.add_local_handler(fail_handler)
        with self.assertLogs("download_manager.webhook", level="WARNING"):
            manager.notify(NotificationEvent.DOWNLOAD_STARTED, url="https://example.com/file")

        webhook_manager.notify.assert_called_once_with(
            NotificationEvent.DOWNLOAD_STARTED, {"url": "https://example.com/file"}
        )

    def test_factory_builds_default_and_custom_event_config(self):
        default = create_webhook_config("https://example.com/default")
        custom = create_webhook_config(
            "https://example.com/custom", events=["queue_started"], timeout=3
        )

        self.assertEqual(
            default.events,
            [NotificationEvent.DOWNLOAD_COMPLETED, NotificationEvent.DOWNLOAD_FAILED],
        )
        self.assertEqual(custom.events, [NotificationEvent.QUEUE_STARTED])
        self.assertEqual(custom.timeout, 3)


if __name__ == "__main__":
    unittest.main()
