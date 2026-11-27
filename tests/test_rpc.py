import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from download_manager.models import DownloadQueue, DownloadStatus
from download_manager.rpc import RPCClient, RPCServer


class RPCClientTests(unittest.TestCase):
    def setUp(self):
        self.client = RPCClient(token="test-token")
        self.client._client = MagicMock()
        self.response = self.client._client.post.return_value

    def test_list_downloads_returns_json_rpc_result(self):
        downloads = [{"url": "https://example.com/file.zip"}]
        self.response.json.return_value = {"jsonrpc": "2.0", "id": 1, "result": downloads}

        self.assertEqual(self.client.list_downloads(), downloads)

    def test_command_returns_unwrapped_result_and_sends_auth(self):
        result = {"status": "queued"}
        self.response.json.return_value = {"jsonrpc": "2.0", "id": 1, "result": result}

        self.assertEqual(self.client.add_url("https://example.com/file.zip"), result)
        self.client._client.post.assert_called_once_with(
            "http://127.0.0.1:8766/rpc",
            json={
                "jsonrpc": "2.0",
                "method": "add_url",
                "params": {"url": "https://example.com/file.zip"},
                "id": 1,
            },
            headers={"X-Aurelia-Token": "test-token"},
        )

    def test_rpc_error_is_raised(self):
        self.response.json.return_value = {
            "jsonrpc": "2.0",
            "id": 1,
            "error": {"code": -32601, "message": "Method not found"},
        }

        with self.assertRaisesRegex(RuntimeError, "Method not found"):
            self.client.pause(0)


class RPCServerTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.queue = DownloadQueue(Path(self.directory.name) / "queue.json")
        self.queue.add_url("https://example.com/file.zip")
        self.manager = MagicMock()
        self.server = RPCServer(self.queue, self.manager, port=0, token="test-token")
        self.server.start()
        self.base_url = f"http://127.0.0.1:{self.server._server.server_port}"

    def tearDown(self):
        self.server.stop()
        self.directory.cleanup()

    def _post(self, payload, token="test-token", origin=None):
        headers = {"Content-Type": "application/json"}
        if token is not None:
            headers["X-Aurelia-Token"] = token
        if origin is not None:
            headers["Origin"] = origin
        req = Request(
            f"{self.base_url}/rpc",
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        return urlopen(req)

    def test_health_and_authenticated_list_downloads(self):
        with urlopen(f"{self.base_url}/health") as response:
            self.assertEqual(json.loads(response.read()), {"status": "ready"})

        with self._post({"jsonrpc": "2.0", "id": 1, "method": "list_downloads"}) as response:
            body = json.loads(response.read())
        self.assertEqual(body["result"][0]["url"], "https://example.com/file.zip")

    def test_rejects_missing_token_and_untrusted_origin(self):
        with self.assertRaises(HTTPError) as missing_token:
            self._post({"jsonrpc": "2.0", "id": 1, "method": "list_downloads"}, token=None)
        self.assertEqual(missing_token.exception.code, 403)

        with self.assertRaises(HTTPError) as untrusted_origin:
            self._post(
                {"jsonrpc": "2.0", "id": 1, "method": "list_downloads"},
                origin="https://attacker.example",
            )
        self.assertEqual(untrusted_origin.exception.code, 403)

    def test_reports_invalid_payload_and_unknown_method(self):
        request = Request(
            f"{self.base_url}/rpc",
            data=b"{invalid",
            headers={"X-Aurelia-Token": "test-token"},
            method="POST",
        )
        with self.assertRaises(HTTPError) as invalid_payload:
            urlopen(request)
        self.assertEqual(invalid_payload.exception.code, 400)

        with self.assertRaises(HTTPError) as unknown_method:
            self._post({"jsonrpc": "2.0", "id": 2, "method": "unknown"})
        self.assertEqual(unknown_method.exception.code, 404)

    def test_speed_limit_updates_manager_and_returns_result(self):
        with self._post(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "set_speed_limit",
                "params": {"kilobytes": 12},
            }
        ) as response:
            body = json.loads(response.read())

        self.assertEqual(body["result"], {"status": "ok", "speed_limit_bytes": 12 * 1024})
        self.manager.set_max_download_speed.assert_called_once_with(12 * 1024)

    def test_queue_controls_validate_indexes_and_report_stats(self):
        running = DownloadStatus("https://example.com/running", is_running=True, speed=4.0)
        queued = DownloadStatus("https://example.com/queued")
        complete = DownloadStatus("https://example.com/complete", is_complete=True)
        failed = DownloadStatus("https://example.com/failed", error="failed")
        self.queue.items = [running, queued, complete, failed]

        self.assertEqual(
            self.server._rpc_get_queue_stats(),
            {
                "total": 4,
                "active": 1,
                "queued": 1,
                "complete": 1,
                "failed": 1,
                "throughput": 4.0,
            },
        )
        self.assertEqual(self.server._rpc_get_status(index=0)["url"], running.url)
        self.assertEqual(self.server._rpc_get_status(index=99)["status"], "error")
        self.assertEqual(self.server._rpc_pause(index=0), {"status": "paused"})
        self.assertTrue(running.is_paused)
        self.assertEqual(self.server._rpc_resume(index=0), {"status": "resumed"})
        self.assertEqual(self.server._rpc_remove(index=0), {"status": "removed"})
        self.assertEqual(self.server._rpc_pause(index=99)["status"], "error")
        self.assertEqual(self.server._rpc_resume(index=99)["status"], "error")
        self.assertEqual(self.server._rpc_remove(index=99)["status"], "error")
        self.assertEqual(self.server._rpc_pause_all(), {"status": "all_paused"})
        self.assertEqual(self.server._rpc_resume_all(), {"status": "all_resumed"})
        self.assertTrue(self.server._is_extension_origin("chrome-extension://id"))
        self.assertFalse(self.server._is_extension_origin(None))
        self.assertFalse(self.server._is_authorized("wrong-token"))


if __name__ == "__main__":
    unittest.main()
