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

"""Embedded settings page for the SaaS dashboard workspace.

This is a non-modal settings surface that lives inside the main window's
workspace stack, surfacing the most-used settings inline instead of opening a
full dialog.  It emits :attr:`save_requested`, :attr:`settings_applied` and
:attr:`open_full_dialog_requested` so the parent window can wire them to the
existing settings machinery.
"""

from __future__ import annotations

import contextlib
from pathlib import Path

from PySide6.QtCore import QSettings, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from download_manager.config import (
    DEFAULT_DOWNLOAD_DIRECTORY,
    DEFAULT_MAX_CONCURRENT_DOWNLOADS,
    ensure_download_directory,
)
from download_manager.config_manager import ConfigManager
from download_manager.i18n import tr
from download_manager.ui.theme import scale
from download_manager.ui.widgets import icon_button

__all__ = ["SettingsWidget"]


class SettingsWidget(QWidget):
    """Inline settings page shown inside the main workspace stack.

    Signals
    -------
    save_requested
        Emitted when the user asks to persist the current values.
    settings_applied
        Emitted after values have been applied to the active config.
    open_full_dialog_requested
        Emitted when the user wants the full SettingsDialog instead.
    """

    save_requested = Signal()
    settings_applied = Signal()
    open_full_dialog_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("settingsWidget")
        self.config_manager = ConfigManager()
        self.settings = QSettings("AditSoft Technologies Ltd.", "Aurelia Download Manager")

        self._build_ui()
        self.sync_from_config()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        scroll = QScrollArea()
        scroll.setObjectName("settingsScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("settingsContent")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(scale(24), scale(20), scale(24), scale(20))
        layout.setSpacing(scale(16))

        heading = QLabel(tr("settings.title"))
        heading.setObjectName("settingsHeading")
        layout.addWidget(heading)

        sub = QLabel(
            tr("settings.subtitle", default="Configure download behaviour and appearance.")
        )
        sub.setObjectName("settingsSubheading")
        layout.addWidget(sub)

        # ---- Download section card ----
        download_card = QFrame()
        download_card.setObjectName("settingsCard")
        download_card.setProperty("surface", "settingsCard")
        download_layout = QGridLayout(download_card)
        download_layout.setContentsMargins(scale(16), scale(16), scale(16), scale(16))
        download_layout.setHorizontalSpacing(scale(12))
        download_layout.setVerticalSpacing(scale(10))

        download_heading = QLabel(tr("settings.download_section"))
        download_heading.setObjectName("settingsHeading")
        download_layout.addWidget(download_heading, 0, 0, 1, 2)

        # Output directory
        dir_label = QLabel(tr("settings.output_directory"))
        dir_label.setObjectName("settingsSubheading")
        download_layout.addWidget(dir_label, 1, 0)

        self.output_directory_edit = QLineEdit()
        self.output_directory_edit.setReadOnly(True)
        self.output_directory_edit.setObjectName("outputDirectoryEdit")
        download_layout.addWidget(self.output_directory_edit, 2, 0, 1, 1)

        browse_button = icon_button(tr("settings.browse"), "folder", style_class="secondary")
        browse_button.setObjectName("settingsBrowseButton")
        browse_button.clicked.connect(self._choose_output_directory)
        download_layout.addWidget(browse_button, 2, 1)

        # Workers
        workers_label = QLabel(tr("settings.workers"))
        workers_label.setObjectName("settingsSubheading")
        download_layout.addWidget(workers_label, 3, 0)

        self.workers_spin = QSpinBox()
        self.workers_spin.setRange(1, 32)
        self.workers_spin.setValue(16)
        download_layout.addWidget(self.workers_spin, 4, 0)

        # Max concurrent
        concurrent_label = QLabel(tr("settings.concurrent_downloads"))
        concurrent_label.setObjectName("settingsSubheading")
        download_layout.addWidget(concurrent_label, 3, 1)

        self.concurrent_spin = QSpinBox()
        self.concurrent_spin.setRange(1, 4096)
        self.concurrent_spin.setValue(DEFAULT_MAX_CONCURRENT_DOWNLOADS)
        download_layout.addWidget(self.concurrent_spin, 4, 1)

        layout.addWidget(download_card)

        # ---- Appearance section card ----
        appearance_card = QFrame()
        appearance_card.setObjectName("settingsCard")
        appearance_layout = QGridLayout(appearance_card)
        appearance_layout.setContentsMargins(scale(16), scale(16), scale(16), scale(16))
        appearance_layout.setHorizontalSpacing(scale(12))
        appearance_layout.setVerticalSpacing(scale(10))

        appearance_heading = QLabel(tr("settings.appearance_section"))
        appearance_heading.setObjectName("settingsHeading")
        appearance_layout.addWidget(appearance_heading, 0, 0, 1, 2)

        theme_label = QLabel(tr("settings.theme"))
        theme_label.setObjectName("settingsSubheading")
        appearance_layout.addWidget(theme_label, 1, 0)

        self.theme_combo = QComboBox()
        self.theme_combo.addItem(tr("theme.light"), "light")
        self.theme_combo.addItem(tr("theme.dark"), "dark")
        self.theme_combo.addItem(tr("theme.system"), "system")
        appearance_layout.addWidget(self.theme_combo, 2, 0)

        # Language
        language_label = QLabel(tr("settings.language"))
        language_label.setObjectName("settingsSubheading")
        appearance_layout.addWidget(language_label, 1, 1)

        self.language_combo = QComboBox()
        self.language_combo.addItem(tr("settings.language_en"), "en")
        self.language_combo.addItem(tr("settings.language_es"), "es")
        self.language_combo.addItem(tr("settings.language_de"), "de")
        appearance_layout.addWidget(self.language_combo, 2, 1)

        layout.addWidget(appearance_card)

        # ---- Features section card ----
        features_card = QFrame()
        features_card.setObjectName("settingsCard")
        features_layout = QGridLayout(features_card)
        features_layout.setContentsMargins(scale(16), scale(16), scale(16), scale(16))
        features_layout.setHorizontalSpacing(scale(12))
        features_layout.setVerticalSpacing(scale(10))

        features_heading = QLabel(tr("settings.features_section"))
        features_heading.setObjectName("settingsHeading")
        features_layout.addWidget(features_heading, 0, 0, 1, 2)

        self.auto_start_checkbox = QCheckBox(tr("settings.auto_start_downloads"))
        self.auto_start_checkbox.setObjectName("autoStartCheckbox")
        features_layout.addWidget(self.auto_start_checkbox, 1, 0, 1, 2)

        self.duplicate_checkbox = QCheckBox(tr("settings.warn_duplicates"))
        self.duplicate_checkbox.setObjectName("duplicateCheckbox")
        features_layout.addWidget(self.duplicate_checkbox, 2, 0, 1, 2)

        self.completion_sound_checkbox = QCheckBox(tr("settings.completion_sound_enabled"))
        self.completion_sound_checkbox.setObjectName("completionSoundCheckbox")
        features_layout.addWidget(self.completion_sound_checkbox, 3, 0, 1, 2)

        layout.addWidget(features_card)

        layout.addStretch(1)
        scroll.setWidget(content)
        root_layout.addWidget(scroll, 1)

        # ---- Action bar ----
        action_bar = QFrame()
        action_bar.setObjectName("settingsSaveBar")
        action_layout = QHBoxLayout(action_bar)
        action_layout.setContentsMargins(scale(16), scale(12), scale(16), scale(12))
        action_layout.setSpacing(scale(10))

        self.feedback_label = QLabel()
        self.feedback_label.setObjectName("settingsFeedback")
        self.feedback_label.hide()
        action_layout.addWidget(self.feedback_label)

        action_layout.addStretch(1)

        open_dialog_button = icon_button(tr("settings.open_full_dialog"), style_class="secondary")
        open_dialog_button.setObjectName("openFullSettingsButton")
        open_dialog_button.clicked.connect(self.open_full_dialog_requested.emit)
        action_layout.addWidget(open_dialog_button)

        save_button = icon_button(tr("settings.save"), style_class="primaryAction")
        save_button.setObjectName("saveSettingsButton")
        save_button.clicked.connect(self._on_save)
        action_layout.addWidget(save_button)

        root_layout.addWidget(action_bar)

    # ------------------------------------------------------------------
    # Config sync
    # ------------------------------------------------------------------

    def sync_from_config(self) -> None:
        """Read current config values into the controls."""
        download = self.config_manager.get_section("download")
        network = self.config_manager.get_section("network")
        appearance = self.config_manager.get_section("appearance")

        output_dir = str(download.get("output_directory", DEFAULT_DOWNLOAD_DIRECTORY))
        self.output_directory_edit.setText(output_dir)
        self.output_directory_edit.setToolTip(output_dir)

        self.workers_spin.setValue(int(download.get("workers", 16)))
        self.concurrent_spin.setValue(
            int(network.get("max_concurrent_downloads", DEFAULT_MAX_CONCURRENT_DOWNLOADS))
        )

        theme = str(appearance.get("theme", "light"))
        index = self.theme_combo.findData(theme)
        if index >= 0:
            self.theme_combo.setCurrentIndex(index)

        language = str(appearance.get("language", "en"))
        index = self.language_combo.findData(language)
        if index >= 0:
            self.language_combo.setCurrentIndex(index)

        self.auto_start_checkbox.setChecked(bool(download.get("auto_start_downloads", False)))
        self.duplicate_checkbox.setChecked(bool(download.get("warn_duplicates", True)))
        self.completion_sound_checkbox.setChecked(
            bool(self.settings.value("completion_sound_enabled", True))
        )

    def _on_save(self) -> None:
        """Persist the current control values and emit signals."""
        download = self.config_manager.get_section("download")
        download["output_directory"] = self.output_directory_edit.text()
        download["workers"] = self.workers_spin.value()
        self.config_manager.update_section("download", download)

        network = self.config_manager.get_section("network")
        network["max_concurrent_downloads"] = self.concurrent_spin.value()
        self.config_manager.update_section("network", network)

        appearance = self.config_manager.get_section("appearance")
        appearance["theme"] = str(self.theme_combo.currentData())
        appearance["language"] = str(self.language_combo.currentData())
        self.config_manager.update_section("appearance", appearance)

        self.settings.setValue(
            "completion_sound_enabled", self.completion_sound_checkbox.isChecked()
        )

        with contextlib.suppress(OSError):
            ensure_download_directory(Path(download["output_directory"]))

        self.config_manager.save()
        self.feedback_label.setText(tr("settings.saved"))
        self.feedback_label.show()
        self.save_requested.emit()
        self.settings_applied.emit()

    def _choose_output_directory(self) -> None:
        current = self.output_directory_edit.text() or str(Path.home())
        directory = QFileDialog.getExistingDirectory(self, tr("settings.choose_directory"), current)
        if directory:
            self.output_directory_edit.setText(directory)
            self.output_directory_edit.setToolTip(directory)
