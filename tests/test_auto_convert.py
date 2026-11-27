"""Download-then-convert as one job.

The user picks an output target when the download is queued, so conversion has to
happen automatically afterwards. These tests drive the whole path: queue an item
with a target, run the job with a stubbed download manager and a stubbed
converter, and assert the item ends up pointing at the converted file.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from typing import ClassVar
from unittest.mock import patch

from download_manager.models import DownloadQueue, DownloadStatus


class _FakeManager:
    """Writes a placeholder file, standing in for a real transfer."""

    def __init__(self, directory: str, name: str = "clip.mp4") -> None:
        self.output_dir = directory
        self.workers = 1
        self._name = name

    def download(self, _url: str, **kwargs: object) -> str:
        destination = os.path.join(str(kwargs["destination"]), self._name)
        Path(destination).write_bytes(b"payload")
        return destination


class _RecordingConverter:
    """Captures the arguments the queue passes to the converter.

    Class-level state so the patched instance can be inspected after the run.
    """

    calls: ClassVar[list[dict[str, object]]] = []
    error: ClassVar[Exception | None] = None
    output_name: ClassVar[str] = "clip.mp3"

    def run(self, source, profile, **_kwargs):  # type: ignore[no-untyped-def]
        type(self).calls.append({"source": source, "profile": profile, "kwargs": _kwargs})
        if type(self).error is not None:
            raise type(self).error
        target = Path(source).with_name(type(self).output_name)
        target.write_bytes(b"converted")
        return target


_recorded_mp3_calls: list[dict[str, object]] = []


def _record_mp3_conversion(source, quality="192k", cancel_event=None):
    if _RecordingConverter.error is not None:
        raise _RecordingConverter.error
    source_path = Path(source)
    target = source_path.with_suffix(".mp3")
    target.write_bytes(b"converted mp3")
    source_path.unlink(missing_ok=True)
    _recorded_mp3_calls.append({"source": source_path, "quality": quality})
    return target


class AutoConvertPipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.addCleanup(setattr, _RecordingConverter, "calls", [])
        _RecordingConverter.calls = []
        _RecordingConverter.error = None
        _RecordingConverter.output_name = "clip.mp3"
        _recorded_mp3_calls.clear()

    def _queue(self, **kwargs: object) -> DownloadQueue:
        return DownloadQueue(storage_path=os.path.join(self.tmp, "queue.json"))

    def _run(self, queue: DownloadQueue, **kwargs: object) -> DownloadStatus:
        status = queue.add_url("https://example.com/clip.mp4", **kwargs)  # type: ignore[arg-type]
        with (
            patch("download_manager.converter.MediaConverter", _RecordingConverter),
            patch("download_manager.audio_converter.convert_to_mp3", _record_mp3_conversion),
        ):
            queue.start_all(_FakeManager(self.tmp))
        return status

    # -- happy paths ------------------------------------------------------

    def test_conversion_runs_automatically_after_the_download(self) -> None:
        status = self._run(self._queue(), convert_profile="mp3")

        self.assertEqual(status.conversion_state, "done")
        self.assertEqual(len(_recorded_mp3_calls), 1)
        self.assertEqual(_recorded_mp3_calls[0]["quality"], "192k")

    def test_destination_becomes_the_converted_file(self) -> None:
        """The queue must point at what the user asked for, not the original."""
        status = self._run(self._queue(), convert_profile="mp3")

        self.assertTrue(status.destination.endswith("clip.mp3"))
        self.assertTrue(Path(status.destination).is_file())

    def test_intermediate_download_is_removed(self) -> None:
        """Otherwise a full-size duplicate is stranded with no way to reclaim it."""
        status = self._run(self._queue(), convert_profile="mp3")

        self.assertFalse(Path(self.tmp, "clip.mp4").exists())
        self.assertTrue(Path(status.destination).is_file())

    def test_audio_extraction_is_supported(self) -> None:
        status = self._run(self._queue(), convert_profile="mp3")
        self.assertTrue(status.destination.endswith(".mp3"))

    def test_video_transcode_is_supported(self) -> None:
        _RecordingConverter.output_name = "clip.mp4"
        status = self._run(self._queue(), convert_profile="720p")
        self.assertEqual(status.conversion_state, "done")

    def test_quality_is_forwarded_to_the_converter(self) -> None:
        self._run(self._queue(), convert_profile="mp3", convert_quality="320k")

        self.assertEqual(_recorded_mp3_calls[0]["quality"], "320k")

    def test_no_target_means_no_conversion(self) -> None:
        status = self._run(self._queue())

        self.assertEqual(_RecordingConverter.calls, [])
        self.assertEqual(status.conversion_state, "")
        self.assertTrue(Path(self.tmp, "clip.mp4").is_file())

    def test_state_starts_pending_so_the_row_does_not_claim_complete(self) -> None:
        status = self._queue().add_url("https://e.com/a.mp4", convert_profile="mp3")
        self.assertEqual(status.conversion_state, "pending")

    # -- failure isolation -------------------------------------------------

    def test_conversion_failure_does_not_fail_the_download(self) -> None:
        """The bytes arrived, so the download is genuinely complete."""
        _RecordingConverter.error = RuntimeError("ffmpeg exploded")

        status = self._run(self._queue(), convert_profile="mp3")

        self.assertTrue(status.is_complete)
        self.assertEqual(status.error, "")
        self.assertEqual(status.conversion_state, "failed")
        self.assertIn("ffmpeg exploded", status.conversion_error)

    def test_failed_conversion_keeps_the_original_file(self) -> None:
        _RecordingConverter.error = RuntimeError("boom")

        self._run(self._queue(), convert_profile="mp3")

        self.assertTrue(Path(self.tmp, "clip.mp4").is_file())

    def test_cancelled_conversion_is_not_reported_as_failure(self) -> None:
        _RecordingConverter.error = InterruptedError()

        status = self._run(self._queue(), convert_profile="mp3")

        self.assertEqual(status.conversion_state, "cancelled")
        self.assertEqual(status.conversion_error, "")
        self.assertFalse(status.is_complete)
        self.assertTrue(status.is_paused)

    def test_missing_source_fails_cleanly(self) -> None:
        """A vanished file must not raise out of the worker."""
        queue = self._queue()
        status = queue.add_url("https://e.com/gone.mp4", convert_profile="mp3")
        status.destination = str(Path(self.tmp) / "never-arrived.mp4")

        with patch("download_manager.converter.MediaConverter", _RecordingConverter):
            result = queue._apply_conversion(status, threading.Event())

        self.assertIsNone(result)
        self.assertEqual(status.conversion_state, "failed")
        self.assertEqual(_RecordingConverter.calls, [])

    # -- persistence -------------------------------------------------------

    def test_target_survives_a_queue_round_trip(self) -> None:
        queue = self._queue()
        queue.add_url("https://e.com/a.mp4", convert_profile="opus", convert_quality="128 kbps")
        queue.save_to_file(queue.storage_path)

        reloaded = DownloadQueue.load_from_file(queue.storage_path)

        self.assertEqual(reloaded.items[0].convert_profile, "opus")
        self.assertEqual(reloaded.items[0].convert_quality, "128 kbps")


class ConvertTargetPickerTests(unittest.TestCase):
    """The picker must offer audio as well as video targets."""

    def setUp(self) -> None:
        from PySide6.QtWidgets import QApplication

        from download_manager.ui.format_dialog import FormatPickerDialog

        self.app = QApplication.instance() or QApplication([])
        self.dialog = FormatPickerDialog(
            "Some video",
            [{"label": "1080p", "selector": "137", "has_video": True, "compatible": True}],
            has_video=True,
        )
        self.addCleanup(self.dialog.deleteLater)

    def _keys(self) -> list[str]:
        combo = self.dialog.target_combo
        return [str(combo.itemData(i)) for i in range(combo.count())]

    def test_original_file_is_the_default(self) -> None:
        self.assertEqual(self.dialog.selected_target(), "")
        self.assertEqual(self.dialog.target_combo.currentIndex(), 0)

    def test_video_targets_are_offered(self) -> None:
        keys = self._keys()
        self.assertIn("mp4", keys)
        self.assertIn("mkv", keys)
        self.assertIn("720p", keys)

    def test_audio_targets_are_offered(self) -> None:
        keys = self._keys()
        for audio in ("mp3", "m4a", "flac", "opus"):
            self.assertIn(audio, keys)

    def test_quality_appears_only_where_bitrate_applies(self) -> None:
        # isVisibleTo, not isVisible: the dialog is never shown in a test, and
        # isVisible() is False for any widget under a hidden parent.
        self.dialog.target_combo.setCurrentIndex(self._keys().index("mp3"))
        self.assertTrue(self.dialog.quality_combo.isVisibleTo(self.dialog))
        self.assertGreater(self.dialog.quality_combo.count(), 0)

        self.dialog.target_combo.setCurrentIndex(self._keys().index("flac"))
        self.assertFalse(self.dialog.quality_combo.isVisibleTo(self.dialog))
        self.assertEqual(self.dialog.quality_combo.count(), 0)

    def test_selected_quality_is_blank_when_not_shown(self) -> None:
        self.dialog.target_combo.setCurrentIndex(self._keys().index("flac"))
        self.assertEqual(self.dialog.selected_quality(), "")

    def test_audio_only_source_hides_video_targets(self) -> None:
        """Converting a video-less source to MP4 would produce a silent file."""
        from download_manager.ui.format_dialog import FormatPickerDialog

        dialog = FormatPickerDialog(
            "Audio only",
            [{"label": "128k", "selector": "140", "has_video": False}],
            has_video=False,
        )
        self.addCleanup(dialog.deleteLater)

        keys = [str(dialog.target_combo.itemData(i)) for i in range(dialog.target_combo.count())]
        self.assertIn("mp3", keys)
        self.assertNotIn("720p", keys)
        self.assertEqual(dialog.selected_target(), "mp3")
        self.assertFalse(dialog.target_combo.isEnabled())

    def test_selecting_audio_only_rendition_defaults_output_to_mp3(self) -> None:
        from PySide6.QtCore import Qt

        from download_manager.ui.format_dialog import FormatPickerDialog

        dialog = FormatPickerDialog(
            "Video with audio formats",
            [
                {"label": "720p", "selector": "video", "has_video": True},
                {"label": "Audio only", "selector": "audio", "has_video": False},
            ],
            has_video=True,
        )
        self.addCleanup(dialog.deleteLater)

        audio_row = next(
            row
            for row in range(dialog.list_widget.count())
            if dialog.list_widget.item(row).data(Qt.ItemDataRole.UserRole) == "audio"
        )
        dialog.list_widget.setCurrentRow(audio_row)

        self.assertEqual(dialog.selected_target(), "mp3")
        self.assertFalse(dialog.target_combo.isEnabled())

        dialog.list_widget.setCurrentRow(1)
        self.assertEqual(dialog.selected_target(), "")
        self.assertTrue(dialog.target_combo.isEnabled())

    def test_targets_are_labelled_for_assistive_tech(self) -> None:
        self.assertTrue(self.dialog.target_combo.accessibleName())
        self.assertIs(self.dialog.target_label.buddy(), self.dialog.target_combo)
