from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QIcon, QKeySequence, QResizeEvent
from PySide6.QtWidgets import (
    QBoxLayout,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from download_manager.i18n import tr
from download_manager.progress import format_bytes
from download_manager.ui.theme import asset_path, fit_dialog_to_screen, scale


class DuplicateWarningDialog(QDialog):
    def __init__(
        self,
        filename: str,
        file_size: int,
        existing_file_path: str,
        downloaded_date: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("duplicateWarningDialog")
        self.setWindowTitle(tr("duplicate.title"))
        self.setModal(True)
        self._existing_file_path = (
            Path(existing_file_path).expanduser() if existing_file_path else None
        )
        self._downloaded_date = downloaded_date
        self._action = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Scrollable content area for small screens
        scroll = QScrollArea(self)
        scroll.setObjectName("duplicateDetailsScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        content = QWidget(self)
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(scale(24), scale(20), scale(24), scale(20))
        content_layout.setSpacing(scale(16))
        heading = QLabel(tr("duplicate.heading"))
        heading.setObjectName("panelHeading")
        content_layout.addWidget(heading)

        details = QFormLayout()
        details.setVerticalSpacing(scale(10))
        details.setHorizontalSpacing(scale(14))
        self.filename_label = QLabel(filename)
        self.filename_label.setObjectName("panelValue")
        self.filename_label.setWordWrap(True)
        self.size_label = QLabel(
            format_bytes(file_size) if file_size > 0 else tr("confirmation.unknown")
        )
        self.size_label.setObjectName("panelValue")
        self.location_label = QLabel(existing_file_path or tr("duplicate.location_unknown"))
        self.location_label.setObjectName("panelValue")
        self.location_label.setWordWrap(True)
        self.location_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        details.addRow(tr("duplicate.file_name"), self.filename_label)
        details.addRow(tr("duplicate.file_size"), self.size_label)
        details.addRow(tr("duplicate.location"), self.location_label)
        if downloaded_date:
            details.addRow(tr("duplicate.downloaded"), QLabel(self._format_date(downloaded_date)))
        content_layout.addLayout(details)

        self.missing_warning = QLabel()
        self.missing_warning.setObjectName("panelValue")
        self.missing_warning.setWordWrap(True)
        self.missing_warning.setText(
            tr("duplicate.file_missing", date=self._format_date(downloaded_date))
            if downloaded_date and not self._existing_file_path_exists()
            else ""
        )
        self.missing_warning.setVisible(bool(self.missing_warning.text()))
        content_layout.addWidget(self.missing_warning)
        content_layout.addStretch(1)

        scroll.setWidget(content)
        root.addWidget(scroll, 1)

        # Fixed footer with responsive buttons
        footer = QWidget()
        footer.setObjectName("duplicateFooter")
        footer_layout = QHBoxLayout(footer)
        self._actions_layout = footer_layout
        footer_layout.setContentsMargins(scale(24), scale(12), scale(24), scale(20))
        footer_layout.setSpacing(scale(10))
        self.open_button = QPushButton(tr("duplicate.open_existing"))
        self.open_button.setObjectName("PrimaryBtn")
        self.open_button.setIcon(QIcon(asset_path("folder.svg")))
        self.open_button.setEnabled(self._open_target() is not None)
        self.open_button.clicked.connect(self._open_existing)

        self.rename_button = QPushButton(tr("duplicate.download_rename"))
        self.rename_button.setObjectName("secondary")
        self.rename_button.setIcon(QIcon(asset_path("download.svg")))
        self.rename_button.clicked.connect(self._download_renamed)

        self.cancel_button = QPushButton(tr("confirmation.cancel"))
        self.cancel_button.setObjectName("secondary")
        self.cancel_button.setShortcut(QKeySequence(Qt.Key.Key_Escape))
        self.cancel_button.clicked.connect(self.reject)
        footer_layout.addWidget(self.open_button)
        footer_layout.addWidget(self.rename_button)
        footer_layout.addWidget(self.cancel_button)
        root.addWidget(footer)

        fit_dialog_to_screen(self, preferred_width=520, preferred_height=440)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._actions_layout.setDirection(
            QBoxLayout.Direction.TopToBottom
            if event.size().width() < 520
            else QBoxLayout.Direction.LeftToRight
        )

    @property
    def action(self) -> str:
        return self._action

    def _format_date(self, value: str) -> str:
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return value
        return (
            parsed.astimezone().strftime("%x %H:%M")
            if parsed.tzinfo
            else parsed.strftime("%x %H:%M")
        )

    def _existing_file_path_exists(self) -> bool:
        if self._existing_file_path is None:
            return False
        return self._existing_file_path.exists()

    def _open_target(self) -> Path | None:
        path = self._existing_file_path
        if path is None:
            return None
        if path.is_file() or path.is_dir():
            return path
        parent = path.parent
        return parent if parent.is_dir() else None

    def _open_existing(self) -> None:
        target = self._open_target()
        if target is None:
            self.open_button.setEnabled(False)
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))
        self._action = "open"
        self.accept()

    def _download_renamed(self) -> None:
        self._action = "rename"
        self.accept()
