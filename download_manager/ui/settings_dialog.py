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

from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from download_manager.browser_setup import (
    INSTALL_DIR,
    bridge_is_running,
    browser_guides,
    install_extension_files,
    show_setup_guide,
    start_background_bridge,
)
from download_manager.i18n import get_supported_languages, tr
from download_manager.startup_manager import WindowsStartupManager
from download_manager.ui.motion import press_feedback
from download_manager.ui.theme import scale
from download_manager.ui.widgets import icon_button

# ---------------------------------------------------------------------------
# Settings Dialog
# ---------------------------------------------------------------------------


class SettingsDialog(QDialog):
    """Application settings dialog with tabbed interface."""

    def __init__(self, parent: Any) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("settings.title"))
        self.setObjectName("settingsDialog")
        screen = parent.screen()
        geom = screen.availableGeometry()
        self.setMinimumSize(
            min(scale(560), geom.width()),
            min(scale(480), geom.height()),
        )
        self.resize(
            min(scale(600), geom.width()),
            min(scale(520), geom.height()),
        )
        self.parent_window = parent

        # The dialog edits the live ConfigManager held by the window; it cannot
        # stand alone, so require the parent rather than crashing on attribute
        # access later.
        self.config_manager = parent.config_manager
        self.startup_manager = WindowsStartupManager()
        self._build_ui()
        self._load_settings()

    @staticmethod
    def _wrap_tab(content: QWidget) -> QScrollArea:
        """Wrap tab content in a scroll area so it never clips on constrained screens."""
        scroll = QScrollArea()
        scroll.setObjectName("settingsTabScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setWidget(content)
        return scroll

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(scale(24), scale(24), scale(24), scale(24))
        layout.setSpacing(scale(16))

        self.tabs = QTabWidget()
        self.tabs.setObjectName("settingsTabs")
        layout.addWidget(self.tabs)

        self._build_general_tab()
        self._build_download_tab()
        self._build_network_tab()
        self._build_media_tab()
        self._build_browser_tab()
        self._build_appearance_tab()
        self._build_advanced_tab()

        button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        button_box.accepted.connect(self._save_and_accept)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)

    def _build_general_tab(self) -> None:
        tab = QWidget()
        tab_layout = QFormLayout(tab)
        tab_layout.setVerticalSpacing(scale(12))
        tab_layout.setContentsMargins(scale(16), scale(16), scale(16), scale(16))

        self.download_dir_label = QLabel()
        self.download_dir_label.setWordWrap(True)
        self.download_dir_button = icon_button(
            tr("button.browse"), "folder", style_class="secondary"
        )
        self.download_dir_button.clicked.connect(self._choose_download_dir)

        dir_row = QHBoxLayout()
        dir_row.addWidget(self.download_dir_label, 1)
        dir_row.addWidget(self.download_dir_button)
        tab_layout.addRow(tr("settings.download_directory"), dir_row)

        self.max_concurrent_downloads_spin = QSpinBox()
        self.max_concurrent_downloads_spin.setRange(1, 4096)
        self.max_concurrent_downloads_spin.setToolTip(
            tr("settings.max_concurrent_downloads_tooltip")
        )
        tab_layout.addRow(
            tr("settings.max_concurrent_downloads"), self.max_concurrent_downloads_spin
        )

        self.clipboard_checkbox = QCheckBox(tr("settings.monitor_clipboard"))
        self.clipboard_checkbox.setToolTip(tr("settings.monitor_clipboard_tooltip"))
        tab_layout.addRow("", self.clipboard_checkbox)

        self.notifications_checkbox = QCheckBox(tr("settings.show_notifications"))
        tab_layout.addRow("", self.notifications_checkbox)

        self.completion_sound_checkbox = QCheckBox(tr("settings.completion_sound"))
        self.completion_sound_checkbox.setChecked(
            bool(self.parent_window.database.get_setting("completion_sound_enabled", True))
        )
        tab_layout.addRow("", self.completion_sound_checkbox)

        self.auto_open_checkbox = QCheckBox(tr("settings.auto_open_folder"))
        tab_layout.addRow("", self.auto_open_checkbox)

        self.smart_queue_checkbox = QCheckBox(tr("settings.smart_queue"))
        self.smart_queue_checkbox.setToolTip(tr("settings.smart_queue_tooltip"))
        tab_layout.addRow("", self.smart_queue_checkbox)

        self.auto_start_checkbox = QCheckBox(tr("settings.auto_start"))
        self.auto_start_checkbox.setToolTip(tr("settings.auto_start_tooltip"))
        tab_layout.addRow("", self.auto_start_checkbox)

        self.auto_start_app_checkbox = QCheckBox(tr("settings.auto_start_app"))
        self.auto_start_app_checkbox.setToolTip(tr("settings.auto_start_app_tooltip"))
        startup_enabled = self.startup_manager.is_enabled()
        self.auto_start_app_checkbox.setChecked(startup_enabled)
        self.auto_start_app_checkbox.setEnabled(self.startup_manager.can_enable or startup_enabled)
        tab_layout.addRow("", self.auto_start_app_checkbox)

        self.auto_start_downloads_checkbox = QCheckBox(tr("settings.auto_start_downloads"))
        self.auto_start_downloads_checkbox.setToolTip(tr("settings.auto_start_downloads_tooltip"))
        tab_layout.addRow("", self.auto_start_downloads_checkbox)

        self.auto_resume_incomplete_checkbox = QCheckBox(tr("settings.auto_resume_incomplete"))
        self.auto_resume_incomplete_checkbox.setToolTip(
            tr("settings.auto_resume_incomplete_tooltip")
        )
        tab_layout.addRow("", self.auto_resume_incomplete_checkbox)

        self.tabs.addTab(self._wrap_tab(tab), tr("tab.general"))

    def _build_download_tab(self) -> None:
        tab = QWidget()
        tab_layout = QFormLayout(tab)
        tab_layout.setVerticalSpacing(scale(12))
        tab_layout.setContentsMargins(scale(16), scale(16), scale(16), scale(16))

        self.workers_spin = QSpinBox()
        self.workers_spin.setRange(1, 512)
        self.workers_spin.setToolTip(tr("settings.workers_tooltip"))
        tab_layout.addRow(tr("settings.segments_per_file"), self.workers_spin)

        self.chunk_size_spin = QSpinBox()
        self.chunk_size_spin.setRange(64, 65536)
        self.chunk_size_spin.setSuffix(" KB")
        self.chunk_size_spin.setSingleStep(64)
        self.chunk_size_spin.setToolTip(tr("settings.chunk_size_tooltip"))
        tab_layout.addRow(tr("settings.chunk_size"), self.chunk_size_spin)

        self.concat_buffer_spin = QSpinBox()
        self.concat_buffer_spin.setRange(64, 65536)
        self.concat_buffer_spin.setSuffix(" KB")
        self.concat_buffer_spin.setSingleStep(64)
        tab_layout.addRow(tr("settings.concat_buffer"), self.concat_buffer_spin)

        # yt-dlp accelerated fragment download settings
        self.yt_dlp_concurrent_fragments_spin = QSpinBox()
        self.yt_dlp_concurrent_fragments_spin.setRange(1, 256)
        self.yt_dlp_concurrent_fragments_spin.setToolTip(
            tr("settings.yt_dlp_concurrent_fragments_tooltip")
        )
        tab_layout.addRow(
            tr("settings.yt_dlp_concurrent_fragments"), self.yt_dlp_concurrent_fragments_spin
        )

        self.yt_dlp_buffer_size_spin = QSpinBox()
        self.yt_dlp_buffer_size_spin.setRange(64, 65536)
        self.yt_dlp_buffer_size_spin.setSuffix(" KB")
        self.yt_dlp_buffer_size_spin.setSingleStep(64)
        self.yt_dlp_buffer_size_spin.setToolTip(tr("settings.yt_dlp_buffer_size_tooltip"))
        tab_layout.addRow(tr("settings.yt_dlp_buffer_size"), self.yt_dlp_buffer_size_spin)

        self.yt_dlp_http_chunk_size_spin = QSpinBox()
        self.yt_dlp_http_chunk_size_spin.setRange(1, 500)
        self.yt_dlp_http_chunk_size_spin.setSuffix(" MB")
        self.yt_dlp_http_chunk_size_spin.setToolTip(tr("settings.yt_dlp_http_chunk_size_tooltip"))
        tab_layout.addRow(tr("settings.yt_dlp_http_chunk_size"), self.yt_dlp_http_chunk_size_spin)

        self.yt_dlp_retries_spin = QSpinBox()
        self.yt_dlp_retries_spin.setRange(1, 20)
        self.yt_dlp_retries_spin.setToolTip(tr("settings.yt_dlp_retries_tooltip"))
        tab_layout.addRow(tr("settings.yt_dlp_retries"), self.yt_dlp_retries_spin)

        self.timeout_spin = QSpinBox()
        self.timeout_spin.setRange(5, 600)
        self.timeout_spin.setSuffix(" s")
        self.timeout_spin.setToolTip(tr("settings.timeout_tooltip"))
        tab_layout.addRow(tr("settings.connection_timeout"), self.timeout_spin)

        self.verify_ssl_checkbox = QCheckBox(tr("settings.verify_ssl"))
        tab_layout.addRow("", self.verify_ssl_checkbox)

        self.follow_redirects_checkbox = QCheckBox(tr("settings.follow_redirects"))
        tab_layout.addRow("", self.follow_redirects_checkbox)

        self.max_redirects_spin = QSpinBox()
        self.max_redirects_spin.setRange(1, 100)
        tab_layout.addRow(tr("settings.max_redirects"), self.max_redirects_spin)

        self.checksum_combo = QComboBox()
        self.checksum_combo.addItems(["sha256", "md5", "sha1", "sha512"])
        self.checksum_combo.setToolTip(tr("settings.checksum_tooltip"))
        tab_layout.addRow(tr("settings.checksum_algorithm"), self.checksum_combo)

        self.duplicate_checkbox = QCheckBox(tr("settings.warn_duplicates"))
        tab_layout.addRow("", self.duplicate_checkbox)

        self.user_agent_edit = QLineEdit()
        self.user_agent_edit.setPlaceholderText(tr("settings.user_agent_placeholder"))
        tab_layout.addRow(tr("settings.user_agent"), self.user_agent_edit)

        self.tabs.addTab(self._wrap_tab(tab), tr("tab.download"))

    def _build_network_tab(self) -> None:
        tab = QWidget()
        tab_layout = QFormLayout(tab)
        tab_layout.setVerticalSpacing(scale(12))
        tab_layout.setContentsMargins(scale(16), scale(16), scale(16), scale(16))

        self.proxy_edit = QLineEdit()
        self.proxy_edit.setPlaceholderText(tr("settings.proxy_placeholder"))
        self.proxy_edit.setToolTip(tr("settings.proxy_tooltip"))
        tab_layout.addRow(tr("settings.proxy"), self.proxy_edit)

        self.proxy_auth_edit = QLineEdit()
        self.proxy_auth_edit.setPlaceholderText(tr("settings.proxy_auth_placeholder"))
        self.proxy_auth_edit.setEchoMode(QLineEdit.EchoMode.Password)
        tab_layout.addRow(tr("settings.proxy_auth"), self.proxy_auth_edit)

        self.rate_limit_edit = QLineEdit()
        self.rate_limit_edit.setPlaceholderText(tr("settings.rate_limit_placeholder"))
        self.rate_limit_edit.setToolTip(tr("settings.rate_limit_tooltip"))
        tab_layout.addRow(tr("settings.rate_limit_domains"), self.rate_limit_edit)

        self.custom_headers_edit = QLineEdit()
        self.custom_headers_edit.setPlaceholderText(tr("settings.custom_headers_placeholder"))
        self.custom_headers_edit.setToolTip(tr("settings.custom_headers_tooltip"))
        tab_layout.addRow(tr("settings.custom_headers"), self.custom_headers_edit)

        self.bandwidth_schedule_edit = QLineEdit()
        self.bandwidth_schedule_edit.setPlaceholderText(
            tr("settings.bandwidth_schedule_placeholder")
        )
        self.bandwidth_schedule_edit.setToolTip(tr("settings.bandwidth_schedule_tooltip"))
        tab_layout.addRow(tr("settings.bandwidth_schedule"), self.bandwidth_schedule_edit)

        self.tabs.addTab(self._wrap_tab(tab), tr("tab.network"))

    def _build_media_tab(self) -> None:
        tab = QWidget()
        tab_layout = QFormLayout(tab)
        tab_layout.setVerticalSpacing(scale(12))
        tab_layout.setContentsMargins(scale(16), scale(16), scale(16), scale(16))

        self.watermark_checkbox = QCheckBox(tr("settings.watermark_removal"))
        tab_layout.addRow("", self.watermark_checkbox)

        self.watermark_position_combo = QComboBox()
        self.watermark_position_combo.addItems(
            ["top-left", "top-right", "bottom-left", "bottom-right", "center"]
        )
        tab_layout.addRow(tr("settings.watermark_position"), self.watermark_position_combo)

        self.watermark_ratio_spin = QDoubleSpinBox()
        self.watermark_ratio_spin.setRange(0.05, 0.5)
        self.watermark_ratio_spin.setSingleStep(0.05)
        self.watermark_ratio_spin.setDecimals(2)
        tab_layout.addRow(tr("settings.watermark_ratio"), self.watermark_ratio_spin)

        self.tabs.addTab(self._wrap_tab(tab), tr("tab.media"))

    def _build_appearance_tab(self) -> None:
        tab = QWidget()
        tab_layout = QFormLayout(tab)
        tab_layout.setVerticalSpacing(scale(12))
        tab_layout.setContentsMargins(scale(16), scale(16), scale(16), scale(16))

        self.theme_combo = QComboBox()
        self.theme_combo.addItem(tr("theme.light"), "light")
        tab_layout.addRow(tr("settings.theme"), self.theme_combo)

        self.language_combo = QComboBox()
        for code, info in get_supported_languages().items():
            self.language_combo.addItem(f"{info['native_name']} ({info['name']})", code)
        tab_layout.addRow(tr("settings.language"), self.language_combo)

        self.tabs.addTab(self._wrap_tab(tab), tr("tab.appearance"))

    def _build_advanced_tab(self) -> None:
        tab = QWidget()
        tab_layout = QFormLayout(tab)
        tab_layout.setVerticalSpacing(scale(12))
        tab_layout.setContentsMargins(scale(16), scale(16), scale(16), scale(16))

        self.webhook_edit = QLineEdit()
        self.webhook_edit.setPlaceholderText(tr("settings.webhook_placeholder"))
        tab_layout.addRow(tr("settings.webhook_url"), self.webhook_edit)

        self.queue_path_label = QLabel()
        self.queue_path_label.setWordWrap(True)
        tab_layout.addRow(tr("settings.queue_path"), self.queue_path_label)

        self.cookie_jar_label = QLabel()
        self.cookie_jar_label.setWordWrap(True)
        tab_layout.addRow(tr("settings.cookie_jar"), self.cookie_jar_label)

        self.update_button = QPushButton(tr("updates.check"))
        self.check_updates_button = self.update_button
        self.update_button.clicked.connect(self.parent_window.check_updates)
        press_feedback(self.update_button)
        tab_layout.addRow("", self.update_button)

        self.drop_zone_checkbox = QCheckBox(tr("drop_zone.show"))
        self.drop_zone_checkbox.setChecked(
            bool(self.parent_window.database.get_setting("drop_zone_visible", False))
        )
        tab_layout.addRow("", self.drop_zone_checkbox)

        self.tabs.addTab(self._wrap_tab(tab), tr("tab.advanced"))

    def _build_browser_tab(self) -> None:
        tab = QWidget()
        tab_layout = QFormLayout(tab)
        tab_layout.setVerticalSpacing(scale(12))
        tab_layout.setContentsMargins(scale(16), scale(16), scale(16), scale(16))

        # The bridge is the local HTTP endpoint the extension posts to, so its
        # state is the only thing a user can meaningfully act on here.
        self.bridge_status_label = QLabel()
        self.bridge_status_label.setWordWrap(True)
        tab_layout.addRow(tr("browser.guide.bridge_label"), self.bridge_status_label)

        bridge_controls = QHBoxLayout()
        self.bridge_start_button = icon_button(
            tr("browser.guide.start_bridge"), style_class="secondary"
        )
        self.bridge_start_button.clicked.connect(self._start_bridge)
        bridge_controls.addWidget(self.bridge_start_button)
        self.bridge_refresh_button = icon_button(
            tr("browser.guide.refresh_bridge"), style_class="secondary"
        )
        self.bridge_refresh_button.clicked.connect(self._refresh_bridge_status)
        bridge_controls.addWidget(self.bridge_refresh_button)
        tab_layout.addRow("", bridge_controls)

        self.extension_path_edit = QLineEdit(str(INSTALL_DIR))
        self.extension_path_edit.setReadOnly(True)
        self.extension_path_edit.setCursorPosition(0)
        tab_layout.addRow(tr("browser.guide.folder_label"), self.extension_path_edit)

        # The installer offers this once at finish time; without it here the
        # instructions would be unreachable once that moment has passed.
        self.browser_guide_button = icon_button(
            tr("browser.guide.open_guide"), style_class="secondary"
        )
        self.browser_guide_button.clicked.connect(self._open_browser_guide)
        tab_layout.addRow("", self.browser_guide_button)

        # Telegram Desktop integration
        telegram_heading = QLabel(tr("telegram.title"))
        telegram_heading.setObjectName("settingsSubheading")
        tab_layout.addRow("", telegram_heading)
        self.telegram_capture_checkbox = QCheckBox(tr("telegram.capture_links"))
        self.telegram_capture_checkbox.setChecked(True)
        tab_layout.addRow(tr("telegram.capture_links_label"), self.telegram_capture_checkbox)
        self.telegram_organize_checkbox = QCheckBox(tr("telegram.organize_folder"))
        self.telegram_organize_checkbox.setChecked(False)
        tab_layout.addRow(tr("telegram.organize_folder_label"), self.telegram_organize_checkbox)
        self.telegram_connect_button = icon_button(
            tr("telegram.connect_account"), style_class="secondary"
        )
        self.telegram_connect_button.clicked.connect(self._connect_telegram)
        tab_layout.addRow("", self.telegram_connect_button)

        self.tabs.addTab(self._wrap_tab(tab), tr("tab.browser"))

    def _refresh_bridge_status(self) -> None:
        running = bridge_is_running()
        self.bridge_status_label.setText(
            tr("browser.guide.bridge_running") if running else tr("browser.guide.bridge_stopped")
        )
        self.bridge_start_button.setEnabled(not running)

    def _start_bridge(self) -> None:
        try:
            start_background_bridge()
        except OSError:
            self._refresh_bridge_status()
            return
        QTimer.singleShot(500, self._refresh_bridge_status)

    def _open_browser_guide(self) -> None:
        try:
            extension_dir = install_extension_files()
        except OSError:
            # Show where the files would live rather than refusing to help.
            extension_dir = INSTALL_DIR

        show_setup_guide(extension_dir, browser_guides(), bridge_is_running(), parent=self)

    def _connect_telegram(self) -> None:
        from PySide6.QtWidgets import QMessageBox

        QMessageBox.information(
            self,
            tr("telegram.connect_account"),
            "Telegram integration will be available in a future update.",
        )

    def _load_settings(self) -> None:
        config = self.config_manager.config

        download = config.get("download", {})
        self.download_dir_label.setText(download.get("output_directory", "~/Downloads"))
        self.workers_spin.setValue(download.get("workers", 256))
        self.timeout_spin.setValue(download.get("timeout", 300))
        self.chunk_size_spin.setValue(download.get("chunk_size", 16777216) // 1024)
        self.concat_buffer_spin.setValue(download.get("concat_buffer", 67108864) // 1024)

        network = config.get("network", {})
        self.max_concurrent_downloads_spin.setValue(network.get("max_concurrent_downloads", 1024))

        self.yt_dlp_concurrent_fragments_spin.setValue(
            download.get("yt_dlp_concurrent_fragments", 128)
        )
        self.yt_dlp_buffer_size_spin.setValue(download.get("yt_dlp_buffer_size", 16777216) // 1024)
        self.yt_dlp_http_chunk_size_spin.setValue(
            download.get("yt_dlp_http_chunk_size", 209715200) // (1024 * 1024)
        )
        self.yt_dlp_retries_spin.setValue(download.get("yt_dlp_retries", 10))
        download["max_speed"] = 0
        self.verify_ssl_checkbox.setChecked(download.get("verify_ssl", True))
        self.follow_redirects_checkbox.setChecked(download.get("follow_redirects", True))
        self.max_redirects_spin.setValue(download.get("max_redirects", 20))
        self.checksum_combo.setCurrentText(download.get("checksum_algorithm", "sha256"))
        self.duplicate_checkbox.setChecked(
            bool(self.parent_window.database.get_setting("warn_duplicates", True))
        )
        self.user_agent_edit.setText(download.get("user_agent", "AureliaDownloadManager/1.0"))

        network = config.get("network", {})
        self.proxy_edit.setText(network.get("proxy", ""))
        self.proxy_auth_edit.setText(network.get("proxy_auth", ""))
        self.rate_limit_edit.setText(network.get("rate_limit_domains", ""))
        self.custom_headers_edit.setText(network.get("custom_headers", ""))
        self.bandwidth_schedule_edit.setText(network.get("bandwidth_schedule", ""))

        media = config.get("media", {})
        self.watermark_checkbox.setChecked(media.get("watermark_removal", False))
        self.watermark_position_combo.setCurrentText(
            media.get("watermark_position", "bottom-right")
        )
        self.watermark_ratio_spin.setValue(media.get("watermark_ratio", 0.20))

        features = config.get("features", {})
        self.clipboard_checkbox.setChecked(features.get("clipboard_monitor", False))
        self.notifications_checkbox.setChecked(features.get("show_notifications", True))
        self.auto_open_checkbox.setChecked(features.get("auto_open_folder", False))
        self.smart_queue_checkbox.setChecked(features.get("smart_queue", True))
        self.auto_start_checkbox.setChecked(features.get("auto_start", False))
        self.auto_start_downloads_checkbox.setChecked(features.get("auto_start_downloads", False))
        self.auto_resume_incomplete_checkbox.setChecked(
            features.get("auto_resume_incomplete", False)
        )

        self._refresh_bridge_status()

        appearance = config.get("appearance", {})
        theme_index = self.theme_combo.findData(appearance.get("theme", "light"))
        self.theme_combo.setCurrentIndex(max(0, theme_index))
        language = appearance.get("language", "en")
        idx = self.language_combo.findData(language)
        if idx >= 0:
            self.language_combo.setCurrentIndex(idx)

        webhooks = config.get("webhooks", [])
        self.webhook_edit.setText(webhooks[0] if webhooks else "")

        storage = config.get("storage", {})
        self.queue_path_label.setText(storage.get("queue_path", "~/.download_manager/queue.json"))
        self.cookie_jar_label.setText(
            storage.get("cookie_jar", "~/.download_manager/cookies.sqlite")
        )

    def _choose_download_dir(self) -> None:
        from pathlib import Path

        dir_path = QFileDialog.getExistingDirectory(
            self, tr("dialog.choose_directory"), self.download_dir_label.text()
        )
        if dir_path:
            self.download_dir_label.setText(str(Path(dir_path)))

    def _save_and_accept(self) -> None:
        startup_enabled = self.startup_manager.is_enabled()
        requested_startup = self.auto_start_app_checkbox.isChecked()
        if requested_startup != startup_enabled:
            updated = (
                self.startup_manager.enable()
                if requested_startup
                else self.startup_manager.disable()
            )
            if not updated:
                QMessageBox.warning(
                    self,
                    tr("settings.title"),
                    tr("settings.auto_start_app_failed"),
                )
                self.auto_start_app_checkbox.setChecked(startup_enabled)

        download = self.config_manager.get_section("download")
        download["output_directory"] = self.download_dir_label.text()
        download["workers"] = self.workers_spin.value()
        download["timeout"] = self.timeout_spin.value()
        download["chunk_size"] = self.chunk_size_spin.value() * 1024
        download["concat_buffer"] = self.concat_buffer_spin.value() * 1024
        download["yt_dlp_concurrent_fragments"] = self.yt_dlp_concurrent_fragments_spin.value()
        download["yt_dlp_buffer_size"] = self.yt_dlp_buffer_size_spin.value() * 1024
        download["yt_dlp_http_chunk_size"] = self.yt_dlp_http_chunk_size_spin.value() * 1024 * 1024
        download["yt_dlp_retries"] = self.yt_dlp_retries_spin.value()
        download["max_speed"] = 0
        download["verify_ssl"] = self.verify_ssl_checkbox.isChecked()
        download["follow_redirects"] = self.follow_redirects_checkbox.isChecked()
        download["max_redirects"] = self.max_redirects_spin.value()
        download["checksum_algorithm"] = self.checksum_combo.currentText()
        download["duplicate_detection"] = self.duplicate_checkbox.isChecked()
        download["user_agent"] = self.user_agent_edit.text()
        self.config_manager.update_section("download", download)
        self.parent_window.database.set_setting(
            "warn_duplicates", self.duplicate_checkbox.isChecked()
        )
        self.parent_window.database.set_setting(
            "completion_sound_enabled", self.completion_sound_checkbox.isChecked()
        )
        self.parent_window._warn_duplicates = self.duplicate_checkbox.isChecked()
        self.parent_window.queue.duplicate_detection = self.duplicate_checkbox.isChecked()

        network = self.config_manager.get_section("network")
        network["proxy"] = self.proxy_edit.text()
        network["proxy_auth"] = self.proxy_auth_edit.text()
        network["rate_limit_domains"] = self.rate_limit_edit.text()
        network["custom_headers"] = self.custom_headers_edit.text()
        network["bandwidth_schedule"] = self.bandwidth_schedule_edit.text()
        network["max_concurrent_downloads"] = self.max_concurrent_downloads_spin.value()
        self.config_manager.update_section("network", network)

        media = self.config_manager.get_section("media")
        media["watermark_removal"] = self.watermark_checkbox.isChecked()
        media["watermark_position"] = self.watermark_position_combo.currentText()
        media["watermark_ratio"] = self.watermark_ratio_spin.value()
        self.config_manager.update_section("media", media)

        features = self.config_manager.get_section("features")
        features["clipboard_monitor"] = self.clipboard_checkbox.isChecked()
        features["show_notifications"] = self.notifications_checkbox.isChecked()
        features["auto_open_folder"] = self.auto_open_checkbox.isChecked()
        features["smart_queue"] = self.smart_queue_checkbox.isChecked()
        features["auto_start"] = self.auto_start_checkbox.isChecked()
        features["auto_start_downloads"] = self.auto_start_downloads_checkbox.isChecked()
        features["auto_resume_incomplete"] = self.auto_resume_incomplete_checkbox.isChecked()
        self.config_manager.update_section("features", features)

        appearance = self.config_manager.get_section("appearance")
        appearance["theme"] = self.theme_combo.currentData()
        appearance["language"] = self.language_combo.currentData()
        self.config_manager.update_section("appearance", appearance)

        webhooks = [self.webhook_edit.text()] if self.webhook_edit.text() else []
        self.config_manager.set("webhooks", webhooks)

        visible = self.drop_zone_checkbox.isChecked()
        self.parent_window.database.set_setting("drop_zone_visible", visible)
        if visible:
            self.parent_window._show_drop_zone()
        else:
            self.parent_window._hide_drop_zone()

        self.config_manager.save()
        self.accept()
