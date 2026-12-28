"""A spin box whose arrows follow the GigaXML palette in both themes."""

from __future__ import annotations

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPaintEvent, QPolygonF
from PySide6.QtWidgets import QAbstractSpinBox, QSpinBox, QWidget

from gigaxml.gui.theme import tokens

__all__ = ["SpinBox"]


class SpinBox(QSpinBox):
    """A QSpinBox with two painted arrows instead of the platform's styled buttons.

    Qt's style sheet draws the native spin buttons as a thin line once the frame is styled,
    and the built-in arrow images are black in both palettes. Painting the two triangles
    here keeps them legible in light and dark mode without shipping bitmap assets.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self._dark = False

    def set_dark(self, dark: bool) -> None:
        if dark != self._dark:
            self._dark = dark
            self.update()

    def _arrow_area(self) -> int:
        return 24

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 (Qt naming)
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(tokens(self._dark)["muted"]))
        cx = self.width() - 13.0
        cy = self.height() / 2.0
        up = QPolygonF(
            [QPointF(cx, cy - 5.0), QPointF(cx - 4.0, cy - 0.5), QPointF(cx + 4.0, cy - 0.5)]
        )
        down = QPolygonF(
            [QPointF(cx, cy + 5.0), QPointF(cx - 4.0, cy + 0.5), QPointF(cx + 4.0, cy + 0.5)]
        )
        painter.drawPolygon(up)
        painter.drawPolygon(down)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt naming)
        if (
            event.button() == Qt.MouseButton.LeftButton
            and event.position().x() >= self.width() - self._arrow_area()
        ):
            if event.position().y() < self.height() / 2.0:
                self.stepUp()
            else:
                self.stepDown()
            event.accept()
            return
        super().mousePressEvent(event)
