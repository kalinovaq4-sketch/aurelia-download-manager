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

"""First-run preferences that make the first download ready to start."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from download_manager.__version__ import __version__
from download_manager.i18n import tr
from download_manager.ui.theme import build_stylesheet, scale

if TYPE_CHECKING:
    from download_manager.config_manager import ConfigManager


class SetupDialog(QDialog):
    """First-run setup for downloads folder and startup behavior."""

    def __init__(
        self,
        config_manager: ConfigManager,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("setup.title"))
        self.setObjectName("setupDialog")
        self.setModal(True)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.WindowCloseButtonHint)

        self.config_manager = config_manager
        screen = parent.screen() if parent is not None else QApplication.primaryScreen()
        available = screen.availableGeometry() if screen is not None else None
        available_width = available.width() if available is not None else scale(600)
        available_height = available.height() if available is not None else scale(420)
        self.setMinimumSize(min(scale(320), available_width), min(scale(240), available_height))
        self.resize(min(scale(600), available_width), min(scale(420), available_height))

        self._build_ui()
        self.setStyleSheet(build_stylesheet())

    # ------------------------------------------------------------------ build

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(scale(16), scale(16), scale(16), scale(16))
        outer.setSpacing(scale(8))

        self.content_scroll = QScrollArea(self)
        self.content_scroll.setWidgetResizable(True)
        self.content_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.content_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.content_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        content = QWidget()
        content.setObjectName("setupContent")
        root = QVBoxLayout(content)
        root.setContentsMargins(scale(8), scale(6), scale(8), scale(10))
        root.setSpacing(scale(12))

        title = QLabel(tr("setup.title"))
        title.setObjectName("setupTitle")
        title.setProperty("class", "glassTitle")
        root.addWidget(title)

        subtitle = QLabel(tr("setup.subtitle", version=__version__))
        subtitle.setObjectName("setupSubtitle")
        subtitle.setProperty("class", "glassSubtitle")
        root.addWidget(subtitle)

        intro = QLabel(tr("setup.intro"))
        intro.setObjectName("setupIntro")
        intro.setWordWrap(True)
        root.addWidget(intro)

        preferences = QFormLayout()
        preferences.setVerticalSpacing(scale(14))
        preferences.setHorizontalSpacing(scale(12))
        preferences.setContentsMargins(0, scale(8), 0, scale(8))

        self.download_directory_edit = QLineEdit()
        self.download_directory_edit.setObjectName("setupDownloadDirectory")
        self.download_directory_edit.setReadOnly(True)
        configured_directory = self.config_manager.get("download.output_directory", "~/Downloads")
        self.download_directory_edit.setText(str(Path(configured_directory).expanduser()))
        self.download_directory_edit.setToolTip(self.download_directory_edit.text())
        self.download_directory_edit.setMinimumWidth(scale(120))

        self.browse_button = QPushButton(tr("button.browse"))
        self.browse_button.setObjectName("setupBrowse")
        self.browse_button.setProperty("class", "secondary")
        self.browse_button.clicked.connect(self._choose_download_directory)

        directory_row = QHBoxLayout()
        directory_row.setSpacing(scale(8))
        directory_row.addWidget(self.download_directory_edit, 1)
        directory_row.addWidget(self.browse_button)
        preferences.addRow(tr("settings.download_directory"), directory_row)

        self.auto_start_checkbox = QCheckBox(tr("settings.auto_start_downloads"))
        self.auto_start_checkbox.setToolTip(tr("settings.auto_start_downloads_tooltip"))
        self.auto_start_checkbox.setChecked(
            bool(self.config_manager.get("features.auto_start_downloads", False))
        )
        preferences.addRow("", self.auto_start_checkbox)

        self.auto_start_service_checkbox = QCheckBox(tr("settings.auto_start"))
        self.auto_start_service_checkbox.setToolTip(tr("settings.auto_start_tooltip"))
        self.auto_start_service_checkbox.setChecked(
            bool(self.config_manager.get("features.auto_start", False))
        )
        preferences.addRow("", self.auto_start_service_checkbox)

        self.auto_resume_checkbox = QCheckBox(tr("settings.auto_resume_incomplete"))
        self.auto_resume_checkbox.setToolTip(tr("settings.auto_resume_incomplete_tooltip"))
        self.auto_resume_checkbox.setChecked(
            bool(self.config_manager.get("features.auto_resume_incomplete", False))
        )
        preferences.addRow("", self.auto_resume_checkbox)
        root.addLayout(preferences)
        root.addStretch(1)
        self.content_scroll.setWidget(content)
        outer.addWidget(self.content_scroll, 1)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, scale(8), 0, 0)
        footer.setSpacing(scale(12))

        self.skip_button = QPushButton(tr("setup.skip"))
        self.skip_button.setObjectName("setupSkip")
        self.skip_button.setProperty("class", "glassButton")
        self.skip_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.skip_button.clicked.connect(self._skip_and_accept)
        footer.addWidget(self.skip_button)

        footer.addStretch()

        self.finish_button = QPushButton(tr("setup.finish"))
        self.finish_button.setObjectName("setupFinish")
        self.finish_button.setProperty("class", "glassButton primary")
        self.finish_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.finish_button.setDefault(True)
        self.finish_button.setEnabled(True)
        self.finish_button.clicked.connect(self._finish_and_accept)
        footer.addWidget(self.finish_button)

        outer.addLayout(footer)

    # ------------------------------------------------------------------ logic

    def _choose_download_directory(self) -> None:
        selected = QFileDialog.getExistingDirectory(
            self, tr("dialog.choose_directory"), self.download_directory_edit.text()
        )
        if selected:
            self.download_directory_edit.setText(str(Path(selected).resolve()))
            self.download_directory_edit.setToolTip(self.download_directory_edit.text())

    def _skip_and_accept(self) -> None:
        self.config_manager.set("setup.completed", True)
        self.config_manager.save()
        self.accept()

    def _finish_and_accept(self) -> None:
        directory = Path(self.download_directory_edit.text()).expanduser()
        try:
            directory.mkdir(parents=True, exist_ok=True)
            if not directory.is_dir():
                raise OSError("The selected path is not a folder.")
        except OSError:
            QMessageBox.warning(
                self,
                tr("setup.title"),
                tr("setup.directory_unavailable", path=str(directory)),
            )
            return

        download = self.config_manager.get_section("download")
        download["output_directory"] = str(directory.resolve())
        self.config_manager.update_section("download", download)

        features = self.config_manager.get_section("features")
        features["auto_start_downloads"] = self.auto_start_checkbox.isChecked()
        features["auto_start"] = self.auto_start_service_checkbox.isChecked()
        features["auto_resume_incomplete"] = self.auto_resume_checkbox.isChecked()
        self.config_manager.update_section("features", features)

        self.config_manager.set("setup.completed", True)
        self.config_manager.save()
        self.accept()
