from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class BatchDownloadDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Batch Download")
        self.resize(520, 420)
        layout = QVBoxLayout(self)

        layout.addWidget(QLabel("URLs (one per line):"))
        self.url_list = QListWidget()
        layout.addWidget(self.url_list)

        row = QHBoxLayout()
        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText("Paste a URL and click Add")
        row.addWidget(self.url_input)
        add_btn = QPushButton("Add")
        add_btn.clicked.connect(self._add_url)
        row.addWidget(add_btn)
        layout.addLayout(row)

        folder_row = QHBoxLayout()
        self.folder_input = QLineEdit()
        self.folder_input.setPlaceholderText("Output folder")
        folder_row.addWidget(self.folder_input)
        browse_btn = QPushButton("Browse")
        browse_btn.clicked.connect(self._browse)
        folder_row.addWidget(browse_btn)
        layout.addLayout(folder_row)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _add_url(self) -> None:
        text = self.url_input.text().strip()
        if text:
            self.url_list.addItem(text)
            self.url_input.clear()

    def _browse(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select output folder")
        if folder:
            self.folder_input.setText(folder)

    def urls(self) -> list[str]:
        return [self.url_list.item(i).text() for i in range(self.url_list.count())]

    def output_folder(self) -> str:
        return self.folder_input.text().strip()
