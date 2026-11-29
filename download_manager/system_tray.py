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

import logging
import os
from collections.abc import Callable
from typing import Any

from .i18n import tr
from .ui.theme import icon_path

logger = logging.getLogger(__name__)


class SystemTrayManager:
    """Manages the system tray icon and context menu."""

    def __init__(self, app: Any, main_window: Any):
        self.app = app
        self.main_window = main_window
        self._tray_icon: Any = None
        self._menu: Any = None
        self._drop_zone_action: Any = None
        self._actions: dict[str, Callable[..., Any]] = {}
        self._enabled = False
        self._setup_tray()

    def _setup_tray(self) -> None:
        try:
            from PySide6.QtGui import QIcon
            from PySide6.QtWidgets import QMenu, QSystemTrayIcon
        except ImportError:
            logger.warning("PySide6 not available; system tray disabled")
            return

        self._tray_icon = QSystemTrayIcon(self.app)
        from download_manager.resources import resource_path

        ico_file = resource_path("Aurelia.ico")
        icon_file = ico_file if ico_file.is_file() else icon_path("download-manager")
        tray_icon = QIcon(str(icon_file)) if icon_file else QIcon()
        if tray_icon.isNull() and self.app is not None:
            from PySide6.QtWidgets import QStyle

            tray_icon = self.app.style().standardIcon(QStyle.StandardPixmap.SP_ArrowDown)
        if tray_icon.isNull():
            from PySide6.QtGui import QColor, QPainter, QPixmap

            pixmap = QPixmap(32, 32)
            pixmap.fill(QColor("#2f7dca"))
            painter = QPainter(pixmap)
            painter.setPen(QColor("#ffffff"))
            painter.drawText(pixmap.rect(), 0x84, "A")
            painter.end()
            tray_icon = QIcon(pixmap)
        self._tray_icon.setIcon(tray_icon)
        self._tray_icon.setToolTip("Aurelia Download Manager")

        self._menu = QMenu()

        self._add_menu_item(tr("tray.open"), self._show_window)
        self._add_menu_item(tr("tray.pause_all"), self._pause_all)
        self._add_menu_item(tr("tray.resume_all"), self._resume_all)
        self._drop_zone_action = self._menu.addAction(tr("drop_zone.show"))
        self._drop_zone_action.setCheckable(True)
        database = getattr(self.main_window, "database", None)
        if database is not None:
            self._drop_zone_action.setChecked(
                bool(database.get_setting("drop_zone_visible", False))
            )
        self._drop_zone_action.triggered.connect(self._toggle_drop_zone)
        self._add_menu_item(tr("tray.exit"), self._exit_app)

        self._tray_icon.setContextMenu(self._menu)
        self._tray_icon.activated.connect(self._on_tray_activated)
        self._enabled = True

    def _add_menu_item(self, name: str, callback: Callable[..., Any]) -> None:
        if self._menu is None:
            return
        action = self._menu.addAction(name)
        action.triggered.connect(callback)
        self._actions[name.lower().replace(" ", "_")] = callback

    def show(self) -> None:
        if not self._enabled or self._tray_icon is None:
            return
        self._tray_icon.show()

    def hide(self) -> None:
        if self._tray_icon is None:
            return
        self._tray_icon.hide()

    def prepare_for_shutdown(self) -> None:
        self.hide()
        if self._menu is not None:
            self._menu.close()
            self._menu.deleteLater()
            self._menu = None
        if self._tray_icon is not None:
            self._tray_icon.deleteLater()
            self._tray_icon = None
        self._drop_zone_action = None
        self._actions.clear()
        self.main_window = None
        self.app = None
        self._enabled = False

    def set_tooltip(self, text: str) -> None:
        if self._tray_icon is None:
            return
        self._tray_icon.setToolTip(text)

    def show_notification(
        self, title: str, message: str, icon: str = "info", duration_ms: int = 5000
    ) -> None:
        if self._tray_icon is None:
            return
        try:
            from PySide6.QtWidgets import QSystemTrayIcon

            icon_map = {
                "info": QSystemTrayIcon.MessageIcon.Information,
                "warning": QSystemTrayIcon.MessageIcon.Warning,
                "error": QSystemTrayIcon.MessageIcon.Critical,
                "success": QSystemTrayIcon.MessageIcon.Information,
            }
            self._tray_icon.showMessage(
                title,
                message,
                icon_map.get(icon, QSystemTrayIcon.MessageIcon.Information),
                duration_ms,
            )
        except Exception:
            pass

    def _on_tray_activated(self, reason: Any) -> None:
        from PySide6.QtWidgets import QSystemTrayIcon

        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self._show_window()

    def _show_window(self) -> None:
        if self.main_window is not None:
            show_from_tray = getattr(self.main_window, "show_from_tray", None)
            if callable(show_from_tray):
                show_from_tray()
                return
            self.main_window.showNormal()
            self.main_window.activateWindow()
            if self.main_window.isVisible():
                platform = os.environ.get("QT_QPA_PLATFORM", "").lower()
                if platform not in {"offscreen", "minimal", "null"}:
                    self.main_window.raise_()

    def _pause_all(self) -> None:
        if self.main_window is not None and hasattr(self.main_window, "pause_queue"):
            self.main_window.pause_queue()

    def _resume_all(self) -> None:
        if self.main_window is not None and hasattr(self.main_window, "resume_queue"):
            self.main_window.resume_queue()

    def _add_url(self) -> None:
        try:
            from PySide6.QtWidgets import QInputDialog

            text, ok = QInputDialog.getText(None, "Add URL", "Enter download URL:")
            if ok and text and self.main_window is not None:
                self.main_window.url_field.setText(text)
                self.main_window.add_url_to_queue()
        except Exception as exc:
            logger.warning("Failed to show add URL dialog: %s", exc)

    def _open_settings(self) -> None:
        if self.main_window is not None and hasattr(self.main_window, "open_settings"):
            self.main_window.open_settings()

    def _check_updates(self) -> None:
        if self.main_window is not None and hasattr(self.main_window, "check_updates"):
            self.main_window.check_updates()

    def _toggle_drop_zone(self) -> None:
        if self.main_window is not None and hasattr(self.main_window, "_toggle_drop_zone"):
            self.main_window._toggle_drop_zone()

    def set_drop_zone_visible(self, visible: bool) -> None:
        if self._drop_zone_action is not None:
            self._drop_zone_action.setChecked(visible)

    def _exit_app(self) -> None:
        if self._tray_icon is not None:
            self._tray_icon.hide()
        if self.main_window is not None and hasattr(self.main_window, "quit_application"):
            self.main_window.quit_application()
            return
        if self.app is not None:
            self.app.quit()


class HotkeyManager:
    """Manages global hotkeys for quick actions."""

    def __init__(self, app: Any):
        self.app = app
        self._registered_hotkeys: dict[str, Callable[..., Any]] = {}
        self._enabled = False

    def register_hotkey(self, key_combo: str, callback: Callable[..., Any]) -> None:
        self._registered_hotkeys[key_combo] = callback
        logger.info("Registered hotkey: %s", key_combo)

    def unregister_hotkey(self, key_combo: str) -> None:
        self._registered_hotkeys.pop(key_combo, None)

    def clear_all(self) -> None:
        self._registered_hotkeys.clear()

    def enable(self) -> None:
        self._enabled = True
        logger.info("Hotkey manager enabled")

    def disable(self) -> None:
        self._enabled = False
        logger.info("Hotkey manager disabled")

    def is_enabled(self) -> bool:
        return self._enabled
