"""A rounded, hairline-bordered card with header, body and footer slots."""

from __future__ import annotations

from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLayout, QVBoxLayout, QWidget

__all__ = ["SectionCard"]


class SectionCard(QFrame):
    """The shared container for a page section."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        title: str = "",
        badge: str = "",
        header_visible: bool = True,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("section_card")
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(20, 18, 20, 20)
        self._layout.setSpacing(14)

        self._header_widget = QWidget(self)
        header = QHBoxLayout(self._header_widget)
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(8)
        self._title = QLabel(title, self._header_widget)
        self._title.setObjectName("section_card_title")
        self._title.setVisible(bool(title))
        header.addWidget(self._title)
        self._badge = QLabel(badge, self._header_widget)
        self._badge.setObjectName("section_card_badge")
        self._badge.setVisible(bool(badge))
        header.addWidget(self._badge)
        header.addStretch(1)
        self._header_actions = QHBoxLayout()
        self._header_actions.setSpacing(8)
        header.addLayout(self._header_actions)
        self._header_widget.setVisible(header_visible)
        self._layout.addWidget(self._header_widget)

        self._body = QVBoxLayout()
        self._body.setSpacing(12)
        self._layout.addLayout(self._body, 1)

        self._footer_widget = QWidget(self)
        self._footer = QHBoxLayout(self._footer_widget)
        self._footer.setContentsMargins(0, 0, 0, 0)
        self._footer.setSpacing(8)
        self._footer_widget.setVisible(False)
        self._layout.addWidget(self._footer_widget)

    def body_layout(self) -> QVBoxLayout:
        return self._body

    def footer_layout(self) -> QHBoxLayout:
        return self._footer

    def header_actions_layout(self) -> QHBoxLayout:
        return self._header_actions

    def add_widget(self, widget: QWidget, stretch: int = 0) -> QWidget:
        self._body.addWidget(widget, stretch)
        return widget

    def add_layout(self, layout: QLayout, stretch: int = 0) -> None:
        self._body.addLayout(layout, stretch)

    def add_footer_widget(self, widget: QWidget, stretch: int = 0) -> QWidget:
        self._footer.addWidget(widget, stretch)
        self._footer_widget.setVisible(True)
        return widget

    def add_header_action(self, widget: QWidget) -> QWidget:
        self._header_actions.addWidget(widget)
        self._header_widget.setVisible(True)
        return widget

    def set_title(self, text: str) -> None:
        self._title.setText(text)
        self._title.setVisible(bool(text))

    def set_badge(self, text: str) -> None:
        self._badge.setText(text)
        self._badge.setVisible(bool(text))

    def set_header_visible(self, visible: bool) -> None:
        self._header_widget.setVisible(visible)

    def set_footer_visible(self, visible: bool) -> None:
        self._footer_widget.setVisible(visible)

    def title_text(self) -> str:
        return self._title.text()

    def badge_text(self) -> str:
        return self._badge.text()
