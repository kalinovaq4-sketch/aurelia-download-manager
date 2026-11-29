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
# IMPLIED, INCLUDING NOT FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO
# EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES
# OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE,
# ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER
# DEALINGS IN THE SOFTWARE.

"""Quality picker shown before a media download starts.

The point is to let someone choose the rendition *before* the bytes are fetched,
rather than discovering after the fact that they grabbed a 3 GB HEVC file they
cannot play. Backed by :func:`DownloadManager.probe_formats`.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from download_manager.converter import PROFILES, ConversionProfile
from download_manager.i18n import tr
from download_manager.progress import format_bytes
from download_manager.ui.theme import scale

logger = logging.getLogger(__name__)

#: Sentinel selector meaning "let the manager choose", i.e. its H.264-preferring
#: default rather than any explicit rendition.
AUTOMATIC_SELECTOR = ""

#: Sentinel output target meaning "keep the downloaded file as downloaded".
KEEP_ORIGINAL = ""


def profile_label(profile: ConversionProfile) -> str:
    """Translated label for a conversion profile.

    Falls back to the profile's own English label when the active language has
    no entry, rather than showing a raw key to the user.
    """
    key = f"details.profile.{profile.key}"
    translated = tr(key)
    return profile.label if translated == key else translated


def output_targets(has_video: bool = True) -> list[ConversionProfile]:
    """Output profiles worth offering for a download.

    With no video stream to work from, every video target would be a silent
    file, so only audio extraction is offered instead.
    """
    if has_video:
        return list(PROFILES.values())
    return [profile for profile in PROFILES.values() if profile.audio_only]


class FormatPickerDialog(QDialog):
    """Lets the user pick a quality before the download is queued.

    The first row is always the automatic choice. Renditions the local machine
    may not be able to decode are marked, but stay selectable: a user with a
    modern player should not have those hidden from them.
    """

    def __init__(
        self,
        title: str,
        formats: Sequence[dict[str, object]],
        parent: QWidget | None = None,
        has_video: bool = True,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("format.title"))
        self.setObjectName("formatPickerDialog")
        self.setMinimumWidth(scale(460))
        self._formats = list(formats)
        self._has_video = has_video
        self._audio_output_forced = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(scale(20), scale(18), scale(20), scale(18))
        layout.setSpacing(scale(12))

        heading = QLabel(title)
        heading.setObjectName("panelHeading")
        heading.setWordWrap(True)
        layout.addWidget(heading)

        source_heading = QLabel(tr("format.source_section"))
        source_heading.setObjectName("cardHeading")
        layout.addWidget(source_heading)

        self.list_widget = QListWidget()
        self.list_widget.setObjectName("formatList")
        self.list_widget.setAccessibleName(tr("format.source_section"))
        self._populate()
        layout.addWidget(self.list_widget)

        output_heading = QLabel(tr("format.output_section"))
        output_heading.setObjectName("cardHeading")
        layout.addWidget(output_heading)

        self.output_hint = QLabel(tr("format.output_hint"))
        self.output_hint.setObjectName("panelSubheading")
        self.output_hint.setWordWrap(True)
        layout.addWidget(self.output_hint)

        form = QFormLayout()
        form.setSpacing(scale(10))

        self.target_combo = QComboBox()
        self.target_combo.setAccessibleName(tr("format.output_section"))
        self.target_label = QLabel(tr("format.output_section") + ":")
        self.target_label.setObjectName("panelSubheading")
        self.target_label.setBuddy(self.target_combo)
        form.addRow(self.target_label, self.target_combo)

        self.quality_combo = QComboBox()
        self.quality_combo.setAccessibleName(tr("details.convert_quality"))
        self.quality_label = QLabel(tr("details.convert_quality") + ":")
        self.quality_label.setObjectName("panelSubheading")
        self.quality_label.setBuddy(self.quality_combo)
        form.addRow(self.quality_label, self.quality_combo)

        layout.addLayout(form)
        self._populate_targets(has_video)
        self.list_widget.currentRowChanged.connect(self._select_mp3_for_audio_source)
        self._select_mp3_for_audio_source(self.list_widget.currentRow())

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("format.download"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("format.cancel"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _populate_targets(self, has_video: bool) -> None:
        """Offer the original file plus every worthwhile output target."""
        self.target_combo.addItem(tr("format.output_original"), KEEP_ORIGINAL)
        for profile in output_targets(has_video):
            self.target_combo.addItem(profile_label(profile), profile.key)
        default_target = "" if has_video else "mp3"
        self.target_combo.setCurrentIndex(max(0, self.target_combo.findData(default_target)))
        self.target_combo.currentIndexChanged.connect(self._refresh_quality)
        self._refresh_quality()

    def _select_mp3_for_audio_source(self, row: int) -> None:
        """Lock audio-only source renditions to MP3 output."""
        item = self.list_widget.item(row)
        audio_only = item is not None and item.data(Qt.ItemDataRole.UserRole + 1) is False
        if audio_only:
            mp3_index = self.target_combo.findData("mp3")
            if mp3_index >= 0:
                self.target_combo.setCurrentIndex(mp3_index)
                self.target_combo.setEnabled(False)
                self._audio_output_forced = True
            return
        if self._audio_output_forced:
            self.target_combo.setCurrentIndex(self.target_combo.findData(KEEP_ORIGINAL))
            self.target_combo.setEnabled(True)
            self._audio_output_forced = False

    def _refresh_quality(self, *_args: object) -> None:
        """Show a quality picker only where bitrate is meaningful.

        Lossless targets have no bitrate to choose, so offering one would be a
        meaningless control.
        """
        key = self.target_combo.currentData()
        options = PROFILES[str(key)].bitrate_options if key else ()
        self.quality_combo.clear()
        for option in options:
            if str(key) == "mp3":
                if option == "128k":
                    label = tr("confirmation.audio_quality_128")
                elif option == "192k":
                    label = tr("confirmation.audio_quality_192")
                else:
                    label = tr("confirmation.audio_quality_320")
            else:
                label = option
            self.quality_combo.addItem(label, option)
        visible = bool(options)
        if visible:
            recommended = "192k" if "192k" in options else options[0]
            recommended_index = self.quality_combo.findData(recommended)
            if recommended_index >= 0:
                self.quality_combo.setCurrentIndex(recommended_index)
        self.quality_combo.setVisible(visible)
        self.quality_label.setVisible(visible)

    def _populate(self) -> None:
        """Fill the list, preselecting the safest good-looking option."""
        automatic = QListWidgetItem(tr("format.automatic"))
        automatic.setData(Qt.ItemDataRole.UserRole, AUTOMATIC_SELECTOR)
        automatic.setData(Qt.ItemDataRole.UserRole + 1, False if not self._has_video else None)
        self.list_widget.addItem(automatic)
        best_index = 0

        for position, choice in enumerate(self._formats, start=1):
            item = QListWidgetItem(self._describe(choice))
            item.setData(Qt.ItemDataRole.UserRole, str(choice.get("selector") or ""))
            item.setData(Qt.ItemDataRole.UserRole + 1, bool(choice.get("has_video")))
            self.list_widget.addItem(item)
            # Prefer the highest compatible video rendition; fall back to the
            # first row, which is audio-only if that is all there is.
            if best_index == 0 and choice.get("compatible") and choice.get("has_video"):
                best_index = position

        self.list_widget.setCurrentRow(best_index)

    def _describe(self, choice: dict[str, object]) -> str:
        """Render one rendition as ``MP4 • 1440p (2K) — 248.4 MB`` (IDM style).

        Size is omitted entirely when unknown — never ``3 B`` or ``0 B``.
        """
        label = str(choice.get("label") or "")
        # Always rebuild IDM-style from fields so old-style labels are
        # normalised too.
        ext = str(choice.get("ext") or "").upper()
        height = choice.get("height")
        if isinstance(height, (int, float)) and height:
            tier_label = ""
            for tier_h, tier_name in (
                (2160, "4K"),
                (1440, "2K"),
                (1080, "Full HD"),
                (720, "HD"),
                (480, "SD"),
                (360, ""),
                (240, ""),
            ):
                if height >= tier_h:
                    tier_label = f" ({tier_name})" if tier_name else ""
                    break
            label = f"{ext} • {height}p{tier_label}"
        else:
            label = f"{ext} • Audio"

        size = choice.get("filesize") or choice.get("combined_size")
        if isinstance(size, (int, float)) and size > 50 * 1024:
            label += f" — {format_bytes(int(size))}"

        return label

    def selected_selector(self) -> str:
        """Return the chosen yt-dlp selector, empty for the automatic default."""
        item = self.list_widget.currentItem()
        # Truthiness rather than ``is None``: the list always holds at least the
        # automatic row, but an empty list would still yield a null item.
        value = item.data(Qt.ItemDataRole.UserRole) if item else None
        return str(value or AUTOMATIC_SELECTOR)

    def selected_target(self) -> str:
        """Chosen output profile key; empty means keep the downloaded file."""
        return str(self.target_combo.currentData() or KEEP_ORIGINAL)

    def selected_quality(self) -> str:
        """Chosen audio bitrate, if the selected target offers one."""
        if self.quality_combo.isHidden():
            return ""
        return str(self.quality_combo.currentData() or "")


class FormatProbingDialog(QDialog):
    """Indeterminate spinner shown while yt-dlp reads the available formats.

    Probing is a network round-trip that regularly takes several seconds, so the
    user needs to see that something is happening rather than assume the app has
    frozen. Cancel is wired to the probe itself so it actually aborts the work.
    """

    cancelled = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("format.title"))
        self.setObjectName("formatProbingDialog")
        self.setModal(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(scale(24), scale(20), scale(24), scale(20))
        layout.setSpacing(scale(12))

        layout.addWidget(QLabel(tr("format.probing")))

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)  # indeterminate
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(scale(8))
        layout.addWidget(self.progress)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel, self)
        buttons.rejected.connect(self._on_cancel)
        layout.addWidget(buttons)

    def _on_cancel(self) -> None:
        self.cancelled.emit()
        self.reject()
