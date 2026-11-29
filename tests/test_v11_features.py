from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from typing import cast

from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import QApplication, QDialog

from download_manager.i18n import tr
from download_manager.models import DownloadStatus
from download_manager.resources import completion_sound_path
from download_manager.sound_notifier import CompletionSoundNotifier
from download_manager.ui.converter_widget import FileDropFrame, MediaConverterWidget
from download_manager.ui.onboarding_dialog import OnboardingDialog
from download_manager.ui.settings_dialog import SettingsDialog

_app = QApplication.instance() or QApplication([])


class ConverterWidgetTests(unittest.TestCase):
    def test_open_output_folder_uses_latest_successful_output_directory(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "clip.mkv"
            source.write_bytes(b"video")
            output = Path(directory) / "Aurelia Download Manager" / "Video" / "clip (converted).mp4"
            output.parent.mkdir(parents=True)
            output.write_bytes(b"converted")

            widget = MediaConverterWidget(directory)
            self.addCleanup(widget.close)
            widget._on_success(str(output))

            with patch(
                "download_manager.ui.converter_widget.os.startfile", create=True
            ) as startfile:
                widget.open_output_folder()

            startfile.assert_called_once_with(str(output.parent))

    def test_quick_presets_target_their_category_folders(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "clip.mkv"
            source.write_bytes(b"video")
            widget = MediaConverterWidget(directory)
            self.addCleanup(widget.close)
            self.assertTrue(widget.set_source(source))

            with (
                patch("download_manager.ui.converter_widget.ConverterTask") as task_factory,
                patch("download_manager.ui.converter_widget.QThreadPool.globalInstance") as pool,
            ):
                widget.start_conversion("mp3_320")
                task_factory.assert_called_once()
                task = task_factory.call_args.args
                pool.return_value.start.assert_called_once_with(task_factory.return_value)

            self.assertEqual(task[1].parent, Path(directory) / "Aurelia Download Manager" / "Music")
            self.assertEqual(task[1].name, "clip (320k).mp3")
            self.assertEqual(task[2].audio_sample_rate, 44100)
            self.assertEqual(task[2].audio_channels, 2)
            self.assertEqual(task[2].id3v2_version, "3")
            self.assertEqual(task[3], "320k")

    def test_mobile_preset_targets_video_folder_with_720p_crf_26(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "clip.webm"
            source.write_bytes(b"video")
            widget = MediaConverterWidget(directory)
            self.addCleanup(widget.close)
            widget.set_source(source)

            with (
                patch("download_manager.ui.converter_widget.ConverterTask") as task_factory,
                patch("download_manager.ui.converter_widget.QThreadPool.globalInstance") as pool,
            ):
                widget.start_conversion("mobile")
                task_factory.assert_called_once()
                task = task_factory.call_args.args
                pool.return_value.start.assert_called_once_with(task_factory.return_value)

            self.assertEqual(task[1].parent, Path(directory) / "Aurelia Download Manager" / "Video")
            self.assertEqual(task[2].height, 720)
            self.assertEqual(task[2].crf, 26)

    def test_audio_source_keeps_audio_presets_and_disables_video_presets(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "track.flac"
            source.write_bytes(b"audio")
            widget = MediaConverterWidget(directory)
            self.addCleanup(widget.close)

            self.assertTrue(widget.set_source(source))
            self.assertTrue(widget.mp3_192_button.isEnabled())
            self.assertTrue(widget.mp3_320_button.isEnabled())
            self.assertFalse(widget.mp4_button.isEnabled())
            self.assertFalse(widget.mobile_button.isEnabled())

    def test_picker_allows_other_local_formats_for_ffmpeg(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "recording.ogg"
            source.write_bytes(b"audio")
            widget = MediaConverterWidget(directory)
            self.addCleanup(widget.close)

            self.assertTrue(widget.set_source(source))

    def test_file_drop_frame_reports_a_local_file(self) -> None:
        frame = FileDropFrame()
        received: list[str] = []
        frame.path_dropped.connect(received.append)

        class _Mime:
            @staticmethod
            def urls():
                class _Url:
                    @staticmethod
                    def isLocalFile() -> bool:
                        return True

                    @staticmethod
                    def toLocalFile() -> str:
                        return "C:/media/clip.mp4"

                return [_Url()]

        class _Event:
            @staticmethod
            def mimeData():
                return _Mime()

            @staticmethod
            def acceptProposedAction() -> None:
                return None

            @staticmethod
            def ignore() -> None:
                return None

        frame.dropEvent(cast(QDropEvent, _Event()))
        self.assertEqual(received, ["C:/media/clip.mp4"])


class OnboardingTests(unittest.TestCase):
    def test_tour_navigation_finishes_only_after_third_card(self) -> None:
        dialog = OnboardingDialog()
        self.addCleanup(dialog.close)
        self.assertEqual(dialog.pages.currentIndex(), 0)
        self.assertFalse(dialog.back_button.isEnabled())

        dialog.next_button.click()
        self.assertEqual(dialog.pages.currentIndex(), 1)
        dialog.back_button.click()
        self.assertEqual(dialog.pages.currentIndex(), 0)
        dialog.next_button.click()
        dialog.next_button.click()
        self.assertEqual(dialog.pages.currentIndex(), 2)
        self.assertEqual(dialog.next_button.text(), "Finish")
        dialog.next_button.click()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)


class WorkspaceAndSettingsTests(unittest.TestCase):
    def setUp(self) -> None:
        from download_manager.ui.main_window import DownloadWindow

        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.window = DownloadWindow(queue_path=Path(self.directory.name) / "queue.json")
        self.addCleanup(self.window.close)

    def test_top_bar_switches_between_downloads_and_converter(self) -> None:
        self.assertIs(
            self.window.workspace_stack.currentWidget(),
            self.window.dashboard_scroll,
        )
        self.window.converter_nav_button.click()
        self.assertIs(self.window.workspace_stack.currentWidget(), self.window.converter_widget)
        self.window.downloads_nav_button.click()
        self.assertIs(
            self.window.workspace_stack.currentWidget(),
            self.window.dashboard_scroll,
        )

    def test_completion_sound_is_enabled_by_default_and_persisted(self) -> None:
        with patch.object(
            self.window.database,
            "get_setting",
            side_effect=lambda _key, default=None: default,
        ):
            dialog = SettingsDialog(self.window)
        self.addCleanup(dialog.close)
        self.assertTrue(dialog.completion_sound_checkbox.isChecked())
        dialog.completion_sound_checkbox.setChecked(False)

        with (
            patch.object(self.window.config_manager, "save"),
            patch.object(self.window.database, "set_setting") as set_setting,
        ):
            dialog._save_and_accept()

        set_setting.assert_any_call("completion_sound_enabled", False)

    def test_gui_autostart_setting_reads_registry_and_enables_minimized_startup(self) -> None:
        with patch("download_manager.ui.settings_dialog.WindowsStartupManager") as manager_class:
            manager = manager_class.return_value
            manager.can_enable = True
            manager.is_enabled.side_effect = [False, False]
            dialog = SettingsDialog(self.window)
            self.addCleanup(dialog.close)

            self.assertTrue(dialog.auto_start_app_checkbox.isEnabled())
            self.assertFalse(dialog.auto_start_app_checkbox.isChecked())
            self.assertEqual(dialog.auto_start_app_checkbox.text(), tr("settings.auto_start_app"))
            dialog.auto_start_app_checkbox.setChecked(True)
            with patch.object(self.window.config_manager, "save"):
                dialog._save_and_accept()

        manager.enable.assert_called_once_with()

    def test_completed_download_plays_sound_when_enabled(self) -> None:
        status = DownloadStatus(url="https://example.com/finished.mp4")
        status.is_complete = True
        self.window.queue.items.append(status)
        with (
            patch.object(self.window._completion_sound, "play") as play,
            patch.object(self.window._tray_manager, "show_notification"),
        ):
            self.window._notify_completions_in_background()
        play.assert_called_once_with()

    def test_replaying_tour_persists_completion(self) -> None:
        with (
            patch("download_manager.ui.main_window.OnboardingDialog") as factory,
            patch.object(self.window.database, "set_setting") as set_setting,
        ):
            factory.return_value.exec.return_value = QDialog.DialogCode.Accepted
            self.window.replay_welcome_tour()
        set_setting.assert_called_once_with("onboarding_completed", True)


class CompletionSoundTests(unittest.TestCase):
    def test_sound_is_registered_and_plays_non_blockingly(self) -> None:
        sound_path = completion_sound_path()
        self.assertTrue(sound_path.is_file())
        self.assertGreater(sound_path.stat().st_size, 1000)

        notifier = CompletionSoundNotifier()
        with patch("download_manager.sound_notifier.QSoundEffect") as effect_factory:
            notifier.play()
        effect_factory.assert_called_once()
        effect_factory.return_value.play.assert_called_once_with()

    def test_notifier_defers_multimedia_effect_creation(self) -> None:
        notifier = CompletionSoundNotifier()
        with patch("download_manager.sound_notifier.QSoundEffect") as effect_factory:
            effect_factory.return_value.source.return_value.isValid.return_value = True
            notifier.play()
        effect_factory.assert_called_once()
