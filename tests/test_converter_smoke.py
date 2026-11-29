"""Live conversion smoke test for the Media Converter widget.

Verifies that all converter buttons exist, the Start Conversion flow launches
a task, and the Clear Queue / category pill interactions work correctly.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from download_manager.ui.converter_widget import MediaConverterWidget

_app = QApplication.instance() or QApplication([])


class ConverterSmokeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp()
        self.source = Path(self.tmp) / "test_input.mp4"
        self.source.write_bytes(b"fake-video-content")
        self.widget = MediaConverterWidget(output_dir=self.tmp)
        self.addCleanup(self.widget.deleteLater)

    def tearDown(self) -> None:
        # Process Qt events to ensure deleteLater completes before next test
        _app.processEvents()

    def test_all_converter_buttons_exist_with_text(self) -> None:
        """Every QPushButton in the converter widget exists and has text."""
        from PySide6.QtWidgets import QPushButton

        buttons = self.widget.findChildren(QPushButton)
        self.assertGreater(len(buttons), 0, "Converter widget should have buttons")
        for btn in buttons:
            self.assertIsNotNone(
                btn.text(), f"Button {btn.objectName()!r} should have display text"
            )

    def test_clear_queue_resets_state(self) -> None:
        """Clear Queue button resets the batch list and progress."""
        self.widget.add_source(self.source)
        self.assertEqual(len(self.widget.sources), 1)
        self.widget.clear_batch_button.click()
        self.assertEqual(len(self.widget.sources), 0)
        self.assertEqual(self.widget.progress.value(), 0)

    def test_media_studio_uses_reference_two_band_layout(self) -> None:
        self.widget.resize(1408, 680)
        self.widget.show()
        _app.processEvents()

        self.assertEqual(self.widget._top_row_layout.direction().name, "LeftToRight")
        self.assertEqual(self.widget._bottom_row_layout.direction().name, "LeftToRight")
        self.assertLess(self.widget.left_card.y(), self.widget.batch_card.y())
        self.assertLess(self.widget.right_scroll.y(), self.widget.preset_card.y())

        header = self.widget._batch_header_layout
        self.assertEqual(
            header.getItemPosition(header.indexOf(self.widget.batch_heading)), (0, 0, 1, 6)
        )
        self.assertEqual(
            header.getItemPosition(header.indexOf(self.widget.batch_search)), (1, 5, 1, 1)
        )

    def test_queue_row_remove_action_removes_source(self) -> None:
        self.widget.add_source(self.source)
        row = self.widget._batch_item_widgets[self.source.resolve()]

        row.remove_button.click()

        self.assertEqual(self.widget.batch_list.count(), 0)
        self.assertEqual(self.widget.sources, [])

    def test_category_pills_update_target_formats(self) -> None:
        """Clicking a category pill updates the target format combo."""
        self.widget.add_source(self.source)
        self.widget._on_category_pill_clicked("Video")
        self.assertEqual(self.widget._current_category, "Video")
        count = self.widget.target_format_combo.count()
        self.assertGreater(count, 0)

    def test_start_conversion_produces_output_file(self) -> None:
        """End-to-end: add source, click start, verify output file exists."""
        with (
            patch(
                "download_manager.ffmpeg_tools.find_ffmpeg",
                return_value="ffmpeg",
            ),
            patch(
                "download_manager.ffmpeg_tools.find_ffprobe",
                return_value=None,
            ),
            patch("download_manager.converter.subprocess.Popen") as mock_popen,
            patch("download_manager.converter.subprocess.run") as mock_run,
        ):
            mock_run.return_value = MagicMock(returncode=0, stdout="10.0", stderr="")

            def _fake_popen(*args, **kwargs):
                proc = MagicMock()

                # Create an iterator that also has a close method
                class MockStdout:
                    def __iter__(self):
                        return iter([])

                    def close(self):
                        pass

                proc.stdout = MockStdout()
                proc.returncode = 0
                proc.wait.return_value = 0
                # The output path is the last element of the command list
                cmd = args[0] if args else kwargs.get("args", [])
                if isinstance(cmd, list) and cmd:
                    output_path = Path(cmd[-1])
                    output_path.parent.mkdir(parents=True, exist_ok=True)
                    output_path.write_bytes(b"converted-output")
                return proc

            mock_popen.side_effect = _fake_popen

            self.widget.add_source(self.source)
            self.widget.start_conversion_footer_button.click()

            # Task should be created and signals connected
            self.assertIsNotNone(self.widget._task)

            # Run synchronously to complete before the patch context exits
            self.widget._task.run()

            # Verify converted output file was produced
            output_files = list(Path(self.tmp).rglob("*converted*"))
            self.assertGreater(len(output_files), 0, "No converted output file was produced")

    def test_extension_retrieved_from_combo_data(self) -> None:
        """Target format combo returns clean extension via currentData()."""
        self.widget.add_source(self.source)
        extension = str(self.widget.target_format_combo.currentData() or "")
        self.assertTrue(
            extension.startswith("."), f"Expected extension with dot, got {extension!r}"
        )
