"""The GigaXML mark, drawn with QPainter so no image file is needed.

The mark is a rounded teal-to-blue tile carrying a geometric "GX" ligature made of the
two initials of the product name. It is the desktop counterpart of the inline SVG used
by the web workbench (``web/static/public/logo-mark.svg``).
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)


def draw_mark(painter: QPainter, x: float, y: float, size: float) -> None:
    """Paint the GX tile into the square ``(x, y, size, size)`` of ``painter``."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.translate(x, y)
    painter.scale(size / 64.0, size / 64.0)

    tile = QPainterPath()
    tile.addRoundedRect(QRectF(3, 3, 58, 58), 16, 16)
    gradient = QLinearGradient(3, 3, 61, 61)
    gradient.setColorAt(0.0, QColor("#0b7a72"))
    gradient.setColorAt(0.55, QColor("#0d9488"))
    gradient.setColorAt(1.0, QColor("#2563eb"))
    painter.fillPath(tile, QBrush(gradient))

    sheen = QLinearGradient(3, 3, 46.5, 61)
    sheen.setColorAt(0.0, QColor(255, 255, 255, 61))
    sheen.setColorAt(0.55, QColor(255, 255, 255, 0))
    painter.fillPath(tile, QBrush(sheen))

    painter.setPen(QPen(QColor(255, 255, 255, 46), 1.5))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRoundedRect(QRectF(3.75, 3.75, 56.5, 56.5), 15.25, 15.25)

    pen = QPen(
        QColor("#ffffff"),
        5.2,
        Qt.PenStyle.SolidLine,
        Qt.PenCapStyle.RoundCap,
        Qt.PenJoinStyle.RoundJoin,
    )
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    # G: an open ring with a bar into the middle.
    g = QPainterPath()
    g.moveTo(31.77, 25.06)
    g.arcTo(QRectF(12.7, 21.2, 21.6, 21.6), 40, 280)
    painter.drawPath(g)
    painter.drawLine(QPointF(23.5, 32.0), QPointF(33.5, 32.0))

    # X: two crossing diagonals.
    painter.drawLine(QPointF(38.5, 23.0), QPointF(52.0, 41.0))
    painter.drawLine(QPointF(52.0, 23.0), QPointF(38.5, 41.0))
    painter.restore()


def logo_pixmap(size: int = 40) -> QPixmap:
    """Return the mark as a transparent pixmap of the requested pixel size."""
    ratio = 2
    pixmap = QPixmap(size * ratio, size * ratio)
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    draw_mark(painter, 0, 0, size)
    painter.end()
    return pixmap


def logo_icon() -> QIcon:
    """Return the mark as a multi-size window icon."""
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(logo_pixmap(size))
    return icon
