"""An inline error card: a wrapping detail, a copy button and actions.

Long error messages used to be squeezed into a status line next to a control, where they
were truncated to one line and forced a horizontal scroll bar. A card gives the message
its own width, wraps long paths at any character and keeps the actions that resolve it
next to the words that explain it.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QTextOption
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from gigaxml.gui.widgets.buttons import make_button
from gigaxml.workbench.i18n import tr

__all__ = ["ErrorCard"]


class ErrorCard(QFrame):
    """A bordered card for a long, selectable error with a copy action."""

    def __init__(self, parent: QWidget | None = None, *, title: str = "") -> None:
        super().__init__(parent)
        self.setObjectName("error_card")
        self.setProperty("state", "error")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 12)
        layout.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(8)
        self._title = QLabel(title, self)
        self._title.setObjectName("error_title")
        self._title.setWordWrap(True)
        top.addWidget(self._title, 1)
        self._actions = QHBoxLayout()
        self._actions.setSpacing(6)
        top.addLayout(self._actions)
        self._copy = make_button(tr("Copy error"), self, kind="ghost", icon_name="copy")
        self._copy.setObjectName("error_copy")
        self._copy.clicked.connect(self._copy_detail)
        self._actions.addWidget(self._copy)
        layout.addLayout(top)

        self._detail = QTextBrowser(self)
        self._detail.setObjectName("error_detail")
        self._detail.setFrameShape(QFrame.Shape.NoFrame)
        self._detail.setOpenLinks(False)
        self._detail.setWordWrapMode(QTextOption.WrapMode.WrapAnywhere)
        self._detail.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._detail.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._detail.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._detail.setMinimumWidth(1)
        self._detail.setMinimumHeight(34)
        self._detail.setMaximumHeight(120)
        layout.addWidget(self._detail)
        self._action_buttons: list[QPushButton] = []
        self._detail_text = ""
        self.setVisible(False)

    def set_error(self, detail: str, *, title: str | None = None) -> None:
        if title is not None:
            self._title.setText(title)
        self._detail_text = detail
        self._detail.setPlainText(detail)
        self._detail.setToolTip(detail)
        self.setVisible(bool(detail or self._title.text()))

    def clear(self) -> None:
        self._detail_text = ""
        self._detail.setPlainText("")
        self._detail.setToolTip("")
        self.setVisible(False)

    def is_showing(self) -> bool:
        return not self.isHidden() and bool(self._detail_text or self._title.text())

    def title_text(self) -> str:
        return self._title.text()

    def detail_text(self) -> str:
        return self._detail_text

    def copy_button(self) -> QPushButton:
        return self._copy

    def action_buttons(self) -> tuple[QPushButton, ...]:
        return tuple(self._action_buttons)

    def add_action(
        self, text: str, slot: Callable[[], None], *, kind: str = "secondary"
    ) -> QPushButton:
        button = make_button(text, self, kind=kind)
        button.clicked.connect(slot)
        self._actions.addWidget(button)
        self._action_buttons.append(button)
        return button

    def _copy_detail(self) -> None:
        QApplication.clipboard().setText(self._detail_text or self._detail.toPlainText())
        self._copy.setToolTip(tr("Copied"))
        self._copy.setText(tr("Copied"))

    def resizeEvent(self, event: QEvent) -> None:  # noqa: N802 (Qt naming)
        super().resizeEvent(event)
        width = max(40, self._detail.viewport().width())
        document = self._detail.document()
        document.setTextWidth(width)
        needed = document.size().height()
        self._detail.setFixedHeight(max(34, min(120, int(needed) + 8)))
