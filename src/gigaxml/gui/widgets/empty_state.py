"""A reusable empty-state block: icon circle, title, description and primary action."""

from __future__ import annotations

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from gigaxml.gui.icons import icon_pixmap
from gigaxml.gui.theme import tokens

__all__ = ["EmptyState"]


class EmptyState(QWidget):
    """Centered icon, title, description, optional action button and hint."""

    action_clicked = Signal()

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        icon: str = "inbox",
        title: str = "",
        description: str = "",
        action_text: str = "",
        hint: str = "",
    ) -> None:
        super().__init__(parent)
        self.setObjectName("empty_state")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self._icon_name = icon
        self._dark = False

        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(10)

        self._icon = QLabel(self)
        self._icon.setObjectName("empty_state_icon")
        self._icon.setFixedSize(52, 52)
        self._icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._icon, 0, Qt.AlignmentFlag.AlignHCenter)

        self._title = QLabel(title, self)
        self._title.setObjectName("empty_state_title")
        self._title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._title.setWordWrap(True)
        layout.addWidget(self._title)

        self._description = QLabel(description, self)
        self._description.setObjectName("empty_state_description")
        self._description.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._description.setWordWrap(True)
        self._description.setMaximumWidth(420)
        layout.addWidget(self._description, 0, Qt.AlignmentFlag.AlignHCenter)

        self._action = QPushButton(action_text, self)
        self._action.setObjectName("empty_state_action")
        self._action.clicked.connect(self.action_clicked.emit)
        self._action.setVisible(bool(action_text))
        layout.addWidget(self._action, 0, Qt.AlignmentFlag.AlignHCenter)

        self._hint = QLabel(hint, self)
        self._hint.setObjectName("empty_state_hint")
        self._hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._hint.setWordWrap(True)
        self._hint.setVisible(bool(hint))
        layout.addWidget(self._hint)

        self._refresh_icon()

    def _refresh_icon(self) -> None:
        palette = tokens(self._dark)
        self._icon.setPixmap(icon_pixmap(self._icon_name, 24, palette["acc"]))

    def set_dark(self, dark: bool) -> None:
        """Switch the icon colour between the light and dark accent."""
        if dark == self._dark:
            return
        self._dark = dark
        self._refresh_icon()

    def set_icon(self, name: str) -> None:
        self._icon_name = name
        self._refresh_icon()

    def set_title(self, text: str) -> None:
        self._title.setText(text)

    def set_description(self, text: str) -> None:
        self._description.setText(text)

    def set_action_text(self, text: str) -> None:
        self._action.setText(text)
        self._action.setVisible(bool(text))

    def set_hint(self, text: str) -> None:
        self._hint.setText(text)
        self._hint.setVisible(bool(text))

    def title_text(self) -> str:
        return self._title.text()

    def description_text(self) -> str:
        return self._description.text()

    def action_text(self) -> str:
        return self._action.text()

    def hint_text(self) -> str:
        return self._hint.text()

    def action_button(self) -> QPushButton:
        return self._action

    def icon_label(self) -> QLabel:
        return self._icon

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 (Qt naming)
        self._sync_palette()
        super().showEvent(event)
        self._pin_height()

    def _pin_height(self) -> None:
        """Keep the block at least as tall as its styled contents.

        Inside a card the surrounding column is allowed to shrink the block below its
        size hint, and Qt's vertical layout then overlaps the fixed icon with the title
        instead of dropping the spacing. Pinning the styled height keeps every row apart.
        """
        self.setMinimumHeight(max(196, self.sizeHint().height()))

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 (Qt naming)
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.StyleChange):
            self._sync_palette()
        super().changeEvent(event)

    def _sync_palette(self) -> None:
        dark = self.palette().window().color().lightness() < 128
        self.set_dark(dark)
