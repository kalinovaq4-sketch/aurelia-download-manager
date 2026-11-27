from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from download_manager.i18n import tr
from download_manager.ui.theme import fit_dialog_to_screen, scale


class OnboardingDialog(QDialog):
    """Three-card first-run tour for the core Aurelia workflows."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("onboardingDialog")
        self.setWindowTitle(tr("onboarding.title"))
        self.setModal(True)
        self._index = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Scrollable content area for small screens
        scroll = QScrollArea(self)
        scroll.setObjectName("onboardingScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(scale(24), scale(20), scale(24), scale(20))
        content_layout.setSpacing(scale(16))

        self.step_label = QLabel()
        self.step_label.setObjectName("panelSubheading")
        content_layout.addWidget(self.step_label)

        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_card("welcome", "welcome_description"))
        self.pages.addWidget(self._build_browser_card())
        self.pages.addWidget(self._build_card("tray", "tray_description"))
        content_layout.addWidget(self.pages, 1)

        scroll.setWidget(content)
        root.addWidget(scroll, 1)

        # Fixed footer with buttons
        footer = QWidget()
        footer.setObjectName("onboardingFooter")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(scale(24), scale(12), scale(24), scale(20))
        footer_layout.setSpacing(scale(10))
        self.back_button = QPushButton(tr("onboarding.back"))
        self.back_button.setObjectName("secondary")
        self.back_button.clicked.connect(self._back)
        footer_layout.addWidget(self.back_button)
        footer_layout.addStretch(1)
        self.next_button = QPushButton(tr("onboarding.next"))
        self.next_button.setObjectName("PrimaryBtn")
        self.next_button.clicked.connect(self._next)
        footer_layout.addWidget(self.next_button)
        root.addWidget(footer)

        fit_dialog_to_screen(self, preferred_width=560, preferred_height=500)
        self._refresh_controls()

    def _build_card(self, title_key: str, description_key: str) -> QWidget:
        card = QFrame()
        card.setObjectName("onboardingCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(scale(28), scale(24), scale(28), scale(24))
        layout.setSpacing(scale(16))
        title = QLabel(tr(f"onboarding.{title_key}"))
        title.setObjectName("panelHeading")
        title.setWordWrap(True)
        layout.addWidget(title)
        description = QLabel(tr(f"onboarding.{description_key}"))
        description.setObjectName("panelValue")
        description.setWordWrap(True)
        layout.addWidget(description)
        layout.addStretch(1)
        return card

    def _build_browser_card(self) -> QWidget:
        card = self._build_card("browser", "browser_description")
        layout = card.layout()
        assert isinstance(layout, QVBoxLayout)
        steps = QHBoxLayout()
        steps.setSpacing(scale(12))
        for number, key in enumerate(
            ("browser_step_extensions", "browser_step_aurelia", "browser_step_pin"), start=1
        ):
            step = QFrame()
            step.setObjectName("onboardingStep")
            step_layout = QVBoxLayout(step)
            step_layout.setContentsMargins(scale(16), scale(18), scale(16), scale(18))
            step_layout.setSpacing(scale(10))
            badge = QLabel(str(number))
            badge.setObjectName("onboardingStepNumber")
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setFixedSize(scale(36), scale(36))
            step_layout.addWidget(badge, 0, Qt.AlignmentFlag.AlignHCenter)
            label = QLabel(tr(f"onboarding.{key}"))
            label.setWordWrap(True)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            step_layout.addWidget(label, 1)
            steps.addWidget(step, 1)
        layout.addLayout(steps)
        return card

    def _refresh_controls(self) -> None:
        self.pages.setCurrentIndex(self._index)
        self.step_label.setText(tr("onboarding.step", current=self._index + 1, total=3))
        self.back_button.setEnabled(self._index > 0)
        self.next_button.setText(
            tr("onboarding.finish") if self._index == 2 else tr("onboarding.next")
        )

    def _back(self) -> None:
        if self._index > 0:
            self._index -= 1
            self._refresh_controls()

    def _next(self) -> None:
        if self._index < 2:
            self._index += 1
            self._refresh_controls()
        else:
            self.accept()
