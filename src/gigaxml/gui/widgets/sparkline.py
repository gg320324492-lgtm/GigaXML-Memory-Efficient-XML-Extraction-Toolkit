"""A small progress curve drawn with QPainter."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QLinearGradient, QPainter, QPainterPath, QPaintEvent, QPen
from PySide6.QtWidgets import QWidget

from gigaxml.gui.theme import tokens

__all__ = ["ProgressCurve"]


class ProgressCurve(QWidget):
    """A compact line chart of recent progress samples."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("progress_curve")
        self.setMinimumHeight(72)
        self._points: list[float] = []
        self._dark = False

    def add_value(self, value: float) -> None:
        self._points.append(float(value))
        if len(self._points) > 160:
            self._points = self._points[-160:]
        self.update()

    def clear(self) -> None:
        self._points.clear()
        self.update()

    def point_count(self) -> int:
        return len(self._points)

    def set_dark(self, dark: bool) -> None:
        if dark != self._dark:
            self._dark = dark
            self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 (Qt naming)
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        palette = tokens(self._dark)
        rect = QRectF(self.rect()).adjusted(2, 6, -2, -6)
        if rect.width() <= 0 or rect.height() <= 0:
            return
        if len(self._points) < 2:
            pen = QPen(QColor(palette["line2"]), 1, Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.drawLine(rect.left(), rect.bottom(), rect.right(), rect.bottom())
            if self._points:
                fraction = min(max(self._points[0], 0.0), 100.0) / 100.0
                y = rect.bottom() - fraction * rect.height()
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QBrush(QColor(palette["acc"])))
                painter.drawEllipse(QRectF(rect.right() - 4, y - 4, 8, 8))
            return
        low = min(self._points)
        high = max(self._points)
        span = high - low if high > low else 1.0
        step = rect.width() / (len(self._points) - 1)
        path = QPainterPath()
        for index, value in enumerate(self._points):
            x = rect.left() + step * index
            y = rect.bottom() - (value - low) / span * rect.height()
            if index == 0:
                path.moveTo(x, y)
            else:
                path.lineTo(x, y)
        fill = QPainterPath(path)
        fill.lineTo(rect.right(), rect.bottom())
        fill.lineTo(rect.left(), rect.bottom())
        fill.closeSubpath()
        gradient = QLinearGradient(rect.left(), rect.top(), rect.right(), rect.bottom())
        gradient.setColorAt(0.0, QColor(palette["acc"]))
        gradient.setColorAt(0.55, QColor(palette["acc2"]))
        gradient.setColorAt(1.0, QColor(palette["blue"]))
        painter.setPen(Qt.PenStyle.NoPen)
        soft = QColor(palette["acc"])
        soft.setAlpha(36)
        painter.setBrush(QBrush(soft))
        painter.drawPath(fill)
        pen = QPen(QBrush(gradient), 2.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)
