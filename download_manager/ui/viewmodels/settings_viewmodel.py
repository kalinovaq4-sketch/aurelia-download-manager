from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Property, QObject, Signal, Slot

from download_manager.config import ensure_download_directory
from download_manager.config_manager import ConfigManager
from download_manager.ui.viewmodels.base import BaseViewModel


class SettingsViewModel(BaseViewModel):
    """View model for application settings."""

    settings_changed = Signal()
    download_dir_changed = Signal(str)
    language_changed = Signal(str)
    theme_changed = Signal(str)

    def __init__(self, config_manager: ConfigManager, parent: QObject | None = None):
        super().__init__(parent)
        self._config = config_manager
        self._download_dir = self._get_download_directory()
        self._language = config_manager.get("appearance.language", "en")
        self._theme = config_manager.get("appearance.theme", "light")
        self._workers = config_manager.get("download.workers", 16)
        self._chunk_size = config_manager.get("download.chunk_size", 262144)
        self._max_speed = config_manager.get("download.max_speed", 0)
        self._duplicate_detection = config_manager.get("download.duplicate_detection", True)
        self._auto_start = config_manager.get("features.auto_start", False)
        self._minimize_to_tray = config_manager.get("features.minimize_to_tray", True)
        self._close_to_tray = config_manager.get("features.close_to_tray", False)
        self._notifications = config_manager.get("features.notifications", True)
        self._clipboard_monitor = config_manager.get("features.clipboard_monitor", False)
        self._watermark_removal = config_manager.get("download.watermark_removal", False)
        self._watermark_position = config_manager.get("download.watermark_position", "bottom-right")
        self._watermark_ratio = config_manager.get("download.watermark_ratio", 0.20)

    def _get_download_directory(self) -> str:
        download_config = self._config.get_section("download")
        configured = download_config.get("output_directory", "~/Downloads")
        if not configured or configured == "~/Downloads":
            return str(ensure_download_directory())
        return str(Path(configured).expanduser())

    @Property(str, notify=download_dir_changed)
    def download_directory(self) -> str:
        return self._download_dir

    @Slot(str)
    def set_download_directory(self, path: str) -> None:
        if path != self._download_dir:
            self._download_dir = path
            self._config.set("download.output_directory", path)
            self.download_dir_changed.emit(path)
            self.settings_changed.emit()

    @Property(str, notify=language_changed)
    def language(self) -> str:
        return self._language

    @Slot(str)
    def set_language(self, lang: str) -> None:
        if lang != self._language:
            self._language = lang
            self._config.set("appearance.language", lang)
            self.language_changed.emit(lang)
            self.settings_changed.emit()

    @Property(str, notify=theme_changed)
    def theme(self) -> str:
        return self._theme

    @Slot(str)
    def set_theme(self, theme: str) -> None:
        if theme != self._theme:
            self._theme = theme
            self._config.set("appearance.theme", theme)
            self.theme_changed.emit(theme)
            self.settings_changed.emit()

    @Property(int, notify=settings_changed)
    def workers(self) -> int:
        return self._workers

    @Slot(int)
    def set_workers(self, value: int) -> None:
        if value != self._workers:
            self._workers = max(1, min(32, value))
            self._config.set("download.workers", self._workers)
            self.settings_changed.emit()

    @Property(int, notify=settings_changed)
    def chunk_size(self) -> int:
        return self._chunk_size

    @Slot(int)
    def set_chunk_size(self, value: int) -> None:
        if value != self._chunk_size:
            self._chunk_size = max(64 * 1024, value)
            self._config.set("download.chunk_size", self._chunk_size)
            self.settings_changed.emit()

    @Property(int, notify=settings_changed)
    def max_speed(self) -> int:
        return self._max_speed

    @Slot(int)
    def set_max_speed(self, value: int) -> None:
        if value != self._max_speed:
            self._max_speed = max(0, value)
            self._config.set("download.max_speed", self._max_speed)
            self.settings_changed.emit()

    @Property(bool, notify=settings_changed)
    def duplicate_detection(self) -> bool:
        return self._duplicate_detection

    @Slot(bool)
    def set_duplicate_detection(self, enabled: bool) -> None:
        if enabled != self._duplicate_detection:
            self._duplicate_detection = enabled
            self._config.set("download.duplicate_detection", enabled)
            self.settings_changed.emit()

    @Property(bool, notify=settings_changed)
    def auto_start(self) -> bool:
        return self._auto_start

    @Slot(bool)
    def set_auto_start(self, enabled: bool) -> None:
        if enabled != self._auto_start:
            self._auto_start = enabled
            self._config.set("features.auto_start", enabled)
            self.settings_changed.emit()

    @Property(bool, notify=settings_changed)
    def minimize_to_tray(self) -> bool:
        return self._minimize_to_tray

    @Slot(bool)
    def set_minimize_to_tray(self, enabled: bool) -> None:
        if enabled != self._minimize_to_tray:
            self._minimize_to_tray = enabled
            self._config.set("features.minimize_to_tray", enabled)
            self.settings_changed.emit()

    @Property(bool, notify=settings_changed)
    def close_to_tray(self) -> bool:
        return self._close_to_tray

    @Slot(bool)
    def set_close_to_tray(self, enabled: bool) -> None:
        if enabled != self._close_to_tray:
            self._close_to_tray = enabled
            self._config.set("features.close_to_tray", enabled)
            self.settings_changed.emit()

    @Property(bool, notify=settings_changed)
    def notifications(self) -> bool:
        return self._notifications

    @Slot(bool)
    def set_notifications(self, enabled: bool) -> None:
        if enabled != self._notifications:
            self._notifications = enabled
            self._config.set("features.notifications", enabled)
            self.settings_changed.emit()

    @Property(bool, notify=settings_changed)
    def clipboard_monitor(self) -> bool:
        return self._clipboard_monitor

    @Slot(bool)
    def set_clipboard_monitor(self, enabled: bool) -> None:
        if enabled != self._clipboard_monitor:
            self._clipboard_monitor = enabled
            self._config.set("features.clipboard_monitor", enabled)
            self.settings_changed.emit()

    @Property(bool, notify=settings_changed)
    def watermark_removal(self) -> bool:
        return self._watermark_removal

    @Slot(bool)
    def set_watermark_removal(self, enabled: bool) -> None:
        if enabled != self._watermark_removal:
            self._watermark_removal = enabled
            self._config.set("download.watermark_removal", enabled)
            self.settings_changed.emit()

    @Property(str, notify=settings_changed)
    def watermark_position(self) -> str:
        return self._watermark_position

    @Slot(str)
    def set_watermark_position(self, position: str) -> None:
        if position != self._watermark_position:
            self._watermark_position = position
            self._config.set("download.watermark_position", position)
            self.settings_changed.emit()

    @Property(float, notify=settings_changed)
    def watermark_ratio(self) -> float:
        return self._watermark_ratio

    @Slot(float)
    def set_watermark_ratio(self, ratio: float) -> None:
        if ratio != self._watermark_ratio:
            self._watermark_ratio = max(0.01, min(1.0, ratio))
            self._config.set("download.watermark_ratio", self._watermark_ratio)
            self.settings_changed.emit()

    @Slot()
    def save(self) -> None:
        self._config.save()
        self.settings_changed.emit()

    @Slot()
    def reset_to_defaults(self) -> None:
        # Reset to default values
        self._download_dir = str(ensure_download_directory())
        self._language = "en"
        self._theme = "dark"
        self._workers = 16
        self._chunk_size = 262144
        self._max_speed = 0
        self._duplicate_detection = True
        self._auto_start = False
        self._minimize_to_tray = True
        self._close_to_tray = False
        self._notifications = True
        self._clipboard_monitor = False
        self._watermark_removal = False
        self._watermark_position = "bottom-right"
        self._watermark_ratio = 0.20

        # Update config
        self._config.set("download.output_directory", self._download_dir)
        self._config.set("appearance.language", self._language)
        self._config.set("appearance.theme", self._theme)
        self._config.set("download.workers", self._workers)
        self._config.set("download.chunk_size", self._chunk_size)
        self._config.set("download.max_speed", self._max_speed)
        self._config.set("download.duplicate_detection", self._duplicate_detection)
        self._config.set("features.auto_start", self._auto_start)
        self._config.set("features.minimize_to_tray", self._minimize_to_tray)
        self._config.set("features.close_to_tray", self._close_to_tray)
        self._config.set("features.notifications", self._notifications)
        self._config.set("features.clipboard_monitor", self._clipboard_monitor)
        self._config.set("download.watermark_removal", self._watermark_removal)
        self._config.set("download.watermark_position", self._watermark_position)
        self._config.set("download.watermark_ratio", self._watermark_ratio)

        self.settings_changed.emit()
        self.download_dir_changed.emit(self._download_dir)
        self.language_changed.emit(self._language)
        self.theme_changed.emit(self._theme)
