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

"""The compact panel that appears once a rendition has been chosen.

Choosing a version is the moment the user is watching the screen, so that is
where Start, progress and pause/resume have to be. These tests pin what the
panel shows in each state and, just as importantly, which control is *not*
offered: a button that duplicates another one is how the wrong download gets
paused.
"""

from __future__ import annotations

import json
import os
import unittest
from pathlib import Path
from typing import Any, ClassVar, cast
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from download_manager.i18n import tr
from download_manager.models import DownloadStatus
from download_manager.ui.download_popup import DownloadPopup

ROOT = Path(__file__).resolve().parents[1]
CATALOGS = ROOT / "download_manager" / "i18n" / "translations"

_app = QApplication.instance() or QApplication([])


class PopupStateTests(unittest.TestCase):
    def setUp(self) -> None:
        from download_manager.ui.theme import set_scale_factor

        set_scale_factor(1.0)
        self.popup = DownloadPopup()
        self.addCleanup(self.popup.close)
        self.status = DownloadStatus(
            url="https://example.com/video.mp4",
            media_format="137 - 1080p",
            total_size=1000,
        )

    def test_tracks_the_item_it_is_given(self):
        self.popup.track(self.status)
        self.assertIs(self.popup.tracked_item(), self.status)

    def test_progress_refreshes_four_times_per_second(self):
        self.assertEqual(self.popup._refresh_timer.interval(), 250)

    def test_nothing_tracked_before_a_download_is_chosen(self):
        self.assertIsNone(self.popup.tracked_item())

    def test_chosen_version_is_shown(self):
        self.popup.track(self.status)
        self.assertIn("1080p", self.popup.version_label.text())

    def test_automatic_version_says_so_rather_than_being_blank(self):
        status = DownloadStatus(url="https://example.com/file.zip")
        self.popup.track(status)
        self.assertNotEqual(self.popup.version_label.text(), "")
        self.assertIn(tr("popup.version"), self.popup.version_label.text())

    def test_name_falls_back_to_the_url_when_no_file_yet(self):
        status = DownloadStatus(url="https://example.com/archive.tar.gz")
        self.popup.track(status)
        self.assertEqual(self.popup.heading.text(), "archive.tar.gz")

    def test_progress_prefers_the_reported_percentage(self):
        status = DownloadStatus(url="https://example.com/a.zip", percent_complete=42.0)
        self.popup.track(status)
        self.assertEqual(self.popup.progress.value(), 42)

    def test_progress_is_derived_when_only_byte_counts_are_known(self):
        status = DownloadStatus(url="https://example.com/a.zip", total_size=200, downloaded=50)
        self.popup.track(status)
        self.assertEqual(self.popup.progress.value(), 25)

    def test_progress_is_clamped(self):
        status = DownloadStatus(url="https://example.com/a.zip", percent_complete=140.0)
        self.popup.track(status)
        self.assertEqual(self.popup.progress.value(), 100)

    def test_completed_download_reads_one_hundred_percent(self):
        status = DownloadStatus(url="https://example.com/a.zip", is_complete=True)
        self.popup.track(status)
        self.assertEqual(self.popup.progress.value(), 100)

    def test_completed_download_has_a_footer_close_button(self):
        dismissed = []
        self.popup.dismissed.connect(lambda: dismissed.append(True))
        self.popup.track(DownloadStatus(url="https://example.com/done.zip", is_complete=True))
        self.popup.show()
        self.assertTrue(self.popup.close_completed_button.isVisible())
        self.popup.close_completed_button.click()
        self.assertFalse(self.popup.isVisible())
        self.assertEqual(dismissed, [True])
        self.assertEqual(self.popup.detail_label.text(), tr("popup.complete"))

    def test_conversion_is_reported_separately_from_the_transfer(self):
        status = DownloadStatus(
            url="https://example.com/a.zip",
            is_complete=True,
            conversion_state="converting",
        )
        self.popup.track(status)
        self.assertEqual(self.popup.detail_label.text(), tr("popup.converting"))

    def test_mp3_conversion_running_state_is_not_reported_complete(self):
        status = DownloadStatus(
            url="https://example.com/a.webm",
            is_complete=False,
            is_running=True,
            percent_complete=100.0,
            conversion_state="running",
        )
        self.popup.track(status)
        self.assertFalse(status.is_complete)
        self.assertEqual(self.popup.detail_label.text(), tr("popup.converting"))

    def test_failure_shows_the_reason(self):
        status = DownloadStatus(url="https://example.com/a.zip", error="connection reset")
        self.popup.track(status)
        self.assertIn("connection reset", self.popup.detail_label.text())

    def test_transferred_amount_is_shown_while_paused(self):
        from download_manager.progress import format_bytes

        status = DownloadStatus(
            url="https://example.com/a.zip",
            total_size=2048,
            downloaded=1024,
            is_paused=True,
        )
        self.popup.track(status)
        detail = self.popup.detail_label.text()
        self.assertIn(format_bytes(1024), detail)
        self.assertIn(format_bytes(2048), detail)

    def test_speed_and_estimate_appear_only_while_running(self):
        from download_manager.progress import format_speed_full

        running = DownloadStatus(
            url="https://example.com/a.zip",
            total_size=2048,
            downloaded=1024,
            is_running=True,
            speed=1024.0,
            eta_seconds=1.0,
        )
        self.popup.track(running)
        self.assertIn(format_speed_full(1024.0), self.popup.detail_label.text())
        self.assertEqual(self.popup._metric_speed[1].text(), tr("popup.metric_speed"))
        self.assertEqual(self.popup._metric_speed[2].text(), format_speed_full(1024.0))
        self.assertEqual(self.popup.state_badge.text(), tr("row.state.running"))
        self.assertTrue(self.popup.detail_label.isHidden())

    def test_long_url_is_elided_but_kept_available(self):
        url = "https://example.com/" + ("long-path-segment-" * 12) + "archive.zip"
        self.popup.resize(460, 320)
        self.popup.track(DownloadStatus(url=url))
        self.popup.show()
        _app.processEvents()

        self.assertNotEqual(self.popup.url_label.text(), url)
        self.assertEqual(self.popup.url_label.toolTip(), url)
        self.assertEqual(self.popup.url_label.accessibleDescription(), url)

    def test_stalled_transfer_does_not_claim_a_speed(self):
        status = DownloadStatus(
            url="https://example.com/a.zip", total_size=2048, is_running=True, speed=0.0
        )
        self.popup.track(status)
        self.assertNotIn("/s", self.popup.detail_label.text())

    def test_resume_capability_is_reported_as_yes_no_or_unknown(self):
        for value, expected in (
            (True, tr("confirmation.resume_yes")),
            (False, tr("confirmation.resume_no")),
            (None, tr("confirmation.unknown")),
        ):
            with self.subTest(value=value):
                status = DownloadStatus(
                    url="https://example.com/a.zip",
                    metadata={"resume_supported": value},
                )
                self.popup.track(status)
                self.assertEqual(self.popup._metric_resume[2].text(), expected)


class PopupControlTests(unittest.TestCase):
    def setUp(self) -> None:
        self.popup = DownloadPopup()
        # Visibility is asked about a lot below, and an unshown window reports
        # every child as hidden.
        self.popup.show()
        self.addCleanup(self.popup.close)
        self.events: list[str] = []
        self.popup.start_requested.connect(lambda: self.events.append("start"))
        self.popup.pause_requested.connect(lambda: self.events.append("pause"))
        self.popup.resume_requested.connect(lambda: self.events.append("resume"))
        self.popup.cancel_requested.connect(lambda: self.events.append("cancel"))

    def test_start_is_offered_while_the_item_waits(self):
        self.popup.track(DownloadStatus(url="https://example.com/a.zip"))
        self.assertTrue(self.popup.start_button.isVisible())

    def test_start_is_hidden_while_a_transfer_runs(self):
        """A second Start beside Pause would be one click too many."""
        self.popup.track(DownloadStatus(url="https://example.com/a.zip", is_running=True))
        self.assertFalse(self.popup.start_button.isVisible())

    def test_start_is_hidden_once_complete(self):
        self.popup.track(DownloadStatus(url="https://example.com/a.zip", is_complete=True))
        self.assertFalse(self.popup.start_button.isVisible())

    def test_a_failed_download_still_offers_a_way_forward(self):
        """Hiding both Start and Pause left a failure with nothing but Cancel."""
        status = DownloadStatus(url="https://example.com/a.zip", error="connection reset")
        self.popup.track(status)
        self.assertTrue(self.popup.start_button.isVisible())

    def test_a_failed_download_offers_it_as_a_retry(self):
        status = DownloadStatus(url="https://example.com/a.zip", error="connection reset")
        self.popup.track(status)
        self.assertEqual(self.popup.start_button.text(), tr("button.retry"))

    def test_an_unstarted_download_is_labelled_start_not_retry(self):
        self.popup.track(DownloadStatus(url="https://example.com/a.zip"))
        self.assertEqual(self.popup.start_button.text(), tr("button.start"))

    def test_a_failed_download_needs_no_cancel(self):
        """It has already stopped, and a Cancel would only remove the record."""
        status = DownloadStatus(url="https://example.com/a.zip", error="connection reset")
        self.popup.track(status)
        self.assertFalse(self.popup.cancel_button.isVisible())

    def test_a_failed_download_offers_no_pause(self):
        status = DownloadStatus(url="https://example.com/a.zip", error="connection reset")
        self.popup.track(status)
        self.assertFalse(self.popup.pause_button.isVisible())

    def test_pause_is_hidden_before_the_download_starts(self):
        self.popup.track(DownloadStatus(url="https://example.com/a.zip"))
        self.assertFalse(self.popup.pause_button.isVisible())

    def test_pause_click_asks_for_a_pause(self):
        self.popup.track(DownloadStatus(url="https://example.com/a.zip", is_running=True))
        self.popup.pause_button.click()
        self.assertEqual(self.events, ["pause"])

    def test_the_same_button_asks_for_a_resume_once_paused(self):
        """One control that changes meaning, instead of two that swap places."""
        status = DownloadStatus(url="https://example.com/a.zip", is_running=True)
        self.popup.track(status)
        self.popup.pause_button.click()
        status.is_running = False
        status.is_paused = True
        self.popup.refresh()
        self.assertEqual(self.popup.pause_button.text(), tr("button.resume"))
        self.popup.pause_button.click()
        self.assertEqual(self.events, ["pause", "resume"])

    def test_cancel_click_asks_for_a_cancel(self):
        self.popup.track(DownloadStatus(url="https://example.com/a.zip", is_running=True))
        self.popup.cancel_button.click()
        self.assertEqual(self.events, ["cancel"])

    def test_close_button_dismisses_without_restoring_the_dashboard(self):
        self.popup.track(DownloadStatus(url="https://example.com/a.zip", is_running=True))
        self.popup.close_button.click()
        self.assertFalse(self.popup.isVisible())
        self.assertEqual(self.events, [])

    def test_minimize_button_minimizes_the_panel(self):
        self.popup.track(DownloadStatus(url="https://example.com/a.zip", is_running=True))
        self.popup.minimize_button.click()
        _app.processEvents()
        self.assertTrue(self.popup.isMinimized())

    def test_cancel_is_hidden_once_the_download_is_complete(self):
        self.popup.track(DownloadStatus(url="https://example.com/a.zip", is_complete=True))
        self.assertFalse(self.popup.cancel_button.isVisible())

    def test_panel_is_nonmodal_and_does_not_stay_above_other_applications(self):
        from PySide6.QtCore import Qt

        self.assertTrue(self.popup.windowFlags() & Qt.WindowType.Tool)
        self.assertFalse(self.popup.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
        self.assertFalse(self.popup.isModal())

    def test_compact_layout_stacks_controls_without_losing_accessible_names(self):
        from PySide6.QtWidgets import QBoxLayout

        self.popup.resize(360, 520)
        self.popup.track(DownloadStatus(url="https://example.com/a.zip", is_running=True))
        _app.processEvents()
        self.assertEqual(self.popup._footer_layout.direction(), QBoxLayout.Direction.TopToBottom)
        self.assertEqual(self.popup.pause_button.text(), "")
        self.assertEqual(self.popup.pause_button.accessibleName(), tr("button.pause"))
        self.assertEqual(self.popup.minimize_button.toolTip(), tr("popup.minimize"))
        self.assertEqual(self.popup.close_button.toolTip(), tr("popup.hide"))

        self.popup.resize(480, 520)
        _app.processEvents()
        self.assertEqual(self.popup._footer_layout.direction(), QBoxLayout.Direction.LeftToRight)

    def test_message_is_kept_alongside_the_detail(self):
        self.popup.track(DownloadStatus(url="https://example.com/a.zip", total_size=200))
        self.popup.show_message(tr("popup.busy"))
        self.assertIn(tr("popup.busy"), self.popup.detail_label.text())


class PopupTranslationTests(unittest.TestCase):
    def test_every_popup_key_resolves_in_every_language(self):
        """A raw key in a panel the user watches would be visible immediately."""
        keys = (
            "button.start",
            "button.retry",
            "button.pause",
            "button.resume",
            "button.cancel",
            "popup.title",
            "popup.version",
            "popup.version_automatic",
            "popup.progress",
            "popup.minimize",
            "popup.hide",
            "popup.complete",
            "popup.failed",
            "popup.converting",
            "popup.transferred",
            "popup.size_unknown",
            "popup.remaining",
            "popup.busy",
            "popup.no_retries_left",
        )
        for path in sorted(CATALOGS.glob("*.json")):
            catalog = json.loads(path.read_text("utf-8"))
            for key in keys:
                self.assertIn(key, catalog, f"{path.name} is missing {key}")
                self.assertTrue(str(catalog[key]).strip(), f"{path.name} has an empty {key}")

    def test_transferred_keeps_its_placeholders(self):
        """A dropped placeholder would render a literal {done} to the user."""
        for path in sorted(CATALOGS.glob("*.json")):
            catalog = json.loads(path.read_text("utf-8"))
            self.assertIn("{done}", catalog["popup.transferred"])
            self.assertIn("{total}", catalog["popup.transferred"])


class _StubConfig:
    """Answers configuration lookups from memory, never from the user's file."""

    def __init__(self, values: dict[str, object] | None = None) -> None:
        self._values = values or {}

    def get(self, key: str, default: object = None) -> object:
        return self._values.get(key, default)

    def set(self, key: str, value: object) -> None:
        self._values[key] = value

    def save(self) -> None:
        return None


class WindowPopupWiringTests(unittest.TestCase):
    """The window owns the panel's lifecycle and the queue stays authoritative."""

    app: ClassVar[QApplication]

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = cast(
            QApplication,
            QApplication.instance() or QApplication([]),
        )

    def setUp(self) -> None:
        import tempfile

        from download_manager.ui.main_window import DownloadWindow
        from download_manager.ui.theme import set_scale_factor

        set_scale_factor(1.0)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.window = DownloadWindow(queue_path=os.path.join(self.directory.name, "queue.json"))
        # These tests are about the panel's wiring, not about transfer policy, and
        # an automatic start would put a real request on the wire.
        self.window.config_manager = cast(
            Any,
            _StubConfig(
                {
                    "features.auto_start_downloads": False,
                }
            ),
        )
        self.addCleanup(self.window.close)

    def test_no_panel_before_a_download_is_queued(self):
        self.assertIsNone(self.window._download_popup)

    def test_choosing_a_rendition_opens_the_panel(self):
        self.window._queue_url("https://example.com/video.mp4", 0.0, "137 - 1080p")
        self.assertIsNotNone(self.window._download_popup)
        assert self.window._download_popup is not None
        self.assertTrue(self.window._download_popup.isVisible())

    def test_panel_shows_the_chosen_version(self):
        self.window._queue_url("https://example.com/video.mp4", 0.0, "137 - 1080p")
        assert self.window._download_popup is not None
        self.assertIn("1080p", self.window._download_popup.subheading.text())

    def test_panel_is_reused_for_the_next_download(self):
        self.window._queue_url("https://example.com/one.mp4", 0.0, "137")
        first = self.window._download_popup
        self.window._queue_url("https://example.com/two.mp4", 0.0, "136")
        self.assertIs(self.window._download_popup, first)
        assert first is not None
        self.assertIn("two.mp4", first.heading.text())

    def test_pause_from_the_panel_goes_through_the_queue(self):
        """Setting is_paused by hand would not stop a running transfer."""
        self.window._queue_url("https://example.com/paused.mp4", 0.0, "137")
        status = self.window.queue.items[-1]
        status.is_running = True
        assert self.window._download_popup is not None
        self.window._download_popup.refresh()
        self.window._pause_popup_item()
        self.assertTrue(status.is_paused)

    def test_resume_from_the_panel_goes_through_the_queue(self):
        self.window._queue_url("https://example.com/resumed.mp4", 0.0, "137")
        status = self.window.queue.items[-1]
        status.is_paused = True
        self.window._resume_popup_item()
        self.assertFalse(status.is_paused)

    def test_browser_video_choice_reaches_confirmation_dialog(self):
        from download_manager.capture_inbox import DialogRequest

        coordinator = self.window._bridge_coordinator
        watcher = coordinator._dialog_watcher
        self.assertIsNotNone(watcher)
        assert watcher is not None
        dialog_directory = str(coordinator.dialog_dir())
        self.assertIn(dialog_directory, watcher.directories())
        request = DialogRequest(
            url="https://example.com/watch?v=video",
            title="A video",
            media_format="137+bestaudio",
            ext=".mp4",
            resolution="1080p",
            quality_label="1080p video",
            estimated_size=1000,
            has_video=True,
            request_id=1,
        )
        with (
            patch(
                "download_manager.ui.bridge_coordinator.drain_dialog_requests",
                return_value=[request],
            ),
            patch("download_manager.ui.bridge_coordinator.category_directory"),
            patch.object(self.window, "_show_download_confirmation") as show_confirmation,
        ):
            watcher.directoryChanged.emit(dialog_directory)
            self.app.processEvents()

        show_confirmation.assert_called_once()
        self.assertEqual(show_confirmation.call_args.kwargs["media_format"], "137+bestaudio")

    def test_cancel_stops_the_transfer_without_discarding_the_item(self):
        self.window._queue_url("https://example.com/cancelled.mp4", 0.0, "137")
        status = self.window.queue.items[-1]
        status.is_running = True
        self.window._cancel_popup_item()
        self.assertFalse(status.is_running)
        self.assertIsNotNone(status.ensure_cancel_event())
        self.assertIn(status, self.window.queue.items)

    def test_start_runs_the_item_when_idle(self):
        manager = _StubManager()
        self.window.manager = cast(Any, manager)
        self.window._queue_url("https://example.com/started.mp4", 0.0, "137")
        self.window._start_popup_item()
        runner = self.window._runner_thread
        assert runner is not None
        runner.join(timeout=5)
        self.assertEqual(manager.calls, ["https://example.com/started.mp4"])

    def test_start_runs_only_the_item_that_was_clicked(self):
        manager = _StubManager()
        self.window.manager = cast(Any, manager)
        self.window._queue_url("https://example.com/wanted.mp4", 0.0, "137")
        self.window._queue_url("https://example.com/other.mp4", 0.0, "137")
        popup = self.window._download_popup
        assert popup is not None
        popup.track(self.window.queue.items[0])
        self.window._start_popup_item()
        runner = self.window._runner_thread
        assert runner is not None
        runner.join(timeout=5)
        self.assertEqual(manager.calls, ["https://example.com/wanted.mp4"])

    def test_start_enqueues_another_item_when_a_batch_is_running(self):
        self.window._queue_url("https://example.com/busy.mp4", 0.0, "137")
        status = self.window.queue.items[-1]
        status.is_paused = True
        self.window._runner_thread = cast(Any, _AliveThread())
        self.window._start_popup_item()
        popup = self.window._download_popup
        assert popup is not None
        self.assertFalse(status.is_paused)
        self.assertNotIn(tr("popup.busy"), popup.detail_label.text())

    def test_popup_start_button_runs_another_item_during_active_download(self):
        from threading import Event

        first_started = Event()
        second_started = Event()
        release_downloads = Event()

        class _BlockingManager(_StubManager):
            max_concurrent_downloads = 2

            def download(self, url: str, **kwargs: object) -> str:
                self.calls.append(url)
                (first_started if "first" in url else second_started).set()
                release_downloads.wait(timeout=5)
                target = Path(self.output_dir) / url.rsplit("/", 1)[-1]
                target.write_bytes(b"data")
                return str(target)

        manager = _BlockingManager()
        manager.output_dir = self.directory.name
        self.window.manager = cast(Any, manager)
        first_status = self.window.queue.add_url(
            "https://example.com/first.mp4", media_format="137", auto_start=True
        )
        self.window._show_download_popup(first_status)
        self.window._start_auto_items()
        popup = self.window._download_popup
        assert popup is not None
        runner = self.window._runner_thread
        assert runner is not None

        try:
            self.assertTrue(first_started.wait(timeout=2))
            self.window._queue_url("https://example.com/second.mp4", 0.0, "137")
            popup.start_button.click()
            self.assertTrue(second_started.wait(timeout=2))
            self.assertFalse(self.window.queue.items[0].is_complete)
        finally:
            release_downloads.set()
            runner.join(timeout=5)

        self.assertCountEqual(
            manager.calls,
            ["https://example.com/first.mp4", "https://example.com/second.mp4"],
        )

    def test_popup_start_waits_for_a_slot_and_shows_feedback(self):
        from threading import Event

        first_started = Event()
        second_started = Event()
        release_first = Event()
        release_second = Event()

        class _BlockingManager(_StubManager):
            max_concurrent_downloads = 1

            def download(self, url: str, **kwargs: object) -> str:
                self.calls.append(url)
                if "first" in url:
                    first_started.set()
                    release_first.wait(timeout=5)
                else:
                    second_started.set()
                    release_second.wait(timeout=5)
                target = Path(self.output_dir) / url.rsplit("/", 1)[-1]
                target.write_bytes(b"data")
                return str(target)

        manager = _BlockingManager()
        manager.output_dir = self.directory.name
        self.window.manager = cast(Any, manager)
        first = self.window.queue.add_url(
            "https://example.com/first.mp4", media_format="137", auto_start=True
        )
        self.window._show_download_popup(first)
        self.window._start_auto_items()
        runner = self.window._runner_thread
        assert runner is not None

        try:
            self.assertTrue(first_started.wait(timeout=2))
            self.window._queue_url("https://example.com/second.mp4", 0.0, "137")
            popup = self.window._download_popup
            assert popup is not None
            popup.start_button.click()
            self.assertIn(tr("popup.busy"), popup.detail_label.text())

            release_first.set()
            self.assertTrue(second_started.wait(timeout=2))
            popup.refresh()
            self.assertNotIn(tr("popup.busy"), popup.detail_label.text())
        finally:
            release_first.set()
            release_second.set()
            runner.join(timeout=5)

    def test_starting_another_queue_item_runs_it_before_the_first_finishes(self):
        from threading import Event

        first_started = Event()
        second_started = Event()
        third_started = Event()
        release_downloads = Event()

        class _BlockingManager(_StubManager):
            max_concurrent_downloads = 3

            def download(self, url: str, **kwargs: object) -> str:
                self.calls.append(url)
                if "first" in url:
                    first_started.set()
                elif "second" in url:
                    second_started.set()
                else:
                    third_started.set()
                release_downloads.wait(timeout=5)
                target = Path(self.output_dir) / url.rsplit("/", 1)[-1]
                target.write_bytes(b"data")
                return str(target)

        manager = _BlockingManager()
        manager.output_dir = self.directory.name
        self.window.manager = cast(Any, manager)
        self.window._queue_url("https://example.com/first.mp4", 0.0, "137")
        self.window._queue_url("https://example.com/second.mp4", 0.0, "137")
        self.window._queue_url("https://example.com/third.mp4", 0.0, "137")
        popup = self.window._download_popup
        assert popup is not None
        popup.track(self.window.queue.items[0])
        self.window._start_popup_item()
        runner = self.window._runner_thread
        assert runner is not None
        self.assertTrue(first_started.wait(timeout=2))

        self.window._resume_single(self.window.queue.items[1])
        self.window.start_queue(include_scheduled=True)
        try:
            self.assertTrue(second_started.wait(timeout=2))
            self.assertTrue(third_started.wait(timeout=2))
        finally:
            release_downloads.set()
            runner.join(timeout=5)

        self.assertCountEqual(
            manager.calls,
            [
                "https://example.com/first.mp4",
                "https://example.com/second.mp4",
                "https://example.com/third.mp4",
            ],
        )

    def test_refresh_keeps_the_panel_in_step_with_the_item(self):
        self.window._queue_url("https://example.com/ticking.mp4", 0.0, "137")
        status = self.window.queue.items[-1]
        status.total_size = 400
        status.downloaded = 100
        status.is_running = True
        self.window._refresh_running_queue()
        popup = self.window._download_popup
        assert popup is not None
        self.assertEqual(popup.progress.value(), 25)

    def test_pressing_start_on_a_failure_retries_it(self):
        manager = _StubManager()
        manager.output_dir = self.directory.name
        self.window.manager = cast(Any, manager)
        self.window._queue_url("https://example.com/failed.mp4", 0.0, "137")
        status = self.window.queue.items[-1]
        status.error = "connection reset"
        popup = self.window._download_popup
        assert popup is not None
        popup.refresh()
        self.window._start_popup_item()
        self.assertEqual(status.error, "")
        runner = self.window._runner_thread
        assert runner is not None
        runner.join(timeout=5)

    def test_an_item_out_of_retries_says_so_instead_of_doing_nothing(self):
        self.window._queue_url("https://example.com/spent.mp4", 0.0, "137")
        status = self.window.queue.items[-1]
        status.error = "connection reset"
        status.retry_count = status.max_retries
        popup = self.window._download_popup
        assert popup is not None
        popup.refresh()
        self.window._start_popup_item()
        assert self.window._download_popup is not None
        self.assertIn(tr("popup.no_retries_left"), self.window._download_popup.detail_label.text())
        self.assertIsNone(self.window._runner_thread)

    def test_a_rejected_link_is_reported_rather_than_crashing_the_panel(self):
        self.window._queue_url("file:///etc/passwd", 0.0, "")
        self.assertEqual(self.window.queue.items, [])
        self.assertIsNone(self.window._download_popup)


class _StubManager:
    def __init__(self) -> None:
        self.output_dir = ""
        self.workers = 2
        self.calls: list[str] = []

    def download(self, url: str, **kwargs: object) -> str:
        self.calls.append(url)
        target = Path(self.output_dir or os.environ.get("TEMP", ".")) / url.rsplit("/", 1)[-1]
        target.write_bytes(b"data")
        return str(target)


class _AliveThread:
    def is_alive(self) -> bool:
        return True


if __name__ == "__main__":
    unittest.main()
