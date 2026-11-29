from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import QEasingCurve, QFileInfo, QPropertyAnimation, QSize, Qt
from PySide6.QtGui import QIcon, QKeyEvent, QResizeEvent
from PySide6.QtWidgets import (
    QBoxLayout,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFileIconProvider,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from download_manager.categories import MEDIA_HOSTNAMES, category_directory, normalize_category
from download_manager.filename import sanitize_filename
from download_manager.i18n import tr
from download_manager.progress import format_bytes
from download_manager.services import FormatProber, MediaExtractor
from download_manager.ui.format_dialog import FormatPickerDialog, FormatProbingDialog
from download_manager.ui.theme import fit_dialog_to_screen, icon_path, scale


class DownloadConfirmationDialog(QDialog):
    """Review file details and destination before adding one download."""

    def __init__(
        self,
        url: str,
        filename: str,
        total_size: int,
        content_type: str,
        resume_supported: bool | None,
        directory: str | Path,
        category: str,
        category_options: Sequence[tuple[str, str]],
        probe_error: str = "",
        size_is_approximate: bool = False,
        show_audio_quality: bool = False,
        audio_quality: str = "192k",
        category_destination: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("downloadConfirmation")
        self.setWindowTitle(tr("confirmation.title"))
        self.setWindowModality(Qt.WindowModality.ApplicationModal)

        self.url = url
        self._action = ""
        self._custom_directory = not category_destination
        self._initial_directory = Path(directory).expanduser()
        self._initial_filename = Path(filename).name
        self._fade_animation: QPropertyAnimation | None = None

        # Media format selection
        self._is_media_url = self._check_media_url(url)
        self._selected_format_selector = ""
        self._selected_format_target = ""
        self._selected_format_quality = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Scrollable content area for small screens
        scroll = QScrollArea(self)
        scroll.setObjectName("confirmationScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        content = QWidget(self)
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(scale(20), scale(20), scale(20), scale(20))
        content_layout.setSpacing(scale(14))

        header = QHBoxLayout()
        header.setSpacing(scale(14))
        self.file_icon = QLabel()
        self.file_icon.setObjectName("confirmationIcon")
        self.file_icon.setFixedSize(scale(44), scale(44))
        self.file_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header.addWidget(self.file_icon)

        heading_column = QVBoxLayout()
        heading_column.setSpacing(scale(2))
        heading = QLabel(tr("confirmation.title"))
        heading.setObjectName("panelHeading")
        heading_column.addWidget(heading)
        self.source_label = QLabel(tr("confirmation.source", domain=urlsplit(url).hostname or url))
        self.source_label.setObjectName("confirmationSource")
        self.source_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.source_label.setWordWrap(True)
        heading_column.addWidget(self.source_label)
        header.addLayout(heading_column, 1)
        content_layout.addLayout(header)

        metadata_frame = QFrame()
        metadata_frame.setObjectName("confirmationMetadata")
        metadata_grid = QFormLayout(metadata_frame)
        metadata_grid.setContentsMargins(scale(12), scale(10), scale(12), scale(10))
        metadata_grid.setHorizontalSpacing(scale(18))
        metadata_grid.setVerticalSpacing(scale(8))

        self.type_label = QLabel()
        self.type_label.setObjectName("confirmationType")
        self.type_label.setToolTip(content_type)
        self.type_label.setWordWrap(True)
        size_text = format_bytes(total_size) if total_size > 0 else tr("confirmation.unknown")
        if total_size > 0 and size_is_approximate:
            size_text = f"{tr('confirmation.approximate')} {size_text}"
        elif total_size > 0:
            size_text = f"{size_text} ({total_size:,} bytes)"
        self.size_label = QLabel(size_text)
        self.size_label.setObjectName("confirmationSize")
        self.size_label.setWordWrap(True)
        self.resume_label = QLabel(
            tr("confirmation.resume_yes")
            if resume_supported is True
            else tr("confirmation.resume_no")
            if resume_supported is False
            else tr("confirmation.unknown")
        )
        self.resume_label.setObjectName("confirmationResume")
        metadata_grid.addRow(tr("confirmation.file_type"), self.type_label)
        metadata_grid.addRow(tr("confirmation.file_size"), self.size_label)
        metadata_grid.addRow(tr("confirmation.resume"), self.resume_label)
        content_layout.addWidget(metadata_frame)

        # Format selection row for media URLs
        if self._is_media_url:
            self.format_button = QPushButton(tr("format.title"))
            self.format_button.setObjectName("confirmationFormatButton")
            self.format_button.setIcon(QIcon(icon_path("settings")))
            self.format_button.setToolTip(tr("context.select_format"))
            self.format_button.clicked.connect(self._open_format_picker)
            format_row = QHBoxLayout()
            format_row.addWidget(self.format_button)
            format_row.addStretch(1)
            format_widget = QWidget()
            format_widget.setLayout(format_row)
            content_layout.addWidget(format_widget)

        form = QFormLayout()
        form.setVerticalSpacing(scale(10))
        form.setHorizontalSpacing(scale(14))
        self.filename_edit = QLineEdit(filename)
        self.filename_edit.setObjectName("confirmationFilename")
        self.filename_edit.setAccessibleName(tr("confirmation.file_name"))
        self.filename_edit.setMinimumWidth(0)
        self.filename_edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        form.addRow(tr("confirmation.file_name"), self.filename_edit)

        location_row = QHBoxLayout()
        location_row.setSpacing(scale(8))
        self.directory_edit = QLineEdit(str(Path(directory).expanduser()))
        self.directory_edit.setObjectName("confirmationDirectory")
        self.directory_edit.setReadOnly(True)
        self.directory_edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.browse_button = QPushButton(tr("confirmation.choose_location"))
        self.browse_button.setIcon(QIcon(icon_path("folder")))
        self.browse_button.setAccessibleName(tr("confirmation.choose_location"))
        self.browse_button.clicked.connect(self._choose_directory)
        location_row.addWidget(self.directory_edit, 1)
        location_row.addWidget(self.browse_button)
        location_widget = QWidget()
        location_widget.setLayout(location_row)
        form.addRow(tr("confirmation.save_location"), location_widget)

        self.category_combo = QComboBox()
        for value, label_key in category_options:
            self.category_combo.addItem(tr(label_key), value)
        category_index = self.category_combo.findData(normalize_category(category))
        self.category_combo.setCurrentIndex(max(0, category_index))
        self.category_combo.setAccessibleName(tr("confirmation.category"))
        form.addRow(tr("confirmation.category"), self.category_combo)

        self.audio_quality_combo = QComboBox()
        self.audio_quality_combo.setObjectName("confirmationAudioQuality")
        self.audio_quality_combo.setAccessibleName(tr("confirmation.audio_quality"))
        for quality in ("128k", "192k", "320k"):
            label = (
                tr("confirmation.audio_quality_192")
                if quality == "192k"
                else tr("confirmation.audio_quality_128")
                if quality == "128k"
                else tr("confirmation.audio_quality_320")
            )
            self.audio_quality_combo.addItem(label, quality)
        quality_index = self.audio_quality_combo.findData(
            "192k" if audio_quality not in {"128k", "192k", "320k"} else audio_quality
        )
        self.audio_quality_combo.setCurrentIndex(max(0, quality_index))
        audio_quality_label = QLabel(tr("confirmation.audio_quality"))
        audio_quality_label.setObjectName("confirmationAudioQualityLabel")
        form.addRow(audio_quality_label, self.audio_quality_combo)
        content_layout.addLayout(form)

        self._show_audio_quality = show_audio_quality or normalize_category(category) == "Music"
        if self._show_audio_quality:
            current = Path(self.filename_edit.text())
            if current.suffix.lower() != ".mp3":
                self.filename_edit.setText(f"{current.stem}.mp3")
        self.category_combo.currentIndexChanged.connect(self._refresh_audio_quality_visibility)
        self.category_combo.currentIndexChanged.connect(self._refresh_audio_category_filename)
        self.category_combo.currentIndexChanged.connect(self._refresh_category_destination)
        if not self._custom_directory:
            self._refresh_category_destination()
        self._refresh_audio_quality_visibility()

        self.remember_checkbox = QCheckBox(tr("confirmation.remember_path"))
        self.remember_checkbox.setObjectName("confirmationRememberPath")
        self.remember_checkbox.setMinimumWidth(0)
        content_layout.addWidget(self.remember_checkbox)

        self.notice_label = QLabel(tr("confirmation.metadata_unavailable") if probe_error else "")
        self.notice_label.setObjectName("confirmationNotice")
        self.notice_label.setWordWrap(True)
        self.notice_label.setVisible(bool(probe_error))
        content_layout.addWidget(self.notice_label)

        self.validation_label = QLabel()
        self.validation_label.setObjectName("confirmationValidation")
        self.validation_label.setWordWrap(True)
        content_layout.addWidget(self.validation_label)
        content_layout.addStretch(1)

        scroll.setWidget(content)
        root.addWidget(scroll, 1)

        # Fixed footer with responsive buttons
        footer = QWidget()
        footer.setObjectName("confirmationFooter")
        actions = QHBoxLayout(footer)
        self._actions_layout = actions
        actions.setContentsMargins(scale(20), scale(12), scale(20), scale(20))
        actions.setSpacing(scale(8))
        self.download_now_button = QPushButton(tr("confirmation.download_now"))
        self.download_now_button.setObjectName("confirmationDownloadNow")
        self.download_now_button.setProperty("class", "proButtonPrimary")
        self.download_now_button.setIcon(QIcon(icon_path("download")))
        self.download_now_button.setDefault(True)
        self.download_now_button.setAutoDefault(True)
        self.queue_later_button = QPushButton(tr("confirmation.queue_later"))
        self.queue_later_button.setObjectName("confirmationQueueLater")
        self.queue_later_button.setProperty("class", "proButtonSecondary")
        self.cancel_button = QPushButton(tr("confirmation.cancel"))
        self.cancel_button.setObjectName("confirmationCancel")
        self.cancel_button.setProperty("class", "proButtonSecondary")
        for button in (self.download_now_button, self.queue_later_button, self.cancel_button):
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            button.setMinimumWidth(0)
        self.download_now_button.clicked.connect(lambda: self._accept_action("now"))
        self.queue_later_button.clicked.connect(lambda: self._accept_action("queue"))
        self.cancel_button.clicked.connect(self.reject)
        actions.addWidget(self.download_now_button)
        actions.addWidget(self.queue_later_button)
        actions.addWidget(self.cancel_button)
        root.addWidget(footer)

        # The footer buttons carry long translated labels whose size hints push
        # the layout minimum above 600 px. Allow shrinking to ~300 px so the
        # actions can stack compactly on small laptops instead of clamping the
        # window wide.
        self.setMinimumWidth(300)

        self.filename_edit.textChanged.connect(self._refresh_file_details)
        self._refresh_file_details(self.filename_edit.text())
        self._update_responsive_layout(self.width())

        fit_dialog_to_screen(self, preferred_width=560, preferred_height=560)

    def minimumSize(self) -> QSize:
        """Allow the window to shrink below the footer buttons' preferred width.

        The three footer buttons carry long translated labels, which push the
        layout minimum above 600 px. A 380 px wide window must still be
        reachable so the actions can stack compactly on small laptops.
        """
        minimum = super().minimumSize()
        return QSize(min(minimum.width(), 300), minimum.height())

    @property
    def action(self) -> str:
        return self._action

    @property
    def filename(self) -> str:
        return sanitize_filename(self.filename_edit.text())

    @property
    def destination(self) -> str:
        return str(Path(self.directory_edit.text()).expanduser() / self.filename)

    @property
    def audio_quality(self) -> str:
        return str(self.audio_quality_combo.currentData() or "192k")

    @property
    def category(self) -> str:
        return normalize_category(str(self.category_combo.currentData() or "General"))

    @property
    def remember_path(self) -> bool:
        return self.remember_checkbox.isChecked()

    def _refresh_file_details(self, filename: str) -> None:
        suffix = Path(filename).suffix.lower()
        extension = suffix.lstrip(".").upper() or tr("confirmation.unknown")
        mime_type = self.type_label.toolTip()
        self.type_label.setText(f"{extension} ({mime_type})" if mime_type else extension)
        icon = QFileIconProvider().icon(QFileInfo(filename))
        if icon.isNull():
            icon = QIcon(icon_path("download"))
        self.file_icon.setPixmap(icon.pixmap(QSize(scale(36), scale(36))))

    def _refresh_audio_category_filename(self) -> None:
        current_category = normalize_category(str(self.category_combo.currentData() or ""))
        current = Path(self.filename_edit.text())
        if current_category == "Music":
            if current.suffix.lower() != ".mp3":
                self.filename_edit.setText(f"{current.stem}.mp3")
            return
        if current_category:
            initial = Path(self._initial_filename)
            if initial.suffix.lower() == ".mp3" and current_category != "Music":
                return
            if current.suffix.lower() == ".mp3" and initial.suffix.lower() != ".mp3":
                self.filename_edit.setText(f"{current.stem}{initial.suffix}")

    def _refresh_category_destination(self) -> None:
        """Retarget the default category folder when the category changes."""
        if self._custom_directory:
            return
        category = normalize_category(str(self.category_combo.currentData() or "General"))
        current = Path(self.directory_edit.text()).expanduser()

        if (
            current.name == "Aurelia Download Manager"
            or current.parent.name == "Aurelia Download Manager"
        ):
            self.directory_edit.setText(str(category_directory(current, category)))
        else:
            self.directory_edit.setText(str(category_directory(self._initial_directory, category)))

    def _refresh_audio_quality_visibility(self) -> None:
        is_audio_category = (
            normalize_category(str(self.category_combo.currentData() or "")) == "Music"
        )
        self.audio_quality_combo.setVisible(self._show_audio_quality or is_audio_category)
        audio_label = self.findChild(QLabel, "confirmationAudioQualityLabel")
        if audio_label is not None:
            audio_label.setVisible(self._show_audio_quality or is_audio_category)

    def _choose_directory(self) -> None:
        selected = QFileDialog.getExistingDirectory(
            self, tr("confirmation.choose_location"), self.directory_edit.text()
        )
        if selected:
            self._custom_directory = True
            self.directory_edit.setText(str(Path(selected).resolve()))

    def _accept_action(self, action: str) -> None:
        raw_name = self.filename_edit.text().strip()
        if not raw_name:
            self.validation_label.setText(tr("confirmation.name_required"))
            return
        filename = sanitize_filename(raw_name)
        self.filename_edit.setText(filename)
        target = Path(self.directory_edit.text()).expanduser() / filename
        if target.exists():
            self.validation_label.setText(tr("confirmation.file_exists"))
            return
        self.validation_label.clear()
        self._action = action
        self.accept()

    def _update_responsive_layout(self, width: int) -> None:
        direction = (
            QBoxLayout.Direction.TopToBottom if width < 520 else QBoxLayout.Direction.LeftToRight
        )
        self._actions_layout.setDirection(direction)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._update_responsive_layout(event.size().width())

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._accept_action("now")
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape:
            self.reject()
            event.accept()
            return
        super().keyPressEvent(event)

    def showEvent(self, event: object) -> None:
        super().showEvent(event)  # type: ignore[arg-type]
        self.setWindowOpacity(0.0)
        self._fade_animation = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade_animation.setDuration(160)
        self._fade_animation.setStartValue(0.0)
        self._fade_animation.setEndValue(1.0)
        self._fade_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade_animation.start()

    def _check_media_url(self, url: str) -> bool:
        """Check if the URL is from a known media hosting site."""
        from urllib.parse import urlsplit

        hostname = (urlsplit(url).hostname or "").lower().removeprefix("www.")
        return any(
            hostname == domain or hostname.endswith("." + domain) for domain in MEDIA_HOSTNAMES
        )

    def _open_format_picker(self) -> None:
        """Open the format picker dialog for media URLs."""
        # Import here to avoid circular imports
        from download_manager.config_models import YtDlpConfig

        # Create minimal configs for format probing
        yt_dlp_config = YtDlpConfig()

        # Create media extractor and format prober
        media_extractor = MediaExtractor(yt_dlp_config)
        format_prober = FormatProber(media_extractor)

        # Show probing dialog
        probing_dialog = FormatProbingDialog(self)
        probing_dialog.cancelled.connect(lambda: None)

        def do_probe() -> None:
            import asyncio

            try:
                formats = asyncio.run(format_prober.probe(self.url))
                probing_dialog.accept()
                if formats and formats.formats:
                    # Check if any format has video
                    has_video = any(f.has_video for f in formats.formats)
                    # Convert FormatChoice to dict for FormatPickerDialog
                    format_dicts: list[dict[str, object]] = [
                        {
                            "selector": f.selector,
                            "label": f.label,
                            "ext": f.ext,
                            "height": f.height,
                            "vcodec": f.vcodec,
                            "acodec": f.acodec,
                            "has_video": f.has_video,
                            "filesize": f.filesize,
                            "size_is_approximate": f.size_is_approximate,
                            "compatible": f.compatible,
                        }
                        for f in formats.formats
                    ]
                    picker = FormatPickerDialog(
                        title=tr("format.title"),
                        formats=format_dicts,
                        parent=self,
                        has_video=has_video,
                    )
                    if picker.exec() == QDialog.DialogCode.Accepted:
                        self._selected_format_selector = picker.selected_selector()
                        self._selected_format_target = picker.selected_target()
                        self._selected_format_quality = picker.selected_quality()
                        # Update button text to show selection
                        if self._selected_format_selector:
                            self.format_button.setText(
                                tr("format.title") + f": {self._selected_format_selector}"
                            )
                        else:
                            self.format_button.setText(
                                tr("format.title") + f": {tr('format.automatic')}"
                            )
                else:
                    QMessageBox.warning(
                        self,
                        tr("format.probe_failed", error="No formats found"),
                        tr("format.probe_failed", error="Could not read available qualities"),
                    )
            except Exception as e:
                probing_dialog.reject()
                QMessageBox.warning(
                    self,
                    tr("format.probe_failed", error=str(e)),
                    tr("format.probe_failed", error="Could not read available qualities"),
                )

        # Run probe in background
        from PySide6.QtCore import QTimer

        QTimer.singleShot(100, do_probe)
        probing_dialog.exec()

    @property
    def format_selector(self) -> str:
        """Return the selected yt-dlp format selector."""
        return self._selected_format_selector

    @property
    def format_target(self) -> str:
        """Return the selected output format target."""
        return self._selected_format_target

    @property
    def format_quality(self) -> str:
        """Return the selected audio quality/bitrate."""
        return self._selected_format_quality
