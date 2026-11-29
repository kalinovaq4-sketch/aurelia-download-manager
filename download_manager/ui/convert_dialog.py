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

import threading
from pathlib import Path
from typing import cast

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from download_manager.converter import (
    ConversionError,
    ConversionProfile,
    MediaConverter,
    get_profile,
    suggest_profiles,
)
from download_manager.i18n import tr
from download_manager.ui.theme import scale
from download_manager.universal_converter import target_formats_for

# ---------------------------------------------------------------------------
# Conversion worker
# ---------------------------------------------------------------------------


class ConversionWorker(QThread):
    """Runs one FFmpeg conversion off the GUI thread."""

    progressed = Signal(float)
    succeeded = Signal(str)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, source: Path, profile: str, audio_bitrate: str | None = None) -> None:
        super().__init__()
        self._source = source
        self._profile = profile
        self._audio_bitrate = audio_bitrate
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        try:
            result: Path
            if str(self._profile).startswith("."):
                from download_manager.universal_converter import convert_file

                target = self._source.with_name(f"{self._source.stem} (converted){self._profile}")
                result = cast(
                    Path,
                    convert_file(
                        self._source,
                        target,
                        progress_callback=self.progressed.emit,
                        cancel_event=self._cancel_event,
                    ),
                )
            else:
                converter = MediaConverter()
                result = converter.run(
                    self._source,
                    self._profile,
                    progress_callback=self.progressed.emit,
                    cancel_event=self._cancel_event,
                    audio_bitrate=self._audio_bitrate,
                )
        except InterruptedError:
            self.cancelled.emit()
        except ConversionError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:  # never let a worker exception kill the app
            self.failed.emit(str(exc))
        else:
            self.succeeded.emit(str(result))


# ---------------------------------------------------------------------------
# Conversion dialog
# ---------------------------------------------------------------------------


class ConvertDialog(QDialog):
    """A standalone dialog for converting one finished file.

    This was previously a card at the bottom of the details panel. That panel is
    capped at 420 px wide and hidden entirely below 1000x560, so the controls
    were cramped, below the fold, and unreachable on smaller windows. A dialog
    is sized to its own content and always available.
    """

    conversion_succeeded = Signal(str)

    def __init__(self, source: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("convertDialog")
        self.setWindowTitle(tr("details.convert_section"))
        self.setModal(True)
        self.setMinimumWidth(scale(420))

        self._source = source
        self._worker: ConversionWorker | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(scale(24), scale(20), scale(24), scale(20))
        root.setSpacing(scale(14))

        heading = QLabel(tr("details.convert_section"))
        heading.setObjectName("cardHeading")
        root.addWidget(heading)

        # The source is shown in full because the user is about to overwrite
        # nothing but create a sibling file, and needs to confirm the right
        # source was picked.
        self.source_label = QLabel(source.name)
        self.source_label.setObjectName("panelValue")
        self.source_label.setWordWrap(True)
        self.source_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        source_card = QFrame()
        source_card.setObjectName("convertCard")
        source_layout = QHBoxLayout(source_card)
        source_layout.setContentsMargins(scale(12), scale(10), scale(12), scale(10))
        caption = QLabel(tr("details.convert_source"))
        caption.setObjectName("panelSubheading")
        source_layout.addWidget(caption)
        source_layout.addWidget(self.source_label, stretch=1)
        source_card.setAccessibleName(tr("details.convert_source"))
        root.addWidget(source_card)

        form = QFormLayout()
        form.setSpacing(scale(10))

        self.profile_combo = QComboBox()
        self.profile_combo.setAccessibleName(tr("details.convert_profile"))
        self.profile_label = QLabel(tr("details.convert_profile") + ":")
        self.profile_label.setObjectName("panelSubheading")
        self.profile_label.setBuddy(self.profile_combo)
        form.addRow(self.profile_label, self.profile_combo)

        self.quality_combo = QComboBox()
        self.quality_combo.setAccessibleName(tr("details.convert_quality"))
        self.quality_label = QLabel(tr("details.convert_quality") + ":")
        self.quality_label.setObjectName("panelSubheading")
        self.quality_label.setBuddy(self.quality_combo)
        form.addRow(self.quality_label, self.quality_combo)
        root.addLayout(form)

        self.progress = QProgressBar()
        self.progress.setTextVisible(True)
        self.progress.setFixedHeight(scale(12))
        self.progress.setVisible(False)
        self.progress.setAccessibleName(tr("details.converting", percent=0))
        root.addWidget(self.progress)

        self.status_label = QLabel("")
        self.status_label.setObjectName("panelValue")
        self.status_label.setWordWrap(True)
        self.status_label.setVisible(False)
        root.addWidget(self.status_label)

        buttons = QDialogButtonBox()
        # One primary button that becomes Cancel while a conversion runs, plus
        # an explicit Close. Two reject-role buttons would share one slot and
        # neither would actually close the dialog.
        self.start_button = QPushButton(tr("details.convert_button"))
        self.start_button.setEnabled(False)
        self.start_button.setAccessibleDescription(tr("details.convert_button_hint"))
        self.start_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.start_button.clicked.connect(self._on_start)
        self.close_button = QPushButton(tr("details.convert_close"))
        self.close_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.close_button.clicked.connect(self.reject)
        buttons.addButton(self.start_button, QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(self.close_button, QDialogButtonBox.ButtonRole.RejectRole)
        root.addWidget(buttons)

        self.profile_combo.currentIndexChanged.connect(self._refresh_quality)
        self._populate()

    # -- setup ------------------------------------------------------------

    def _populate(self) -> None:
        existing_keys: set[str] = set()
        for profile in suggest_profiles(self._source):
            self.profile_combo.addItem(self.profile_label_for(profile), profile.key)
            existing_keys.add(profile.key)
        for extension in target_formats_for(self._source):
            if extension.lstrip(".") not in existing_keys:
                self.profile_combo.addItem(f"{extension.lstrip('.').upper()} file", extension)
        self.start_button.setEnabled(self.profile_combo.count() > 0)

    @staticmethod
    def profile_label_for(profile: ConversionProfile) -> str:
        """Translated label for a conversion profile.

        Falls back to the profile's own English label when the active language
        has no entry, rather than showing a raw key to the user.
        """
        key = f"details.profile.{profile.key}"
        translated = tr(key)
        return profile.label if translated == key else translated

    def _refresh_quality(self, *_args: object) -> None:
        """Show a quality picker only where bitrate is meaningful.

        Lossless targets (FLAC, WAV) have no bitrate to choose, so offering one
        would be a meaningless control.
        """
        key = self.profile_combo.currentData()
        if not key or str(key).startswith("."):
            options: tuple[str, ...] = ()
        else:
            options = get_profile(str(key)).bitrate_options
        self.quality_combo.blockSignals(True)
        self.quality_combo.clear()
        for option in options:
            self.quality_combo.addItem(option)
        self.quality_combo.blockSignals(False)
        self.quality_combo.setVisible(bool(options))
        self.quality_label.setVisible(bool(options))

    # -- running ----------------------------------------------------------

    def _on_start(self) -> None:
        if self._worker is not None:
            self._worker.cancel()
            return
        profile = self.profile_combo.currentData()
        if not profile:
            return

        worker = ConversionWorker(
            self._source, str(profile), self.quality_combo.currentText() or None
        )
        self._worker = worker
        worker.progressed.connect(self._on_progress)
        worker.succeeded.connect(self._on_succeeded)
        worker.failed.connect(self._on_failed)
        worker.cancelled.connect(self._on_cancelled)

        self.progress.setValue(0)
        self.progress.setVisible(True)
        self.start_button.setText(tr("details.convert_cancel"))
        self.start_button.setEnabled(True)
        self.close_button.setEnabled(False)
        self.profile_combo.setEnabled(False)
        self.quality_combo.setEnabled(False)
        self.set_announcement(tr("details.convert_running"))
        worker.start()

    def _on_progress(self, fraction: float) -> None:
        percent = int(fraction * 100)
        self.progress.setValue(percent)
        self.progress.setFormat(tr("details.converting", percent=percent))
        self.progress.setAccessibleName(tr("details.converting", percent=percent))

    def _on_succeeded(self, path: str) -> None:
        self._finish(tr("details.convert_done", name=Path(path).name))
        self.conversion_succeeded.emit(path)

    def _on_failed(self, error: str) -> None:
        self._finish(tr("details.convert_failed", error=error))

    def _on_cancelled(self) -> None:
        self._finish(tr("details.convert_cancelled"))

    def _finish(self, message: str) -> None:
        worker = self._worker
        self._worker = None
        if worker is not None:
            worker.deleteLater()
        self.progress.setVisible(False)
        self.start_button.setText(tr("details.convert_button"))
        self.start_button.setEnabled(self.profile_combo.count() > 0)
        self.profile_combo.setEnabled(True)
        self.quality_combo.setEnabled(True)
        self.close_button.setEnabled(True)
        self.status_label.setText(message)
        self.status_label.setVisible(True)
        # The status line is only visible, so mirror it where it is announced.
        self.set_announcement(message)

    def set_announcement(self, text: str) -> None:
        """State the current outcome for assistive tech."""
        self.setAccessibleDescription(text)

    def reject(self) -> None:
        """Closing the window mid-conversion must cancel, not orphan the thread."""
        if self._worker is not None:
            self._worker.cancel()
            self._worker.wait(3000)
            self._worker = None
        super().reject()
