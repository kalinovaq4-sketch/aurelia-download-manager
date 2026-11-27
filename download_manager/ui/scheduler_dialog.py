from __future__ import annotations

from PySide6.QtCore import QTime
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from download_manager.i18n import tr


class SchedulerDialog(QDialog):
    def __init__(
        self,
        start_time: str = "01:00",
        stop_time: str = "06:00",
        enabled: bool = False,
        action: str = "none",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("scheduler.title"))
        self.setModal(True)
        self.setMinimumWidth(360)

        root = QVBoxLayout(self)
        form = QFormLayout()

        self.enabled_checkbox = QCheckBox(tr("scheduler.enabled"))
        self.enabled_checkbox.setChecked(enabled)
        form.addRow("", self.enabled_checkbox)

        self.start_time = QTimeEdit()
        self.start_time.setDisplayFormat("hh:mm")
        self.start_time.setTime(QTime.fromString(start_time, "HH:mm") or QTime(1, 0))
        form.addRow(tr("scheduler.start_time"), self.start_time)

        self.stop_time = QTimeEdit()
        self.stop_time.setDisplayFormat("hh:mm")
        self.stop_time.setTime(QTime.fromString(stop_time, "HH:mm") or QTime(6, 0))
        form.addRow(tr("scheduler.stop_time"), self.stop_time)

        self.action_combo = QComboBox()
        for value, key in (
            ("none", "completion.none"),
            ("exit", "completion.exit"),
            ("sleep", "completion.sleep"),
            ("shutdown", "completion.shutdown"),
        ):
            self.action_combo.addItem(tr(key), value)
        index = self.action_combo.findData(action)
        self.action_combo.setCurrentIndex(max(0, index))
        form.addRow(tr("completion.action"), self.action_combo)
        root.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def values(self) -> tuple[bool, str, str, str]:
        return (
            self.enabled_checkbox.isChecked(),
            self.start_time.time().toString("HH:mm"),
            self.stop_time.time().toString("HH:mm"),
            str(self.action_combo.currentData() or "none"),
        )
