from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from download_manager.i18n import tr
from download_manager.ui.theme import scale, tinted_icon_pixmap


class BatchDownloadDialog(QDialog):
    """IDM-style Batch Download dialog with URL pattern support."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("batch_download.title"))
        self.setObjectName("batchDownloadDialog")
        self.resize(scale(640), scale(520))
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(scale(12), scale(12), scale(12), scale(12))
        layout.setSpacing(scale(10))

        # Tab widget for different batch modes
        self.tabs = QTabWidget()
        self.tabs.setObjectName("batchTabs")
        layout.addWidget(self.tabs, 1)

        # Tab 1: URL List (manual entry)
        self._build_url_list_tab()

        # Tab 2: URL Pattern (IDM-style)
        self._build_pattern_tab()

        # Tab 3: Import from file
        self._build_import_tab()

        # Common options
        options_group = QGroupBox(tr("batch_download.common_options"))
        options_layout = QFormLayout(options_group)
        options_layout.setVerticalSpacing(scale(8))

        # Output folder
        folder_row = QHBoxLayout()
        self.folder_input = QLineEdit()
        self.folder_input.setPlaceholderText(tr("batch_download.output_folder"))
        folder_row.addWidget(self.folder_input, 1)
        browse_btn = QPushButton(tr("button.browse"))
        browse_btn.setIcon(tinted_icon_pixmap("folder", 14))
        browse_btn.clicked.connect(self._browse_folder)
        folder_row.addWidget(browse_btn)
        options_layout.addRow(tr("batch_download.output_folder"), folder_row)

        # Category
        self.category_combo = QComboBox()
        from download_manager.categories import CATEGORY_OPTIONS

        for value, label_key in CATEGORY_OPTIONS:
            self.category_combo.addItem(tr(label_key), value)
        options_layout.addRow(tr("batch_download.category"), self.category_combo)

        # Auto-start
        self.auto_start_cb = QCheckBox(tr("batch_download.auto_start"))
        self.auto_start_cb.setChecked(True)
        options_layout.addRow("", self.auto_start_cb)

        # Overwrite existing
        self.overwrite_cb = QCheckBox(tr("batch_download.overwrite"))
        self.overwrite_cb.setChecked(False)
        options_layout.addRow("", self.overwrite_cb)

        layout.addWidget(options_group)

        # Buttons
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _build_url_list_tab(self) -> None:
        tab = QWidget()
        tab_layout = QVBoxLayout(tab)
        tab_layout.setContentsMargins(scale(8), scale(8), scale(8), scale(8))
        tab_layout.setSpacing(scale(8))

        tab_layout.addWidget(QLabel(tr("batch_download.url_list_hint")))

        self.url_list = QListWidget()
        self.url_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.url_list.setAlternatingRowColors(True)
        tab_layout.addWidget(self.url_list, 1)

        # URL input row
        input_row = QHBoxLayout()
        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText(tr("batch_download.url_placeholder"))
        self.url_input.returnPressed.connect(self._add_url)
        input_row.addWidget(self.url_input, 1)

        add_btn = QPushButton(tr("batch_download.add"))
        add_btn.setIcon(tinted_icon_pixmap("plus", 14))
        add_btn.clicked.connect(self._add_url)
        input_row.addWidget(add_btn)

        paste_btn = QPushButton(tr("batch_download.paste"))
        paste_btn.setIcon(tinted_icon_pixmap("clipboard", 14))
        paste_btn.clicked.connect(self._paste_from_clipboard)
        input_row.addWidget(paste_btn)

        tab_layout.addLayout(input_row)

        # List actions
        actions_row = QHBoxLayout()
        remove_btn = QPushButton(tr("batch_download.remove"))
        remove_btn.setIcon(tinted_icon_pixmap("trash", 14))
        remove_btn.clicked.connect(self._remove_selected_urls)
        actions_row.addWidget(remove_btn)

        clear_btn = QPushButton(tr("batch_download.clear"))
        clear_btn.setIcon(tinted_icon_pixmap("trash-2", 14))
        clear_btn.clicked.connect(self._clear_urls)
        actions_row.addWidget(clear_btn)

        actions_row.addStretch()

        tab_layout.addLayout(actions_row)

        self.tabs.addTab(tab, tr("batch_download.tab_urls"))

    def _build_pattern_tab(self) -> None:
        tab = QWidget()
        tab_layout = QVBoxLayout(tab)
        tab_layout.setContentsMargins(scale(8), scale(8), scale(scale(8)), scale(8))
        tab_layout.setSpacing(scale(10))

        tab_layout.addWidget(QLabel(tr("batch_download.pattern_hint")))

        # Pattern input
        pattern_group = QGroupBox(tr("batch_download.pattern"))
        pattern_layout = QFormLayout(pattern_group)
        pattern_layout.setVerticalSpacing(scale(8))

        self.pattern_input = QLineEdit()
        self.pattern_input.setPlaceholderText(tr("batch_download.pattern_placeholder"))
        pattern_layout.addRow(tr("batch_download.url_pattern"), self.pattern_input)

        # Example label
        self.pattern_example = QLabel(tr("batch_download.pattern_example"))
        self.pattern_example.setWordWrap(True)
        self.pattern_example.setStyleSheet("color: #888;")
        pattern_layout.addRow("", self.pattern_example)

        # Range settings
        range_group = QGroupBox(tr("batch_download.range"))
        range_layout = QFormLayout(range_group)
        range_layout.setVerticalSpacing(scale(8))

        self.start_spin = QSpinBox()
        self.start_spin.setRange(1, 9999)
        self.start_spin.setValue(1)
        range_layout.addRow(tr("batch_download.start"), self.start_spin)

        self.end_spin = QSpinBox()
        self.end_spin.setRange(1, 9999)
        self.end_spin.setValue(10)
        range_layout.addRow(tr("batch_download.end"), self.end_spin)

        self.step_spin = QSpinBox()
        self.step_spin.setRange(1, 100)
        self.step_spin.setValue(1)
        range_layout.addRow(tr("batch_download.step"), self.step_spin)

        self.width_spin = QSpinBox()
        self.width_spin.setRange(1, 10)
        self.width_spin.setValue(0)
        self.width_spin.setSpecialValueText(tr("batch_download.auto_width"))
        range_layout.addRow(tr("batch_download.zero_padding"), self.width_spin)

        pattern_layout.addRow(range_group)

        # Preview
        preview_group = QGroupBox(tr("batch_download.preview"))
        preview_layout = QVBoxLayout(preview_group)

        self.preview_list = QListWidget()
        self.preview_list.setMaximumHeight(scale(120))
        self.preview_list.setAlternatingRowColors(True)
        preview_layout.addWidget(self.preview_list)

        pattern_layout.addRow(preview_group)

        # Generate button
        gen_btn = QPushButton(tr("batch_download.generate"))
        gen_btn.setIcon(tinted_icon_pixmap("refresh-cw", 14))
        gen_btn.clicked.connect(self._generate_from_pattern)
        pattern_layout.addRow("", gen_btn)

        tab_layout.addWidget(pattern_group)

        # Connect signals for live preview
        self.pattern_input.textChanged.connect(self._update_preview)
        self.start_spin.valueChanged.connect(self._update_preview)
        self.end_spin.valueChanged.connect(self._update_preview)
        self.step_spin.valueChanged.connect(self._update_preview)
        self.width_spin.valueChanged.connect(self._update_preview)

        tab_layout.addStretch()

        self.tabs.addTab(tab, tr("batch_download.tab_pattern"))

    def _build_import_tab(self) -> None:
        tab = QWidget()
        tab_layout = QVBoxLayout(tab)
        tab_layout.setContentsMargins(scale(8), scale(8), scale(8), scale(8))
        tab_layout.setSpacing(scale(8))

        tab_layout.addWidget(QLabel(tr("batch_download.import_hint")))

        import_row = QHBoxLayout()
        self.import_file_input = QLineEdit()
        self.import_file_input.setPlaceholderText(tr("batch_download.import_file"))
        self.import_file_input.setReadOnly(True)
        import_row.addWidget(self.import_file_input, 1)

        browse_file_btn = QPushButton(tr("button.browse"))
        browse_file_btn.setIcon(tinted_icon_pixmap("folder", 14))
        browse_file_btn.clicked.connect(self._browse_import_file)
        import_row.addWidget(browse_file_btn)

        tab_layout.addLayout(import_row)

        self.import_preview = QListWidget()
        self.import_preview.setAlternatingRowColors(True)
        self.import_preview.setMaximumHeight(scale(150))
        tab_layout.addWidget(self.import_preview)

        import_btn = QPushButton(tr("batch_download.import"))
        import_btn.setIcon(tinted_icon_pixmap("import", 14))
        import_btn.clicked.connect(self._do_import)
        tab_layout.addWidget(import_btn)

        tab_layout.addStretch()

        self.tabs.addTab(tab, tr("batch_download.tab_import"))

    def _add_url(self) -> None:
        text = self.url_input.text().strip()
        if text:
            # Validate URL
            if text.startswith(("http://", "https://", "ftp://")):
                self.url_list.addItem(text)
                self.url_input.clear()
            else:
                QMessageBox.warning(
                    self,
                    tr("batch_download.invalid_url"),
                    tr("batch_download.url_must_start_with_http"),
                )

    def _paste_from_clipboard(self) -> None:
        from PySide6.QtWidgets import QApplication

        clipboard = QApplication.clipboard()
        if clipboard:
            text = clipboard.text()
            lines = [line.strip() for line in text.splitlines() if line.strip()]
            for line in lines:
                if line.startswith(("http://", "https://", "ftp://")):
                    self.url_list.addItem(line)
                else:
                    # Try to extract URLs from text
                    import re

                    urls = re.findall(r'https?://[^\s<>"]+|www\.[^\s<>"]+', line)
                    for url in urls:
                        if not url.startswith("http"):
                            url = "http://" + url
                        self.url_list.addItem(url)

    def _remove_selected_urls(self) -> None:
        for item in self.url_list.selectedItems():
            self.url_list.takeItem(self.url_list.row(item))

    def _clear_urls(self) -> None:
        self.url_list.clear()

    def _browse_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, tr("batch_download.select_folder"))
        if folder:
            self.folder_input.setText(folder)

    def _browse_import_file(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self, tr("batch_download.select_import_file"), "", tr("batch_download.file_filter")
        )
        if file_path:
            self.import_file_input.setText(file_path)
            self._preview_import_file(file_path)

    def _preview_import_file(self, file_path: str) -> None:
        self.import_preview.clear()
        try:
            with open(file_path, encoding="utf-8") as f:
                lines = [line.strip() for line in f if line.strip()]
            for line in lines[:50]:  # Preview first 50
                self.import_preview.addItem(line)
            if len(lines) > 50:
                self.import_preview.addItem(f"... ({len(lines)} total)")
        except OSError as exc:
            QMessageBox.warning(self, tr("batch_download.error"), str(exc))

    def _do_import(self) -> None:
        file_path = self.import_file_input.text().strip()
        if not file_path:
            return
        try:
            with open(file_path, encoding="utf-8") as f:
                lines = [line.strip() for line in f if line.strip()]
            for line in lines:
                if line.startswith(("http://", "https://", "ftp://")):
                    self.url_list.addItem(line)
            self.tabs.setCurrentIndex(0)  # Switch to URL list tab
            self._show_toast(tr("batch_download.imported", count=len(lines)))
        except OSError as exc:
            QMessageBox.warning(self, tr("batch_download.error"), str(exc))

    def _generate_from_pattern(self) -> None:
        pattern = self.pattern_input.text().strip()
        if not pattern:
            return

        # Check if pattern contains placeholders
        if "{}" not in pattern and "{:d}" not in pattern:
            # Try to find numeric part to replace
            import re

            match = re.search(r"(\d+)", pattern)
            if match:
                pattern = pattern[: match.start()] + "{}" + pattern[match.end() :]
                self.pattern_input.setText(pattern)

        start = self.start_spin.value()
        end = self.end_spin.value()
        step = self.step_spin.value()
        width = self.width_spin.value()

        if start > end:
            start, end = end, start

        self.url_list.clear()
        count = 0
        for i in range(start, end + 1, step):
            num_str = str(i).zfill(width) if width > 0 else str(i)
            url = pattern.replace("{}", num_str).replace("{:d}", num_str)
            self.url_list.addItem(url)
            count += 1
            if count >= 1000:  # Safety limit
                break

        self.tabs.setCurrentIndex(0)
        self._show_toast(tr("batch_download.generated", count=count))

    def _update_preview(self) -> None:
        """Update the preview list with first 10 URLs from pattern."""
        pattern = self.pattern_input.text().strip()
        if not pattern:
            self.preview_list.clear()
            return

        # Check if pattern contains placeholders
        if "{}" not in pattern and "{:d}" not in pattern:
            import re

            match = re.search(r"(\d+)", pattern)
            if match:
                pattern = pattern[: match.start()] + "{}" + pattern[match.end() :]

        start = self.start_spin.value()
        end = self.end_spin.value()
        step = self.step_spin.value()
        width = self.width_spin.value()

        if start > end:
            start, end = end, start

        self.preview_list.clear()
        for count, i in enumerate(range(start, min(end + 1, start + 10 * step), step), 1):
            num_str = str(i).zfill(width) if width > 0 else str(i)
            url = pattern.replace("{}", num_str).replace("{:d}", num_str)
            self.preview_list.addItem(url)
            if count >= 10:
                break

        if end - start > 10 * step:
            self.preview_list.addItem(f"... ({((end - start) // step) + 1} total)")

    def _show_toast(self, message: str) -> None:
        # Simple status message
        pass

    def get_urls(self) -> list[str]:
        """Get all URLs from the URL list tab."""
        return [self.url_list.item(i).text() for i in range(self.url_list.count())]

    def get_output_folder(self) -> str:
        return self.folder_input.text().strip()

    def get_category(self) -> str:
        return self.category_combo.currentData() or ""

    def is_auto_start(self) -> bool:
        return self.auto_start_cb.isChecked()

    def is_overwrite(self) -> bool:
        return self.overwrite_cb.isChecked()
