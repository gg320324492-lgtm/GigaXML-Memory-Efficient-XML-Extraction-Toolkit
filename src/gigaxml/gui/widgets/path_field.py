"""Path fields that show the middle of a long path, keep the full value and offer a copy."""

from __future__ import annotations

from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QFocusEvent, QResizeEvent
from PySide6.QtWidgets import QApplication, QLineEdit, QPushButton, QWidget

from gigaxml.workbench.i18n import tr

__all__ = ["PathLineEdit", "copy_path_button"]


class PathLineEdit(QLineEdit):
    """A line edit whose displayed text is elided in the middle when it does not have focus.

    The full path stays the value: :meth:`text` always returns it, so every caller that
    reads the field (building CLI arguments, saving state, comparing paths) sees the real
    path rather than the ellipsis painted on screen. Focusing the field restores the full
    text for editing.
    """

    def __init__(self, parent: QWidget | None = None, text: str = "") -> None:
        super().__init__(parent)
        self._full_text = ""
        self._displaying = False
        self.textChanged.connect(self._remember_edit)
        self.editingFinished.connect(self._show_elided)
        if text:
            self.setText(text)

    def text(self) -> str:  # type: ignore[override]
        return self._full_text

    def setText(self, text: str) -> None:  # type: ignore[override]  # noqa: N802
        value = "" if text is None else str(text)
        changed = value != self._full_text
        self._full_text = value
        self.setToolTip(value)
        self._render(self.hasFocus())
        if changed:
            self.textChanged.emit(value)

    def clear(self) -> None:  # type: ignore[override]
        self.setText("")

    def _remember_edit(self, text: str) -> None:
        if self._displaying:
            return
        self._full_text = text
        self.setToolTip(text)

    def _render(self, full: bool) -> None:
        blocker = QSignalBlocker(self)
        self._displaying = True
        try:
            if full:
                QLineEdit.setText(self, self._full_text)
                self.setCursorPosition(len(self._full_text))
            else:
                display = self._full_text
                available = max(0, self.width() - 20)
                if available > 40:
                    metrics = self.fontMetrics()
                    if metrics.horizontalAdvance(display) > available:
                        display = metrics.elidedText(
                            display, Qt.TextElideMode.ElideMiddle, available
                        )
                QLineEdit.setText(self, display)
                self.setCursorPosition(0)
        finally:
            self._displaying = False
            del blocker

    def _show_elided(self) -> None:
        if not self.hasFocus():
            self._render(False)

    def focusInEvent(self, event: QFocusEvent) -> None:  # noqa: N802 (Qt naming)
        super().focusInEvent(event)
        self._render(True)

    def focusOutEvent(self, event: QFocusEvent) -> None:  # noqa: N802 (Qt naming)
        super().focusOutEvent(event)
        self._render(False)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt naming)
        super().resizeEvent(event)
        self._render(self.hasFocus())


def copy_path_button(field: PathLineEdit, parent: QWidget | None = None) -> QPushButton:
    """A compact button that copies the field's full path to the clipboard."""
    button = QPushButton("\u29c9", parent if parent is not None else field.parentWidget())
    button.setObjectName("path_copy")
    button.setToolTip(tr("Copy path"))
    button.setFixedSize(28, 28)
    button.setCursor(Qt.CursorShape.PointingHandCursor)

    reset = QTimer(button)
    reset.setSingleShot(True)
    reset.timeout.connect(lambda: button.setToolTip(tr("Copy path")))

    def copy() -> None:
        QApplication.clipboard().setText(field.text())
        button.setToolTip(tr("Copied"))
        reset.start(1600)

    button.clicked.connect(copy)
    return button
