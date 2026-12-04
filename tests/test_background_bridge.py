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

"""The capture bridge has to survive being backgrounded.

The browser extension talks to a detached service process, so nothing inside the
window would notice if that process died or if its port were still held by the
instance that is shutting down. These tests cover both halves: the service
refuses to exit over a taken port, and the window puts it back when it is gone.
"""

from __future__ import annotations

import os
import tempfile
import threading
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from download_manager import browser_service
from download_manager.browser_bridge import BrowserCaptureServer
from download_manager.browser_service import _bind_when_possible


class IsRunningTests(unittest.TestCase):
    def test_reports_false_before_start(self):
        self.assertFalse(BrowserCaptureServer(port=0).is_running)

    def test_reports_true_while_serving(self):
        bridge = BrowserCaptureServer(lambda url, fmt=None: None, port=0)
        bridge.start()
        try:
            self.assertTrue(bridge.is_running)
        finally:
            bridge.stop()

    def test_reports_false_again_after_stop(self):
        bridge = BrowserCaptureServer(lambda url, fmt=None: None, port=0)
        bridge.start()
        bridge.stop()
        self.assertFalse(bridge.is_running)


class BindRetryTests(unittest.TestCase):
    def test_binds_immediately_when_the_port_is_free(self):
        bridge = BrowserCaptureServer(lambda url, fmt=None: None, port=0)
        shutdown = threading.Event()
        try:
            _bind_when_possible(bridge, shutdown)
            self.assertTrue(bridge.is_running)
        finally:
            bridge.stop()

    def test_retries_until_the_port_frees_up(self):
        """A service that exits on a taken port is a dead extension."""
        bridge = BrowserCaptureServer(lambda url, fmt=None: None, port=0)
        shutdown = threading.Event()
        attempts = {"count": 0}

        def flaky_start() -> None:
            attempts["count"] += 1
            if attempts["count"] < 3:
                raise OSError(10048, "address already in use")
            BrowserCaptureServer.start(bridge)

        with (
            patch.object(bridge, "start", side_effect=flaky_start),
            patch.object(browser_service, "bridge_is_running", return_value=False),
            patch.object(browser_service, "BIND_RETRY_SECONDS", 0),
            patch.object(browser_service.logger, "warning"),
        ):
            _bind_when_possible(bridge, shutdown)

        self.assertEqual(attempts["count"], 3)
        self.assertTrue(bridge.is_running)
        bridge.stop()

    def test_gives_up_when_another_bridge_answers(self):
        """Two services are not a failure; respawning one would be."""
        bridge = BrowserCaptureServer(lambda url, fmt=None: None, port=0)
        shutdown = threading.Event()
        with (
            patch.object(bridge, "start", side_effect=OSError(10048, "in use")),
            patch.object(browser_service, "bridge_is_running", return_value=True),
        ):
            _bind_when_possible(bridge, shutdown)
        self.assertFalse(bridge.is_running)

    def test_stops_retrying_once_shutdown_is_requested(self):
        bridge = BrowserCaptureServer(lambda url, fmt=None: None, port=0)
        shutdown = threading.Event()
        shutdown.set()
        with patch.object(bridge, "start", side_effect=OSError(10048, "in use")) as start:
            _bind_when_possible(bridge, shutdown)
        start.assert_not_called()


class OpenDesktopAppTests(unittest.TestCase):
    def test_launches_the_application_module_in_development(self):
        with (
            patch.object(browser_service.sys, "frozen", False, create=True),
            patch.object(browser_service.subprocess, "Popen") as popen,
        ):
            self.assertTrue(browser_service.open_desktop_app())

        command = popen.call_args.args[0]
        self.assertEqual(command, [browser_service.sys.executable, "-m", "download_manager"])
        self.assertEqual(popen.call_args.kwargs["stdin"], browser_service.subprocess.DEVNULL)


class WatchdogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        from download_manager.ui.main_window import DownloadWindow
        from download_manager.ui.theme import set_scale_factor

        set_scale_factor(1.0)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.window = DownloadWindow(queue_path=os.path.join(self.directory.name, "queue.json"))
        self.addCleanup(self.window.close)

    def test_healthy_bridge_is_left_alone(self):
        with (
            patch("download_manager.ui.main_window.bridge_is_running", return_value=True),
            patch("download_manager.ui.main_window.start_background_bridge") as start,
        ):
            self.window._ensure_bridge()
        start.assert_not_called()
        self.assertEqual(self.window._bridge_misses, 0)

    def test_missing_bridge_is_started_again(self):
        with (
            patch("download_manager.ui.main_window.bridge_is_running", return_value=False),
            patch("download_manager.ui.main_window.start_background_bridge") as start,
        ):
            self.window._ensure_bridge()
        start.assert_called_once()

    def test_restart_attempts_are_capped(self):
        with (
            patch("download_manager.ui.main_window.bridge_is_running", return_value=False),
            patch("download_manager.ui.main_window.start_background_bridge") as start,
        ):
            for _ in range(10):
                self.window._ensure_bridge()
        self.assertEqual(start.call_count, 3)

    def test_a_recovered_bridge_resets_the_backoff(self):
        with patch("download_manager.ui.main_window.start_background_bridge"):
            with patch("download_manager.ui.main_window.bridge_is_running", return_value=False):
                self.window._ensure_bridge()
                self.window._ensure_bridge()
            with patch("download_manager.ui.main_window.bridge_is_running", return_value=True):
                self.window._ensure_bridge()
            self.assertEqual(self.window._bridge_misses, 0)
            with patch("download_manager.ui.main_window.bridge_is_running", return_value=False):
                self.window._ensure_bridge()
        self.assertEqual(self.window._bridge_misses, 1)

    def test_probe_runs_off_the_gui_thread(self):
        """The window is usually in the tray; a blocking probe would freeze it."""
        gui_thread = threading.current_thread()
        seen: list[threading.Thread] = []

        def record(*args: object, **kwargs: object) -> None:
            seen.append(threading.current_thread())

        with (
            patch("download_manager.ui.main_window.bridge_is_running", side_effect=record),
            patch("download_manager.ui.main_window.start_background_bridge"),
        ):
            self.window._check_bridge_alive()
            for _ in range(200):
                if seen:
                    break
                threading.Event().wait(0.01)

        self.assertTrue(seen, "the probe never ran")
        self.assertIsNot(seen[0], gui_thread)

    def test_bridge_watchdog_does_not_run_overlapping_probes(self):
        entered = threading.Event()
        release = threading.Event()
        finished = threading.Event()
        calls = []

        def slow_probe(*args: object, **kwargs: object) -> bool:
            calls.append(threading.current_thread())
            entered.set()
            release.wait(1)
            finished.set()
            return True

        with patch("download_manager.ui.main_window.bridge_is_running", side_effect=slow_probe):
            self.window._check_bridge_alive()
            self.assertTrue(entered.wait(1))
            self.window._check_bridge_alive()
            release.set()
            self.assertTrue(finished.wait(1))

        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
