from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from download_manager.__version__ import __version__
from download_manager.i18n import tr
from download_manager.resources import resource_path
from download_manager.ui.theme import asset_path, fit_dialog_to_screen, scale


def bundled_document_path(filename: str) -> Path:
    """Resolve legal documents in source runs and PyInstaller bundles."""
    return resource_path(filename)


def read_document(filename: str) -> str:
    try:
        return bundled_document_path(filename).read_text(encoding="utf-8")
    except OSError:
        return f"{filename} could not be loaded."


class LicenseDialog(QDialog):
    """Read-only About/EULA dialog."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        acceptance: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("licenseDialog")
        self.setWindowTitle(tr("license.accept_title") if acceptance else tr("license.about_title"))
        self.setWindowModality(Qt.WindowModality.ApplicationModal)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Scrollable content area for small screens
        scroll = QScrollArea(self)
        scroll.setObjectName("licenseScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(scale(24), scale(20), scale(24), scale(20))
        content_layout.setSpacing(scale(16))

        # Header with icon and branding
        header = QHBoxLayout()
        header.setSpacing(scale(14))
        logo = QLabel()
        logo.setFixedSize(scale(56), scale(56))
        logo.setPixmap(QIcon(asset_path("download-manager.svg")).pixmap(scale(56), scale(56)))
        header.addWidget(logo)

        branding = QVBoxLayout()
        branding.setSpacing(scale(4))
        name = QLabel("Aurelia Download Manager")
        name.setObjectName("panelHeading")
        branding.addWidget(name)
        branding.addWidget(QLabel(tr("license.version", version=__version__)))
        branding.addWidget(QLabel("Developed by AditSoft Technologies Ltd — Kampala, Uganda"))
        branding.addWidget(
            QLabel("Copyright © 2026 AditSoft Technologies Ltd. All Rights Reserved.")
        )
        header.addLayout(branding, 1)
        content_layout.addLayout(header)

        # About overview
        about_text = QLabel(
            "Aurelia Download Manager is a high-speed, intelligent desktop download accelerator "
            "and universal media manager built for modern Windows workflows. Engineered to maximize "
            "your available internet bandwidth and hardware performance, Aurelia seamlessly captures, "
            "organizes, and converts files, videos, and audio streams from across the web into "
            "ready-to-use formats."
        )
        about_text.setObjectName("aboutOverview")
        about_text.setWordWrap(True)
        content_layout.addWidget(about_text)

        # Key Capabilities
        capabilities = QLabel(
            "<b>Key Capabilities:</b><br>"
            "• Multi-Connection Download Acceleration: Splits downloads into parallel byte-range "
            "streams with dynamic work-stealing, automatic network recovery, and full pause/resume support.<br>"
            "• Universal Web & Stream Capture: Detects and downloads videos, playlists, and files from "
            "websites and streaming platforms via smart browser integration with live SPA navigation tracking.<br>"
            "• Hardware-Compatible Media Engine: Automatically converts downloaded audio into speaker- "
            "and car-radio-ready .mp3 files (44.1 kHz Stereo, ID3v2.3) and merges video streams into "
            "standards-compliant .mp4 files—plus a built-in local Media Converter & Video Compressor.<br>"
            "• Intelligent Organization & Protection: Automatically sorts downloads into dedicated "
            "category folders, prevents wasted data with Smart Duplicate Detection, and recovers "
            "interrupted downloads after unexpected power loss.<br>"
            "• Silent Background Operation: Runs quietly in the Windows System Tray with optional "
            "desktop Drag-and-Drop Zone, smart scheduling, and automated completion actions."
        )
        capabilities.setObjectName("aboutCapabilities")
        capabilities.setTextFormat(Qt.TextFormat.RichText)
        capabilities.setWordWrap(True)
        content_layout.addWidget(capabilities)

        # Links
        links = QLabel(
            '<a href="https://aditsoftcare.com" style="color: #0284C7;">https://aditsoftcare.com</a>'
            ' &nbsp; <a href="mailto:support@Aditsoftcare.com" style="color: #0284C7;">support@Aditsoftcare.com</a>'
        )
        links.setTextFormat(Qt.TextFormat.RichText)
        links.setOpenExternalLinks(True)
        links.setObjectName("brandLinks")
        content_layout.addWidget(links)

        # License text
        self.text_view = QTextBrowser()
        self.text_view.setObjectName("licenseText")
        self.text_view.setReadOnly(True)
        self.text_view.setOpenExternalLinks(True)
        self.text_view.setPlainText(read_document("LICENSE.txt"))
        content_layout.addWidget(self.text_view, 1)

        scroll.setWidget(content)
        root.addWidget(scroll, 1)

        # Fixed footer with buttons
        footer = QWidget()
        footer.setObjectName("licenseFooter")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(scale(24), scale(12), scale(24), scale(20))
        footer_layout.setSpacing(scale(10))
        notices = QPushButton(tr("license.third_party"))
        notices.setObjectName("secondary")
        notices.clicked.connect(self._show_third_party)
        footer_layout.addWidget(notices)
        footer_layout.addStretch(1)

        buttons = QDialogButtonBox()
        if acceptance:
            decline = QPushButton(tr("license.decline"))
            decline.setObjectName("danger")
            decline.clicked.connect(self.reject)
            agree = QPushButton(tr("license.agree"))
            agree.setObjectName("PrimaryBtn")
            agree.setDefault(True)
            agree.clicked.connect(self.accept)
            buttons.addButton(decline, QDialogButtonBox.ButtonRole.RejectRole)
            buttons.addButton(agree, QDialogButtonBox.ButtonRole.AcceptRole)
        else:
            close = QPushButton(tr("license.close"))
            close.setObjectName("PrimaryBtn")
            close.clicked.connect(self.accept)
            buttons.addButton(close, QDialogButtonBox.ButtonRole.AcceptRole)

        self.update_button = QPushButton(tr("updates.check"))
        self.check_updates_button = self.update_button
        self.update_button.setObjectName("secondary")
        check_updates = getattr(parent, "check_updates", None)
        if callable(check_updates):
            self.update_button.clicked.connect(check_updates)
        footer_layout.addWidget(self.update_button)
        replay_tour = getattr(parent, "replay_welcome_tour", None)
        if not acceptance and callable(replay_tour):
            replay_button = QPushButton(tr("onboarding.replay"))
            replay_button.setObjectName("secondary")
            replay_button.clicked.connect(replay_tour)
            footer_layout.addWidget(replay_button)
        footer_layout.addWidget(buttons)
        root.addWidget(footer)

        fit_dialog_to_screen(self, preferred_width=760, preferred_height=680)

    def _show_third_party(self) -> None:
        self.text_view.setPlainText(read_document("THIRD_PARTY_NOTICES.txt"))


class EulaAcceptanceDialog(LicenseDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, acceptance=True)
