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

"""The handover between the bridge process and the running window.

The bridge is separate so capture works with the window closed. These tests pin
the two halves of the bargain: while a window is alive it takes the capture, and
when it is not the service downloads by itself. Getting this wrong in either
direction is user-visible -- a capture nobody sees, or the same file downloaded
twice.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from download_manager import capture_inbox


class InboxTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        patcher = patch.object(capture_inbox, "inbox_dir", return_value=Path(self.directory.name))
        patcher.start()
        self.addCleanup(patcher.stop)


class PublishAndDrainTests(InboxTestCase):
    def test_a_published_capture_comes_back_unchanged(self):
        capture_inbox.publish_capture("https://example.com/a.mp4", "137")
        self.assertEqual(
            capture_inbox.drain_captures(),
            [capture_inbox.CaptureRequest("https://example.com/a.mp4", "137")],
        )

    def test_the_chosen_version_travels_with_the_capture(self):
        """The whole point of the handover is not losing the rendition."""
        capture_inbox.publish_capture("https://example.com/a.mp4", "137 - 1080p")
        self.assertEqual(capture_inbox.drain_captures()[0].media_format, "137 - 1080p")

    def test_audio_capture_preserves_mp3_conversion_profile(self):
        capture_inbox.publish_capture(
            "https://youtube.com/watch?v=example",
            "140+bestaudio/best",
            "mp3",
            "192k",
        )
        capture = capture_inbox.drain_captures()[0]
        self.assertEqual(capture.convert_profile, "mp3")
        self.assertEqual(capture.convert_quality, "192k")

    def test_a_capture_with_no_version_arrives_with_an_empty_one(self):
        capture_inbox.publish_capture("https://example.com/a.zip")
        self.assertEqual(capture_inbox.drain_captures()[0].media_format, "")

    def test_captures_arrive_in_the_order_they_were_sent(self):
        for index in range(4):
            capture_inbox.publish_capture(f"https://example.com/{index}.zip")
            time.sleep(0.001)
        urls = [capture.url for capture in capture_inbox.drain_captures()]
        self.assertEqual(urls, [f"https://example.com/{index}.zip" for index in range(4)])

    def test_draining_collects_a_capture_exactly_once(self):
        capture_inbox.publish_capture("https://example.com/a.zip")
        self.assertEqual(len(capture_inbox.drain_captures()), 1)
        self.assertEqual(capture_inbox.drain_captures(), [])

    def test_the_inbox_is_emptied_so_nothing_replays(self):
        capture_inbox.publish_capture("https://example.com/a.zip")
        capture_inbox.drain_captures()
        leftovers = [p.name for p in Path(self.directory.name).iterdir()]
        self.assertEqual(leftovers, [])

    def test_a_drain_respects_its_limit(self):
        for index in range(5):
            capture_inbox.publish_capture(f"https://example.com/{index}.zip")
            time.sleep(0.001)
        self.assertEqual(len(capture_inbox.drain_captures(limit=2)), 2)
        self.assertEqual(len(capture_inbox.drain_captures()), 3)

    def test_nothing_to_collect_is_not_an_error(self):
        self.assertEqual(capture_inbox.drain_captures(), [])

    def test_a_missing_inbox_directory_is_not_an_error(self):
        Path(self.directory.name).rmdir()
        self.assertEqual(capture_inbox.drain_captures(), [])


class DamagedCaptureTests(InboxTestCase):
    """One bad file must not stop the good ones, or repeat forever."""

    def _write(self, name: str, body: str) -> Path:
        path = Path(self.directory.name) / name
        path.write_text(body, encoding="utf-8")
        return path

    def test_a_corrupt_file_is_discarded_rather_than_raising(self):
        self._write("capture-0001.json", "{not json")
        capture_inbox.publish_capture("https://example.com/good.zip")
        self.assertEqual(
            [capture.url for capture in capture_inbox.drain_captures()],
            ["https://example.com/good.zip"],
        )

    def test_a_discard_is_permanent(self):
        self._write("capture-0001.json", "{not json")
        capture_inbox.drain_captures()
        self.assertEqual(capture_inbox.drain_captures(), [])

    def test_a_capture_with_no_url_is_discarded(self):
        self._write("capture-0001.json", json.dumps({"media_format": "137"}))
        self.assertEqual(capture_inbox.drain_captures(), [])

    def test_a_half_written_file_does_not_block_its_neighbour(self):
        capture_inbox.publish_capture("https://example.com/first.zip")
        self._write("capture-000000000000000000000002.json", "")
        capture_inbox.publish_capture("https://example.com/last.zip")
        urls = [capture.url for capture in capture_inbox.drain_captures()]
        self.assertIn("https://example.com/first.zip", urls)
        self.assertIn("https://example.com/last.zip", urls)

    def test_unrelated_files_are_left_alone(self):
        keep = self._write("notes.txt", "not a capture")
        capture_inbox.publish_capture("https://example.com/a.zip")
        capture_inbox.drain_captures()
        self.assertTrue(keep.exists())

    def test_a_staging_file_is_never_collected(self):
        """The publisher's temp file is not a capture and must not be read as one."""
        self._write(".capture-000000000000000000000001.json.partial", '{"url": "x"}')
        self.assertEqual(capture_inbox.drain_captures(), [])


class InboxBoundTests(InboxTestCase):
    def test_the_inbox_is_bounded_when_nothing_collects_it(self):
        """An unattended inbox would otherwise grow for as long as the machine is on."""
        for index in range(capture_inbox.MAX_INBOX_ENTRIES + 25):
            capture_inbox.publish_capture(f"https://example.com/{index}.zip")
            time.sleep(0.0005)
        pending = len(capture_inbox.drain_captures(limit=1000))
        self.assertLessEqual(pending, capture_inbox.MAX_INBOX_ENTRIES + 1)


class HeartbeatTests(InboxTestCase):
    def test_a_window_that_has_just_beaten_is_alive(self):
        capture_inbox.touch_heartbeat()
        self.assertTrue(capture_inbox.window_is_alive())

    def test_no_beat_at_all_means_nobody_is_home(self):
        self.assertFalse(capture_inbox.window_is_alive())

    def test_a_stale_beat_means_the_window_is_gone(self):
        """A wedged window must not hold captures it will never collect."""
        capture_inbox.touch_heartbeat()
        time.sleep(capture_inbox.HEARTBEAT_MAX_AGE_SECONDS + 0.15)
        self.assertFalse(capture_inbox.window_is_alive())

    def test_a_corrupt_beat_reads_as_absent(self):
        (Path(self.directory.name) / "window-alive.json").write_text("nope", encoding="utf-8")
        self.assertFalse(capture_inbox.window_is_alive())

    def test_the_beat_is_not_collected_as_a_capture(self):
        capture_inbox.touch_heartbeat()
        self.assertEqual(capture_inbox.drain_captures(), [])


class ServiceHandoverTests(unittest.TestCase):
    """The service takes a capture only when no window will."""

    class _Manager:
        def __init__(self) -> None:
            self.calls: list[tuple[str, dict[str, object]]] = []

        def download(self, url: str, **kwargs: object) -> str:
            self.calls.append((url, kwargs))
            return url

    def setUp(self) -> None:
        from download_manager.browser_service import dispatch_capture

        self.dispatch = dispatch_capture
        self.manager = self._Manager()
        self.published: list[tuple[str, str | None]] = []

    def _publish(self, url: str, media_format: str | None = None) -> None:
        self.published.append((url, media_format))

    def test_a_live_window_is_given_the_capture_instead(self):
        route = self.dispatch(
            "https://example.com/a.mp4",
            "137",
            self.manager,
            alive=lambda: True,
            publish=self._publish,
        )
        self.assertEqual(route, "window")
        self.assertEqual(self.published, [("https://example.com/a.mp4", "137")])
        self.assertEqual(self.manager.calls, [])

    def test_a_closed_window_parks_the_capture_for_the_next_one(self):
        """The service never downloads on its own.

        A capture taken while the window is closed is published to the inbox and
        waits there. When the window opens it collects them and asks the user
        before downloading, which is what stops last week's links from resuming
        by themselves.
        """
        route = self.dispatch(
            "https://example.com/a.mp4",
            "137",
            self.manager,
            alive=lambda: False,
            publish=self._publish,
        )
        self.assertEqual(route, "service")
        self.assertEqual(self.published, [("https://example.com/a.mp4", "137")])
        self.assertEqual(self.manager.calls, [])

    def test_the_version_travels_on_both_routes(self):
        self.dispatch(
            "https://example.com/a.mp4",
            "137 - 1080p",
            self.manager,
            alive=lambda: True,
            publish=self._publish,
        )
        self.assertEqual(self.published[0][1], "137 - 1080p")
        self.dispatch(
            "https://example.com/a.mp4",
            "137 - 1080p",
            self.manager,
            alive=lambda: False,
            publish=self._publish,
        )
        # The version is carried in the inbox payload on both routes; the
        # service route no longer reaches the manager at all.
        self.assertEqual(self.published[1][1], "137 - 1080p")
        self.assertEqual(self.manager.calls, [])

    def test_failed_publication_is_rejected_so_the_browser_keeps_its_copy(self):
        """A failed inbox write must not produce a success response to Chrome."""

        def boom(url: str, media_format: str | None = None) -> None:
            raise OSError("disk gone")

        route = self.dispatch(
            "https://example.com/a.mp4",
            "137",
            self.manager,
            alive=lambda: True,
            publish=boom,
        )
        self.assertEqual(route, "rejected")
        self.assertEqual(self.manager.calls, [])

    def test_stale_capture_is_rejected_before_publication(self):
        with patch("download_manager.browser_service.CaptureRegistry") as registry_class:
            registry_class.return_value.is_event_allowed.return_value = False
            route = self.dispatch(
                "https://example.com/old.zip",
                None,
                self.manager,
                alive=lambda: True,
                publish=self._publish,
                browser_download_id="old-id",
                start_time="2025-01-01T00:00:00Z",
                state="in_progress",
            )

        self.assertEqual(route, "rejected")
        self.assertEqual(self.published, [])

    def test_the_default_route_asks_the_heartbeat(self):
        """The production path has to consult the real heartbeat, not a constant."""
        from download_manager.browser_service import dispatch_capture
        from download_manager.capture_inbox import publish_capture, window_is_alive

        defaults = dispatch_capture.__kwdefaults__ or {}
        self.assertIs(defaults["alive"], window_is_alive)
        self.assertIs(defaults["publish"], publish_capture)


class WindowCollectionTests(unittest.TestCase):
    """The window turns a published capture into an item it can show."""

    @classmethod
    def setUpClass(cls) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        from download_manager.capture_registry import CaptureRegistry
        from download_manager.ui.main_window import DownloadWindow

        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.drain = patch("download_manager.ui.main_window.drain_captures").start()
        self.addCleanup(patch.stopall)
        self.beat = patch("download_manager.ui.main_window.touch_heartbeat").start()
        self.window = DownloadWindow(queue_path=os.path.join(self.directory.name, "queue.json"))
        self.window._capture_registry = CaptureRegistry(
            os.path.join(self.directory.name, "capture.sqlite")
        )
        self.window._capture_registry.set_capture_enabled(True, 1_767_000_000)
        self.window.config_manager = _StubConfig()
        self.addCleanup(self.window.close)
        # Starting is asserted rather than performed: a real start would put a
        # request on the wire, and these tests are about the handover.
        self.started: list[int] = []
        self.window._start_auto_items = lambda: self.started.append(1)  # type: ignore[method-assign]
        self.drain.return_value = []

    def test_browser_event_replay_is_registered_once(self):
        from download_manager.capture_inbox import CaptureRequest

        event = CaptureRequest(
            "https://example.com/a.mp4",
            "137",
            browser_download_id="77",
            start_time="2026-11-22T12:00:00Z",
            state="in_progress",
        )
        self.drain.return_value = [event, event]
        self.window._collect_browser_captures()
        self.window._collect_browser_captures()
        self.assertEqual(len(self.window.queue.items), 1)

    def test_old_browser_event_is_not_queued(self):
        from download_manager.capture_inbox import CaptureRequest

        self.drain.return_value = [
            CaptureRequest(
                "https://example.com/old.mp4",
                "",
                browser_download_id="78",
                start_time="2025-11-22T12:00:00Z",
                state="in_progress",
            )
        ]
        self.window._collect_browser_captures()
        self.assertEqual(self.window.queue.items, [])

    def test_a_capture_becomes_a_queue_item(self):
        from download_manager.capture_inbox import CaptureRequest

        self.drain.return_value = [CaptureRequest("https://example.com/a.mp4", "137")]
        self.window._collect_browser_captures()
        self.assertEqual(len(self.window.queue.items), 1)
        self.assertEqual(self.window.queue.items[0].url, "https://example.com/a.mp4")

    def test_the_chosen_version_is_kept_on_the_item(self):
        from download_manager.capture_inbox import CaptureRequest

        self.drain.return_value = [CaptureRequest("https://example.com/a.mp4", "137 - 1080p")]
        self.window._collect_browser_captures()
        self.assertEqual(self.window.queue.items[0].media_format, "137 - 1080p")

    def test_the_panel_opens_for_the_capture(self):
        from download_manager.capture_inbox import CaptureRequest

        self.drain.return_value = [CaptureRequest("https://example.com/a.mp4", "137")]
        self.window._collect_browser_captures()
        assert self.window._download_popup is not None
        self.assertTrue(self.window._download_popup.isVisible())
        self.assertIn("137", self.window._download_popup.version_label.text())

    def test_the_capture_starts_itself_when_auto_start_is_on(self):
        from download_manager.capture_inbox import CaptureRequest

        self.window.config_manager = _StubConfig({"features.auto_start_downloads": True})
        self.drain.return_value = [CaptureRequest("https://example.com/a.mp4", "137")]
        self.window._collect_browser_captures()
        self.assertTrue(self.window.queue.items[0].auto_start)

    def test_the_capture_waits_when_auto_start_is_off(self):
        from download_manager.capture_inbox import CaptureRequest

        self.window.config_manager = _StubConfig({"features.auto_start_downloads": False})
        self.drain.return_value = [CaptureRequest("https://example.com/a.mp4", "137")]
        with (
            patch.object(self.window, "isVisible", return_value=True),
            patch.object(self.window, "isMinimized", return_value=False),
        ):
            self.window._collect_browser_captures()
        self.assertFalse(self.window.queue.items[0].auto_start)

    def test_background_capture_starts_when_global_auto_start_is_off(self):
        from download_manager.capture_inbox import CaptureRequest

        self.window.config_manager = _StubConfig({"features.auto_start_downloads": False})
        self.drain.return_value = [CaptureRequest("https://example.com/background.mp4", "137")]
        with (
            patch.object(self.window, "isVisible", return_value=True),
            patch.object(self.window, "isMinimized", return_value=True),
        ):
            self.window._collect_browser_captures()

        self.assertTrue(self.window.queue.items[0].auto_start)
        self.assertEqual(self.started, [1])

    def test_flagged_items_start_even_when_general_auto_start_is_off(self):
        self.window.config_manager = _StubConfig({"features.auto_start_downloads": False})
        self.window.queue.add_url("https://example.com/flagged.zip", auto_start=True)
        with patch("download_manager.ui.main_window.threading.Thread") as thread_cls:
            type(self.window)._start_auto_items(self.window)

        thread_cls.assert_called_once()
        thread_cls.return_value.start.assert_called_once_with()

    def test_the_latest_capture_is_the_one_the_panel_follows(self):
        from download_manager.capture_inbox import CaptureRequest

        self.drain.return_value = [
            CaptureRequest("https://example.com/first.mp4", "137"),
            CaptureRequest("https://example.com/second.mp4", "138"),
        ]
        self.window._collect_browser_captures()
        popup = self.window._download_popup
        assert popup is not None
        self.assertEqual(popup.tracked_item().url, "https://example.com/second.mp4")

    def test_a_rejected_link_does_not_take_the_panel_down_with_it(self):
        from download_manager.capture_inbox import CaptureRequest

        self.drain.return_value = [
            CaptureRequest("file:///etc/passwd", ""),
            CaptureRequest("https://example.com/good.mp4", "137"),
        ]
        self.window._collect_browser_captures()
        assert self.window._download_popup is not None
        self.assertEqual(
            self.window._download_popup.tracked_item().url, "https://example.com/good.mp4"
        )

    def test_an_empty_tick_changes_nothing(self):
        self.drain.return_value = []
        self.window._collect_browser_captures()
        self.assertEqual(self.window.queue.items, [])
        self.assertIsNone(self.window._download_popup)

    def test_the_window_announces_itself_on_every_tick(self):
        """Without the beat the service downloads by itself and the panel never appears."""
        self.window._refresh_running_queue()
        self.assertTrue(self.beat.called)

    def test_a_collected_capture_is_started_once(self):
        from download_manager.capture_inbox import CaptureRequest

        self.window.config_manager = _StubConfig({"features.auto_start_downloads": True})
        self.drain.return_value = [CaptureRequest("https://example.com/a.mp4", "137")]
        self.window._collect_browser_captures()
        self.assertEqual(len(self.started), 1)

    def test_an_empty_tick_does_not_start_anything(self):
        self.window.config_manager = _StubConfig({"features.auto_start_downloads": True})
        self.window._collect_browser_captures()
        self.assertEqual(self.started, [])


class _StubConfig:
    """Answers configuration lookups from memory, never from the user's file.

    Automatic start defaults to off here. These tests are about the handover, and
    a real start would put a request on the wire.
    """

    def __init__(self, values: dict[str, object] | None = None) -> None:
        self._values = values or {}

    def get(self, key: str, default: object = None) -> object:
        if key == "features.auto_start_downloads":
            return self._values.get(key, False)
        return self._values.get(key, default)

    def set(self, key: str, value: object) -> None:
        self._values[key] = value

    def save(self) -> None:
        return None


if __name__ == "__main__":
    unittest.main()
