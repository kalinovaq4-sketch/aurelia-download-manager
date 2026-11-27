from __future__ import annotations

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from download_manager.site_grabber import fetch_links


class _GrabWorker(QThread):
    finished_links = Signal(list)
    failed = Signal(str)

    def __init__(self, url: str) -> None:
        super().__init__()
        self.url = url

    def run(self) -> None:
        try:
            links = fetch_links(self.url)
            self.finished_links.emit(links)
        except Exception as exc:
            self.failed.emit(str(exc))


class SiteGrabberDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Site Grabber")
        self.resize(560, 460)
        layout = QVBoxLayout(self)

        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText("Web page URL")
        layout.addWidget(self.url_input)

        grab_btn = QPushButton("Grab")
        grab_btn.clicked.connect(self._grab)
        layout.addWidget(grab_btn)

        self.status = QLabel("")
        layout.addWidget(self.status)

        self.link_list = QListWidget()
        layout.addWidget(self.link_list)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._worker: _GrabWorker | None = None

    def _grab(self) -> None:
        url = self.url_input.text().strip()
        if not url:
            return
        self.status.setText("Fetching...")
        self.link_list.clear()
        self._worker = _GrabWorker(url)
        self._worker.finished_links.connect(self._on_links)
        self._worker.failed.connect(lambda e: self.status.setText(f"Error: {e}"))
        self._worker.start()

    def _on_links(self, links: list) -> None:
        for link in links:
            self.link_list.addItem(link)
        self.status.setText(f"Found {len(links)} downloadable files.")

    def selected_urls(self) -> list[str]:
        return [self.link_list.item(i).text() for i in range(self.link_list.count())]
