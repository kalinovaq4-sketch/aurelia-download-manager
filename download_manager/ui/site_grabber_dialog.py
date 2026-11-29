from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from download_manager.i18n import tr
from download_manager.site_grabber import fetch_links
from download_manager.ui.theme import scale, tinted_icon_pixmap


class _GrabWorker(QThread):
    finished_links = Signal(list)
    failed = Signal(str)
    progress = Signal(str)

    def __init__(self, url: str, extensions: Iterable[str] | None = None) -> None:
        super().__init__()
        self.url = url
        self.extensions = extensions

    def run(self) -> None:
        try:
            self.progress.emit(tr("site_grabber.fetching"))
            links = fetch_links(self.url, extensions=self.extensions)
            self.finished_links.emit(links)
        except Exception as exc:
            self.failed.emit(str(exc))


class _DownloadWorker(QThread):
    """Worker to download a single file from the grabbed links."""

    finished = Signal(str, str)  # url, local_path
    failed = Signal(str, str)  # url, error
    progress = Signal(str, int, int)  # url, downloaded, total

    def __init__(self, url: str, output_dir: str, manager: Any) -> None:
        super().__init__()
        self.url = url
        self.output_dir = output_dir
        self.manager = manager

    def run(self) -> None:
        try:

            def progress_cb(downloaded: int, total: int) -> None:
                self.progress.emit(self.url, downloaded, total)

            result = self.manager.download(
                self.url,
                output_dir=self.output_dir,
                progress_callback=progress_cb,
            )
            self.finished.emit(self.url, result)
        except Exception as exc:
            self.failed.emit(self.url, str(exc))


class SiteGrabberDialog(QDialog):
    """IDM-style Site Grabber dialog for extracting downloadable links from web pages."""

    def __init__(self, manager: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.manager = manager
        self.setWindowTitle(tr("site_grabber.title"))
        self.setObjectName("siteGrabberDialog")
        self.resize(scale(800), scale(600))
        self._worker: _GrabWorker | None = None
        self._download_workers: list[_DownloadWorker] = []
        self._grabbed_links: list[dict] = []  # List of {url, filename, size, type}
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(scale(12), scale(12), scale(12), scale(12))
        layout.setSpacing(scale(10))

        # URL input section
        url_group = QGroupBox(tr("site_grabber.source_url"))
        url_layout = QHBoxLayout(url_group)
        url_layout.setSpacing(scale(8))

        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText(tr("site_grabber.url_placeholder"))
        self.url_input.setClearButtonEnabled(True)
        self.url_input.returnPressed.connect(self._grab)
        url_layout.addWidget(self.url_input, 1)

        self.grab_btn = QPushButton(tr("site_grabber.grab"))
        self.grab_btn.setIcon(tinted_icon_pixmap("download", 16))
        self.grab_btn.clicked.connect(self._grab)
        url_layout.addWidget(self.grab_btn)

        self.stop_grab_btn = QPushButton(tr("site_grabber.stop"))
        self.stop_grab_btn.setIcon(tinted_icon_pixmap("stop", 16))
        self.stop_grab_btn.clicked.connect(self._stop_grab)
        self.stop_grab_btn.setEnabled(False)
        url_layout.addWidget(self.stop_grab_btn)

        layout.addWidget(url_group)

        # Filter options
        filter_group = QGroupBox(tr("site_grabber.filters"))
        filter_layout = QHBoxLayout(filter_group)
        filter_layout.setSpacing(scale(12))

        self.type_filter = QComboBox()
        self.type_filter.addItem(tr("site_grabber.all_types"), "all")
        self.type_filter.addItem(tr("site_grabber.video"), "video")
        self.type_filter.addItem(tr("site_grabber.audio"), "audio")
        self.type_filter.addItem(tr("site_grabber.archives"), "archives")
        self.type_filter.addItem(tr("site_grabber.documents"), "documents")
        self.type_filter.addItem(tr("site_grabber.programs"), "programs")
        self.type_filter.addItem(tr("site_grabber.images"), "images")
        self.type_filter.currentIndexChanged.connect(self._apply_type_filter)
        filter_layout.addWidget(QLabel(tr("site_grabber.file_type")))
        filter_layout.addWidget(self.type_filter)

        self.min_size_spin = QLineEdit()
        self.min_size_spin.setPlaceholderText(tr("site_grabber.min_size"))
        self.min_size_spin.setFixedWidth(scale(100))
        filter_layout.addWidget(QLabel(tr("site_grabber.min_size")))
        filter_layout.addWidget(self.min_size_spin)

        self.max_size_spin = QLineEdit()
        self.max_size_spin.setPlaceholderText(tr("site_grabber.max_size"))
        self.max_size_spin.setFixedWidth(scale(100))
        filter_layout.addWidget(QLabel(tr("site_grabber.max_size")))
        filter_layout.addWidget(self.max_size_spin)

        filter_layout.addStretch()

        self.select_all_cb = QCheckBox(tr("site_grabber.select_all"))
        self.select_all_cb.stateChanged.connect(self._toggle_select_all)
        filter_layout.addWidget(self.select_all_cb)

        layout.addWidget(filter_group)

        # Results table
        self.results_table = QTableWidget()
        self.results_table.setObjectName("grabResultsTable")
        self.results_table.setColumnCount(6)
        self.results_table.setHorizontalHeaderLabels(
            [
                tr("site_grabber.col_select"),
                tr("site_grabber.col_filename"),
                tr("site_grabber.col_size"),
                tr("site_grabber.col_type"),
                tr("site_grabber.col_url"),
                tr("site_grabber.col_status"),
            ]
        )
        self.results_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.results_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.results_table.setAlternatingRowColors(True)
        self.results_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.results_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        self.results_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.results_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.results_table.horizontalHeader().setSectionResizeMode(
            4, QHeaderView.ResizeMode.Stretch
        )
        self.results_table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self.results_table.setColumnWidth(0, scale(50))
        self.results_table.setColumnWidth(2, scale(100))
        self.results_table.setColumnWidth(3, scale(100))
        self.results_table.setColumnWidth(5, scale(100))
        self.results_table.verticalHeader().setVisible(False)
        self.results_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        layout.addWidget(self.results_table, 1)

        # Progress bar for grabbing
        self.grab_progress = QProgressBar()
        self.grab_progress.setRange(0, 0)
        self.grab_progress.setTextVisible(False)
        self.grab_progress.setVisible(False)
        self.grab_progress.setFixedHeight(scale(4))
        layout.addWidget(self.grab_progress)

        # Status label
        self.status_label = QLabel("")
        self.status_label.setObjectName("grabStatus")
        layout.addWidget(self.status_label)

        # Button bar
        button_layout = QHBoxLayout()
        button_layout.addStretch()

        self.download_selected_btn = QPushButton(tr("site_grabber.download_selected"))
        self.download_selected_btn.setIcon(tinted_icon_pixmap("download", 16))
        self.download_selected_btn.setEnabled(False)
        self.download_selected_btn.clicked.connect(self._download_selected)
        button_layout.addWidget(self.download_selected_btn)

        self.download_all_btn = QPushButton(tr("site_grabber.download_all"))
        self.download_all_btn.setIcon(tinted_icon_pixmap("download", 16))
        self.download_all_btn.setEnabled(False)
        self.download_all_btn.clicked.connect(self._download_all)
        button_layout.addWidget(self.download_all_btn)

        self.clear_btn = QPushButton(tr("site_grabber.clear"))
        self.clear_btn.setIcon(tinted_icon_pixmap("trash", 16))
        self.clear_btn.clicked.connect(self._clear_results)
        button_layout.addWidget(self.clear_btn)

        close_btn = QPushButton(tr("button.close"))
        close_btn.clicked.connect(self.accept)
        button_layout.addWidget(close_btn)

        layout.addLayout(button_layout)

    def _grab(self) -> None:
        url = self.url_input.text().strip()
        if not url:
            return

        self.grab_btn.setEnabled(False)
        self.stop_grab_btn.setEnabled(True)
        self.grab_progress.setVisible(True)
        self.status_label.setText(tr("site_grabber.fetching"))
        self.results_table.setRowCount(0)
        self._grabbed_links.clear()

        # Get extensions based on filter
        extensions = None
        filter_type = self.type_filter.currentData()
        if filter_type != "all":
            from download_manager.categories import DEFAULT_CATEGORIES

            ext_map = {
                "video": DEFAULT_CATEGORIES["Video"],
                "audio": DEFAULT_CATEGORIES["Music"],
                "archives": DEFAULT_CATEGORIES["Compressed"],
                "documents": DEFAULT_CATEGORIES["Documents"],
                "programs": DEFAULT_CATEGORIES["Programs"],
                "images": DEFAULT_CATEGORIES["Images"],
            }
            extensions = ext_map.get(filter_type)

        self._worker = _GrabWorker(url, extensions=extensions)
        self._worker.finished_links.connect(self._on_links_grabbed)
        self._worker.failed.connect(self._on_grab_failed)
        self._worker.progress.connect(self._on_grab_progress)
        self._worker.start()

    def _stop_grab(self) -> None:
        if self._worker and self._worker.isRunning():
            self._worker.terminate()
            self._worker.wait()
        self.grab_btn.setEnabled(True)
        self.stop_grab_btn.setEnabled(False)
        self.grab_progress.setVisible(False)
        self.status_label.setText(tr("site_grabber.stopped"))

    def _on_grab_progress(self, message: str) -> None:
        self.status_label.setText(message)

    def _on_links_grabbed(self, links: list[str]) -> None:
        self.grab_btn.setEnabled(True)
        self.stop_grab_btn.setEnabled(False)
        self.grab_progress.setVisible(False)

        if not links:
            self.status_label.setText(tr("site_grabber.no_links"))
            return

        self.status_label.setText(tr("site_grabber.found_count", count=len(links)))
        self._populate_results(links)
        self.download_selected_btn.setEnabled(True)
        self.download_all_btn.setEnabled(True)

    def _on_grab_failed(self, error: str) -> None:
        self.grab_btn.setEnabled(True)
        self.stop_grab_btn.setEnabled(False)
        self.grab_progress.setVisible(False)
        self.status_label.setText(tr("site_grabber.error", error=error))
        QMessageBox.warning(self, tr("site_grabber.error_title"), error)

    def _populate_results(self, links: list[str]) -> None:
        """Populate the results table with grabbed links."""
        self.results_table.setRowCount(len(links))
        for row, url in enumerate(links):
            parsed = urlparse(url)
            filename = Path(parsed.path).name or url
            ext = Path(filename).suffix.lower()

            # Select checkbox
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            chk.setCheckState(Qt.CheckState.Checked)
            self.results_table.setItem(row, 0, chk)

            # Filename
            name_item = QTableWidgetItem(filename)
            name_item.setData(Qt.ItemDataRole.UserRole, url)
            self.results_table.setItem(row, 1, name_item)

            # Size (unknown initially)
            size_item = QTableWidgetItem(tr("site_grabber.unknown"))
            size_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.results_table.setItem(row, 2, size_item)

            # Type
            type_item = QTableWidgetItem(self._guess_type(ext))
            self.results_table.setItem(row, 3, type_item)

            # URL
            url_item = QTableWidgetItem(url)
            url_item.setToolTip(url)
            self.results_table.setItem(row, 4, url_item)

            # Status
            status_item = QTableWidgetItem(tr("site_grabber.ready"))
            self.results_table.setItem(row, 5, status_item)

            self._grabbed_links.append(
                {
                    "url": url,
                    "filename": filename,
                    "ext": ext,
                    "row": row,
                }
            )

    def _guess_type(self, ext: str) -> str:
        from download_manager.categories import DEFAULT_CATEGORIES

        for cat, exts in DEFAULT_CATEGORIES.items():
            if ext in exts:
                return cat
        return "Other"

    def _apply_type_filter(self) -> None:
        """Filter the results table by file type."""
        filter_type = self.type_filter.currentData()
        if filter_type == "all":
            for row in range(self.results_table.rowCount()):
                self.results_table.setRowHidden(row, False)
            return

        from download_manager.categories import DEFAULT_CATEGORIES

        allowed_exts: set[str] = set(DEFAULT_CATEGORIES.get(filter_type.capitalize(), set()))

        for row in range(self.results_table.rowCount()):
            item = self.results_table.item(row, 1)
            if item:
                filename = item.text()
                ext = Path(filename).suffix.lower()
                self.results_table.setRowHidden(row, ext not in allowed_exts)

    def _toggle_select_all(self, state: int) -> None:
        """Select/deselect all visible rows."""
        check_state = Qt.CheckState(state)
        for row in range(self.results_table.rowCount()):
            if not self.results_table.isRowHidden(row):
                item = self.results_table.item(row, 0)
                if item:
                    item.setCheckState(check_state)

    def _get_selected_rows(self) -> list[int]:
        """Get list of selected row indices."""
        selected = []
        for row in range(self.results_table.rowCount()):
            if not self.results_table.isRowHidden(row):
                item = self.results_table.item(row, 0)
                if item and item.checkState() == Qt.CheckState.Checked:
                    selected.append(row)
        return selected

    def selected_urls(self) -> list[str]:
        """Return the URLs of the selected rows."""
        return [
            self._grabbed_links[row]["url"]
            for row in self._get_selected_rows()
            if row < len(self._grabbed_links)
        ]

    def _download_selected(self) -> None:
        selected_rows = self._get_selected_rows()
        if not selected_rows:
            QMessageBox.information(
                self, tr("site_grabber.no_selection"), tr("site_grabber.select_files")
            )
            return
        self._start_downloads(selected_rows)

    def _download_all(self) -> None:
        all_rows = [
            row
            for row in range(self.results_table.rowCount())
            if not self.results_table.isRowHidden(row)
        ]
        if not all_rows:
            return
        self._start_downloads(all_rows)

    def _start_downloads(self, rows: list[int]) -> None:
        """Start downloading the selected files."""
        output_dir = QFileDialog.getExistingDirectory(self, tr("site_grabber.select_folder"))
        if not output_dir:
            return

        self.download_selected_btn.setEnabled(False)
        self.download_all_btn.setEnabled(False)

        for row in rows:
            link_data = self._grabbed_links[row]
            self._update_row_status(row, tr("site_grabber.downloading"))

            worker = _DownloadWorker(link_data["url"], output_dir, self.manager)
            worker.finished.connect(
                lambda url, path, r=row: self._on_download_finished(url, path, r)
            )
            worker.failed.connect(lambda url, err, r=row: self._on_download_failed(url, err, r))
            worker.progress.connect(lambda url, d, t: self._on_download_progress(url, d, t))
            worker.start()
            self._download_workers.append(worker)

    def _on_download_progress(self, url: str, downloaded: int, total: int) -> None:
        # Find the row for this URL
        for link in self._grabbed_links:
            if link["url"] == url:
                row = link["row"]
                status_item = self.results_table.item(row, 5)
                if status_item:
                    if total > 0:
                        pct = int(downloaded * 100 / total)
                        status_item.setText(f"{pct}%")
                    break

    def _on_download_finished(self, url: str, local_path: str, row: int) -> None:
        self._update_row_status(row, tr("site_grabber.completed"))
        size_item = self.results_table.item(row, 2)
        if size_item:
            try:
                size = Path(local_path).stat().st_size
                from download_manager.progress import format_bytes

                size_item.setText(format_bytes(size))
            except OSError:
                pass

    def _on_download_failed(self, url: str, error: str, row: int) -> None:
        self._update_row_status(row, tr("site_grabber.failed"))
        status_item = self.results_table.item(row, 5)
        if status_item:
            status_item.setToolTip(error)

    def _update_row_status(self, row: int, status: str) -> None:
        item = self.results_table.item(row, 5)
        if item:
            item.setText(status)

    def _clear_results(self) -> None:
        self.results_table.setRowCount(0)
        self._grabbed_links.clear()
        self.download_selected_btn.setEnabled(False)
        self.download_all_btn.setEnabled(False)
        self.status_label.setText("")

    def closeEvent(self, event: QCloseEvent) -> None:
        # Stop any running workers
        if self._worker and self._worker.isRunning():
            self._worker.terminate()
            self._worker.wait()
        for worker in self._download_workers:
            if worker.isRunning():
                worker.terminate()
                worker.wait()
        super().closeEvent(event)
