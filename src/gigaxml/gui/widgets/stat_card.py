"""A compact metric card: uppercase label, serif value and a short note."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget

__all__ = ["StatCard"]


class StatCard(QFrame):
    """One number with its label and explanation."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        label: str = "",
        value: str = "—",
        description: str = "",
    ) -> None:
        super().__init__(parent)
        self.setObjectName("stat_card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 14)
        layout.setSpacing(4)

        self._label = QLabel(label, self)
        self._label.setObjectName("stat_label")
        label_font = self._label.font()
        label_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.1)
        self._label.setFont(label_font)
        layout.addWidget(self._label)

        self._value = QLabel(value, self)
        self._value.setObjectName("stat_value")
        self._value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self._value)

        self._description = QLabel(description, self)
        self._description.setObjectName("stat_description")
        self._description.setWordWrap(True)
        self._description.setVisible(bool(description))
        layout.addWidget(self._description)

    def set_label(self, text: str) -> None:
        self._label.setText(text)

    def set_value(self, text: str) -> None:
        self._value.setText(text)

    def set_description(self, text: str) -> None:
        self._description.setText(text)
        self._description.setVisible(bool(text))

    def label_text(self) -> str:
        return self._label.text()

    def value_text(self) -> str:
        return self._value.text()

    def description_text(self) -> str:
        return self._description.text()
