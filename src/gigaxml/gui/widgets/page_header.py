"""Page header: eyebrow, serif title, description and right-aligned actions."""

from __future__ import annotations

import html

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QFont, QShowEvent
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from gigaxml.gui.theme import tokens
from gigaxml.gui.widgets.buttons import make_button

__all__ = ["PageHeader"]


class PageHeader(QWidget):
    """The shared header every page opens with."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        eyebrow: str = "",
        title: str = "",
        description: str = "",
        accent: str | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("page_header")
        self._dark = False
        self._title = title
        self._accent = accent
        self._buttons: list[QWidget] = []

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        text_col = QVBoxLayout()
        text_col.setSpacing(4)
        self._eyebrow = QLabel(eyebrow, self)
        self._eyebrow.setObjectName("page_eyebrow")
        eyebrow_font = self._eyebrow.font()
        eyebrow_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.4)
        self._eyebrow.setFont(eyebrow_font)
        self._eyebrow.setVisible(bool(eyebrow))
        text_col.addWidget(self._eyebrow)

        self._title_label = QLabel(self)
        self._title_label.setObjectName("page_title")
        self._title_label.setWordWrap(True)
        text_col.addWidget(self._title_label)

        self._description = QLabel(description, self)
        self._description.setObjectName("page_description")
        self._description.setWordWrap(True)
        self._description.setMaximumWidth(760)
        self._description.setVisible(bool(description))
        text_col.addWidget(self._description)
        layout.addLayout(text_col, 1)

        self._actions = QHBoxLayout()
        self._actions.setSpacing(8)
        self._actions.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight)
        layout.addLayout(self._actions)
        self._refresh_title()

    def _refresh_title(self) -> None:
        if self._accent and self._accent in self._title:
            before, _, after = self._title.partition(self._accent)
            color = tokens(self._dark)["acc"]
            self._title_label.setTextFormat(Qt.TextFormat.RichText)
            accent_html = (
                f'<span style="color:{color}; font-style:italic;">'
                f"{html.escape(self._accent)}</span>"
            )
            self._title_label.setText(f"{html.escape(before)}{accent_html}{html.escape(after)}")
        else:
            self._title_label.setTextFormat(Qt.TextFormat.PlainText)
            self._title_label.setText(self._title)

    def set_eyebrow(self, text: str) -> None:
        self._eyebrow.setText(text)
        self._eyebrow.setVisible(bool(text))

    def set_title(self, title: str, *, accent: str | None = None) -> None:
        self._title = title
        self._accent = accent
        self._refresh_title()

    def set_description(self, text: str) -> None:
        self._description.setText(text)
        self._description.setVisible(bool(text))

    def add_action(self, widget: QWidget) -> QWidget:
        """Add a widget to the right-hand action area."""
        self._actions.addWidget(widget)
        self._buttons.append(widget)
        return widget

    def add_button(
        self,
        text: str,
        slot: object,
        *,
        kind: str = "secondary",
        icon_name: str | None = None,
    ) -> QWidget:
        """Create and add a button to the action area."""
        button = make_button(text, self, kind=kind, icon_name=icon_name)
        if callable(slot):
            button.clicked.connect(slot)
        return self.add_action(button)

    def actions_layout(self) -> QHBoxLayout:
        return self._actions

    def action_buttons(self) -> tuple[QWidget, ...]:
        return tuple(self._buttons)

    def eyebrow_text(self) -> str:
        return self._eyebrow.text()

    def title_text(self) -> str:
        return self._title

    def description_text(self) -> str:
        return self._description.text()

    def set_dark(self, dark: bool) -> None:
        if dark == self._dark:
            return
        self._dark = dark
        self._refresh_title()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 (Qt naming)
        self._sync_palette()
        super().showEvent(event)

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 (Qt naming)
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.StyleChange):
            self._sync_palette()
        super().changeEvent(event)

    def _sync_palette(self) -> None:
        dark = self.palette().window().color().lightness() < 128
        self.set_dark(dark)
