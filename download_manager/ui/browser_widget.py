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

"""Browser capture widget.

Provides the controls used by the main window to drive the browser extension
capture bridge (auto-capture, clipboard monitor, setup, guide and settings).
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from download_manager.i18n import tr
from download_manager.ui.theme import scale
from download_manager.ui.widgets import icon_button


class BrowserWidget(QWidget):
    """Controls for the browser capture bridge."""

    auto_capture_toggled = Signal(bool)
    open_setup_requested = Signal()
    guide_requested = Signal()
    open_settings_requested = Signal()
    bridge_start_requested = Signal()
    bridge_refresh_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("browserWidget")
        self._bridge_running = False
        self._capture_enabled = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(scale(24), scale(20), scale(24), scale(20))
        layout.setSpacing(scale(16))

        self.heading = QLabel(tr("navigation.browser_bridge"))
        self.heading.setObjectName("settingsHeading")
        layout.addWidget(self.heading)

        self.subtitle = QLabel(tr("browser.page.subtitle"))
        self.subtitle.setObjectName("settingsSubheading")
        self.subtitle.setWordWrap(True)
        layout.addWidget(self.subtitle)

        bridge_card = QFrame()
        bridge_card.setObjectName("browserCard")
        bridge_card.setProperty("surface", "settingsCard")
        bridge_layout = QVBoxLayout(bridge_card)
        bridge_layout.setContentsMargins(scale(16), scale(16), scale(16), scale(16))
        bridge_layout.setSpacing(scale(12))

        self.bridge_heading = QLabel(tr("browser.guide.bridge_label"))
        self.bridge_heading.setObjectName("settingsHeading")
        bridge_layout.addWidget(self.bridge_heading)

        bridge_status_row = QHBoxLayout()
        self.bridge_status_label = QLabel()
        self.bridge_status_label.setObjectName("captureServiceStatus")
        self.bridge_status_label.setWordWrap(True)
        bridge_status_row.addWidget(self.bridge_status_label, 1)

        self.bridge_start_button = icon_button(
            tr("browser.guide.start_bridge"), style_class="secondary"
        )
        self.bridge_start_button.clicked.connect(self.bridge_start_requested.emit)
        bridge_status_row.addWidget(self.bridge_start_button)
        self.bridge_refresh_button = icon_button(
            tr("browser.guide.refresh_bridge"), style_class="secondary"
        )
        self.bridge_refresh_button.clicked.connect(self.bridge_refresh_requested.emit)
        bridge_status_row.addWidget(self.bridge_refresh_button)
        bridge_layout.addLayout(bridge_status_row)
        layout.addWidget(bridge_card)

        capture_card = QFrame()
        capture_card.setObjectName("browserCard")
        capture_card.setProperty("surface", "settingsCard")
        capture_layout = QVBoxLayout(capture_card)
        capture_layout.setContentsMargins(scale(16), scale(16), scale(16), scale(16))
        capture_layout.setSpacing(scale(10))

        self.capture_heading = QLabel(tr("browser.capture_section"))
        self.capture_heading.setObjectName("settingsHeading")
        capture_layout.addWidget(self.capture_heading)

        self.capture_status_label = QLabel(tr("browser.capture_disabled"))
        self.capture_status_label.setObjectName("captureStatusLabel")
        capture_layout.addWidget(self.capture_status_label)

        self.auto_capture_checkbox = QCheckBox(tr("browser.auto_capture"))
        self.auto_capture_checkbox.setObjectName("autoCaptureCheckbox")
        self.auto_capture_checkbox.toggled.connect(self.auto_capture_toggled.emit)
        capture_layout.addWidget(self.auto_capture_checkbox)

        self.clipboard_monitor_checkbox = QCheckBox(tr("browser.clipboard_monitor"))
        self.clipboard_monitor_checkbox.setObjectName("clipboardMonitorCheckbox")
        capture_layout.addWidget(self.clipboard_monitor_checkbox)
        layout.addWidget(capture_card)

        action_bar = QFrame()
        action_bar.setObjectName("settingsSaveBar")
        action_layout = QHBoxLayout(action_bar)
        action_layout.setContentsMargins(scale(16), scale(12), scale(16), scale(12))
        action_layout.setSpacing(scale(10))
        action_layout.addStretch(1)

        self.guide_button = icon_button(tr("browser.guide"), style_class="secondary")
        self.guide_button.setObjectName("guideButton")
        self.guide_button.clicked.connect(self.guide_requested.emit)
        action_layout.addWidget(self.guide_button)

        self.setup_button = icon_button(tr("browser.setup"), style_class="secondary")
        self.setup_button.setObjectName("setupButton")
        self.setup_button.clicked.connect(self.open_setup_requested.emit)
        action_layout.addWidget(self.setup_button)

        self.settings_button = icon_button(tr("browser.settings"), style_class="secondary")
        self.settings_button.setObjectName("browserSettingsButton")
        self.settings_button.clicked.connect(self.open_settings_requested.emit)
        action_layout.addWidget(self.settings_button)
        layout.addWidget(action_bar)
        layout.addStretch(1)

    def set_auto_capture_checked(self, checked: bool) -> None:
        """Set the auto-capture checkbox state without emitting its signal."""
        self.auto_capture_checkbox.blockSignals(True)
        try:
            self.auto_capture_checkbox.setChecked(bool(checked))
        finally:
            self.auto_capture_checkbox.blockSignals(False)

    def set_clipboard_monitor_checked(self, checked: bool) -> None:
        """Set clipboard monitoring without emitting its signal."""
        self.clipboard_monitor_checkbox.blockSignals(True)
        try:
            self.clipboard_monitor_checkbox.setChecked(bool(checked))
        finally:
            self.clipboard_monitor_checkbox.blockSignals(False)

    def set_bridge_status(self, running: bool) -> None:
        """Reflect whether the local extension bridge is reachable."""
        self._bridge_running = bool(running)
        self.bridge_status_label.setText(
            tr("browser.guide.bridge_running") if running else tr("browser.guide.bridge_stopped")
        )
        self.bridge_status_label.setProperty("connected", "true" if running else "false")
        self.bridge_status_label.style().unpolish(self.bridge_status_label)
        self.bridge_status_label.style().polish(self.bridge_status_label)
        self.bridge_start_button.setEnabled(not running)

    def set_capture_status(self, status: str, connected: bool) -> None:
        """Update the capture status label and its connection state styling."""
        self._capture_enabled = connected
        self.capture_status_label.setText(status)
        self.capture_status_label.setProperty("connected", "true" if connected else "false")
        self.capture_status_label.style().unpolish(self.capture_status_label)
        self.capture_status_label.style().polish(self.capture_status_label)

    def retranslate(self) -> None:
        """Refresh user-visible strings after the application language changes."""
        self.heading.setText(tr("navigation.browser_bridge"))
        self.subtitle.setText(tr("browser.page.subtitle"))
        self.bridge_heading.setText(tr("browser.guide.bridge_label"))
        self.capture_heading.setText(tr("browser.capture_section"))
        self.auto_capture_checkbox.setText(tr("browser.auto_capture"))
        self.clipboard_monitor_checkbox.setText(tr("browser.clipboard_monitor"))
        self.bridge_start_button.setText(tr("browser.guide.start_bridge"))
        self.bridge_refresh_button.setText(tr("browser.guide.refresh_bridge"))
        self.guide_button.setText(tr("browser.guide"))
        self.setup_button.setText(tr("browser.setup"))
        self.settings_button.setText(tr("browser.settings"))
        self.set_bridge_status(self._bridge_running)
        capture_key = (
            "browser.capture_enabled" if self._capture_enabled else "browser.capture_disabled"
        )
        self.set_capture_status(tr(capture_key), self._capture_enabled)
