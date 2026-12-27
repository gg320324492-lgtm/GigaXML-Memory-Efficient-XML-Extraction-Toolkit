"""The GigaXML mark, drawn with QPainter so no image file is needed.

The mark is a rounded teal-to-blue tile carrying a geometric "GX" ligature made of the
two initials of the product name.  It is the desktop counterpart of the inline SVG used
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
    tile.addRoundedRect(QRectF(2, 2, 60, 60), 17, 17)
    gradient = QLinearGradient(2, 2, 62, 62)
    gradient.setColorAt(0.0, QColor("#0d9488"))
    gradient.setColorAt(0.55, QColor("#14b8a6"))
    gradient.setColorAt(1.0, QColor("#3b82f6"))
    painter.fillPath(tile, QBrush(gradient))

    pen = QPen(
        QColor("#ffffff"),
        4.4,
        Qt.PenStyle.SolidLine,
        Qt.PenCapStyle.RoundCap,
        Qt.PenJoinStyle.RoundJoin,
    )
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    # G: an open ring with a bar into the middle.
    g = QPainterPath()
    g.moveTo(34.5, 23.2)
    g.arcTo(QRectF(12.5, 20.5, 23, 23), 38, 286)
    painter.drawPath(g)
    painter.drawLine(QPointF(24.0, 32.0), QPointF(36.0, 32.0))

    # X: two crossing diagonals.
    painter.drawLine(QPointF(39.0, 23.0), QPointF(53.0, 41.0))
    painter.drawLine(QPointF(53.0, 23.0), QPointF(39.0, 41.0))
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
