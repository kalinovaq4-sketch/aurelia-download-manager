from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from download_manager.i18n import tr
from download_manager.ui.theme import scale

#: Global quality bar: (label, value). Values stay compatible with main_window.
QUALITY_CHOICES: tuple[tuple[str, str], ...] = (
    ("Audio MP3 (320 kbps Ultra)", "mp3_320"),
    ("Audio MP3 (192 kbps Woofer/Radio Standard)", "mp3"),
    ("Video 1080p MP4", "1080p"),
    ("Video 720p MP4", "720p"),
    ("Video 480p MP4", "480p"),
)


class PlaylistProbeWorker(QThread):
    succeeded = Signal(dict)
    failed = Signal(str)

    def __init__(self, url: str) -> None:
        super().__init__()
        self.url = url

    def run(self) -> None:
        try:
            import yt_dlp

            options: Any = {
                "quiet": True,
                "no_warnings": True,
                "extract_flat": "in_playlist",
                "noplaylist": False,
                "socket_timeout": 12,
            }
            with yt_dlp.YoutubeDL(options) as downloader:
                info = downloader.extract_info(self.url, download=False) or {}
            self.succeeded.emit(dict(info))
        except Exception as exc:  # surfaced to the UI, never fatal
            self.failed.emit(str(exc))


class PlaylistDialog(QDialog):
    """Checklist playlist selector with a single global quality bar."""

    def __init__(
        self,
        url: str,
        parent: QWidget | None = None,
        entries: list[dict[str, object]] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("playlistDialog")
        self.setWindowTitle(tr("playlist.title"))
        self.setModal(True)
        self.setMinimumSize(scale(560), scale(520))
        self._entries: list[dict[str, object]] = []
        self._playlist_title = "Playlist"
        self._worker: PlaylistProbeWorker | None = None
        self._build_ui()

        if entries:
            self._populate({"title": "Playlist", "entries": entries})
        else:
            self._worker = PlaylistProbeWorker(url)
            self._worker.succeeded.connect(self._populate)
            self._worker.failed.connect(self._failed)
            self._worker.start()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(scale(20), scale(20), scale(20), scale(20))
        root.setSpacing(scale(12))

        header = QFrame()
        header.setObjectName("playlistHeader")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(scale(14), scale(10), scale(14), scale(10))
        self.title_label = QLabel(tr("playlist.title"))
        self.title_label.setObjectName("playlistTitle")
        header_layout.addWidget(self.title_label, 1)
        root.addWidget(header)

        self.status = QLabel(tr("playlist.loading"))
        root.addWidget(self.status)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        root.addWidget(self.progress)

        tools = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setObjectName("playlistSearch")
        self.search.setPlaceholderText("Search songs…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._apply_filter)
        tools.addWidget(self.search, 1)
        self.select_all_button = QPushButton("Select All")
        self.select_all_button.setObjectName("secondary")
        self.select_all_button.clicked.connect(lambda: self._set_all_checked(True))
        tools.addWidget(self.select_all_button)
        self.deselect_all_button = QPushButton("Deselect All")
        self.deselect_all_button.setObjectName("secondary")
        self.deselect_all_button.clicked.connect(lambda: self._set_all_checked(False))
        tools.addWidget(self.deselect_all_button)
        root.addLayout(tools)

        self.list_widget = QListWidget()
        self.list_widget.setObjectName("playlistList")
        self.list_widget.itemChanged.connect(lambda _item: self._update_count())
        root.addWidget(self.list_widget, 1)

        quality_row = QHBoxLayout()
        quality_row.addWidget(QLabel("Download as"))
        self.quality_combo = QComboBox()
        self.quality_combo.setObjectName("playlistQuality")
        for label, value in QUALITY_CHOICES:
            self.quality_combo.addItem(label, value)
        quality_row.addWidget(self.quality_combo, 1)
        root.addLayout(quality_row)

        footer = QHBoxLayout()
        footer.addStretch(1)
        self.cancel_button = QPushButton(tr("button.cancel"))
        self.cancel_button.setObjectName("secondary")
        self.cancel_button.clicked.connect(self.reject)
        footer.addWidget(self.cancel_button)
        self.add_button = QPushButton("Download Selected (0 items)")
        self.add_button.setObjectName("primaryAction")
        self.add_button.setEnabled(False)
        self.add_button.clicked.connect(self.accept)
        footer.addWidget(self.add_button)
        root.addLayout(footer)

    # ------------------------------------------------------------------ #
    # Population & filtering
    # ------------------------------------------------------------------ #
    def _populate(self, info: dict[str, object]) -> None:
        entries = info.get("entries")
        if not isinstance(entries, list):
            entries = []
        self._entries = [entry for entry in entries if isinstance(entry, dict)]
        self._playlist_title = str(info.get("title") or "Playlist")
        self.title_label.setText(self._playlist_title)
        self.progress.setVisible(False)
        self.list_widget.blockSignals(True)
        self.list_widget.clear()
        for entry in self._entries:
            title = str(entry.get("title") or entry.get("id") or "Video")
            item = QListWidgetItem(title)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            item.setData(Qt.ItemDataRole.UserRole, entry)
            self.list_widget.addItem(item)
        self.list_widget.blockSignals(False)
        self.status.setText(tr("playlist.found", count=len(self._entries)))
        self._apply_filter()
        self._update_count()
        self._worker = None

    def _failed(self, error: str) -> None:
        self.progress.setVisible(False)
        self.status.setText(tr("playlist.failed", error=error))
        self._worker = None

    def _apply_filter(self) -> None:
        needle = self.search.text().strip().lower()
        for index in range(self.list_widget.count()):
            item = self.list_widget.item(index)
            title = item.text().lower()
            item.setHidden(bool(needle) and needle not in title)

    def _set_all_checked(self, checked: bool) -> None:
        self.list_widget.blockSignals(True)
        for index in range(self.list_widget.count()):
            item = self.list_widget.item(index)
            if item.isHidden():
                continue
            item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self.list_widget.blockSignals(False)
        self._update_count()

    def _checked_count(self) -> int:
        total = 0
        for index in range(self.list_widget.count()):
            item = self.list_widget.item(index)
            if item.checkState() == Qt.CheckState.Checked:
                total += 1
        return total

    def _update_count(self) -> None:
        count = self._checked_count()
        self.add_button.setText(f"Download Selected ({count} items)")
        self.add_button.setEnabled(count > 0 and bool(self._entries))

    # ------------------------------------------------------------------ #
    # Public API (unchanged for callers)
    # ------------------------------------------------------------------ #
    def selected_entries(self) -> list[dict[str, object]]:
        result: list[dict[str, object]] = []
        for index in range(self.list_widget.count()):
            item = self.list_widget.item(index)
            if item.checkState() == Qt.CheckState.Checked:
                entry = item.data(Qt.ItemDataRole.UserRole)
                if isinstance(entry, dict):
                    result.append(entry)
        return result

    def selected_quality(self) -> str:
        return str(self.quality_combo.currentData() or "1080p")

    def playlist_title(self) -> str:
        return self._playlist_title

    def reject(self) -> None:
        if self._worker is not None:
            self._worker.requestInterruption()
        super().reject()
