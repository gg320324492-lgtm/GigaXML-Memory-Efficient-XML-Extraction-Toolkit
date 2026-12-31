"""Line icons for the desktop shell, drawn with QPainter.

Every icon is a 20x20 vector drawing with a 1.6px round-capped stroke, so it stays
crisp at 16/20px and at high DPI without shipping bitmap assets. The names are the
eight tabs plus the empty-state illustrations.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from gigaxml.gui.theme import tokens

__all__ = [
    "ACTION_ICON_NAMES",
    "EMPTY_STATE_ICONS",
    "TAB_ICON_NAMES",
    "icon",
    "icon_pixmap",
    "menu_icon",
    "tab_icon",
]

TAB_ICON_NAMES: tuple[str, ...] = (
    "document",
    "structure",
    "fields",
    "preview",
    "execute",
    "batch",
    "history",
    "settings",
)

EMPTY_STATE_ICONS: tuple[str, ...] = ("inbox", "check", "alert", "history", "search")

ACTION_ICON_NAMES: tuple[str, ...] = (
    "open",
    "save",
    "quit",
    "refresh",
    "play",
    "stop",
    "add",
    "delete",
    "up",
    "down",
    "copy",
    "sun",
    "moon",
    "monitor",
    "language",
    "help",
    "info",
    "folder",
)


def _document(painter: QPainter) -> None:
    page = QPainterPath()
    page.moveTo(5, 2.5)
    page.lineTo(11.5, 2.5)
    page.lineTo(15, 6)
    page.lineTo(15, 17.5)
    page.lineTo(5, 17.5)
    page.closeSubpath()
    painter.drawPath(page)
    painter.drawLine(QPointF(11.5, 2.5), QPointF(11.5, 6))
    painter.drawLine(QPointF(11.5, 6), QPointF(15, 6))
    painter.drawLine(QPointF(7.5, 10), QPointF(12.5, 10))
    painter.drawLine(QPointF(7.5, 13), QPointF(12.5, 13))


def _structure(painter: QPainter) -> None:
    painter.drawRoundedRect(QRectF(8, 2.5, 4, 3), 1, 1)
    painter.drawRoundedRect(QRectF(2.5, 14.5, 4, 3), 1, 1)
    painter.drawRoundedRect(QRectF(13.5, 14.5, 4, 3), 1, 1)
    painter.drawLine(QPointF(10, 5.5), QPointF(10, 10))
    painter.drawLine(QPointF(4.5, 10), QPointF(15.5, 10))
    painter.drawLine(QPointF(4.5, 10), QPointF(4.5, 14.5))
    painter.drawLine(QPointF(15.5, 10), QPointF(15.5, 14.5))


def _fields(painter: QPainter) -> None:
    painter.drawRoundedRect(QRectF(3, 3.5, 14, 13), 2, 2)
    painter.drawLine(QPointF(3, 8), QPointF(17, 8))
    painter.drawLine(QPointF(3, 12.5), QPointF(17, 12.5))
    painter.drawLine(QPointF(8, 3.5), QPointF(8, 16.5))


def _preview(painter: QPainter) -> None:
    eye = QPainterPath()
    eye.moveTo(2.5, 10)
    eye.quadTo(10, 3.5, 17.5, 10)
    eye.quadTo(10, 16.5, 2.5, 10)
    painter.drawPath(eye)
    painter.drawEllipse(QPointF(10, 10), 2.8, 2.8)


def _execute(painter: QPainter) -> None:
    painter.drawEllipse(QPointF(10, 10), 7.5, 7.5)
    play = QPainterPath()
    play.moveTo(8.2, 6.8)
    play.lineTo(13.8, 10)
    play.lineTo(8.2, 13.2)
    play.closeSubpath()
    painter.drawPath(play)


def _batch(painter: QPainter) -> None:
    painter.drawRoundedRect(QRectF(5, 2.5, 10, 3.5), 1, 1)
    painter.drawRoundedRect(QRectF(3.5, 8.2, 13, 3.5), 1, 1)
    painter.drawRoundedRect(QRectF(2.5, 13.9, 15, 3.5), 1, 1)


def _history(painter: QPainter) -> None:
    painter.drawEllipse(QPointF(10, 10), 7.5, 7.5)
    painter.drawLine(QPointF(10, 5.5), QPointF(10, 10))
    painter.drawLine(QPointF(10, 10), QPointF(13, 11.8))


def _settings(painter: QPainter) -> None:
    for y, knob in ((5.5, 7.0), (10.0, 13.0), (14.5, 8.5)):
        painter.drawLine(QPointF(3, y), QPointF(17, y))
        painter.drawEllipse(QPointF(knob, y), 1.8, 1.8)


def _inbox(painter: QPainter) -> None:
    tray = QPainterPath()
    tray.moveTo(3, 11)
    tray.lineTo(5.5, 4)
    tray.lineTo(14.5, 4)
    tray.lineTo(17, 11)
    tray.lineTo(17, 16)
    tray.lineTo(3, 16)
    tray.closeSubpath()
    painter.drawPath(tray)
    painter.drawLine(QPointF(3, 11), QPointF(6.5, 11))
    painter.drawLine(QPointF(6.5, 11), QPointF(8, 13.5))
    painter.drawLine(QPointF(8, 13.5), QPointF(12, 13.5))
    painter.drawLine(QPointF(12, 13.5), QPointF(13.5, 11))
    painter.drawLine(QPointF(13.5, 11), QPointF(17, 11))


def _check(painter: QPainter) -> None:
    painter.drawEllipse(QPointF(10, 10), 7.5, 7.5)
    painter.drawLine(QPointF(6.5, 10.2), QPointF(9, 12.7))
    painter.drawLine(QPointF(9, 12.7), QPointF(13.8, 7.5))


def _alert(painter: QPainter) -> None:
    triangle = QPainterPath()
    triangle.moveTo(10, 3)
    triangle.lineTo(17.5, 16.5)
    triangle.lineTo(2.5, 16.5)
    triangle.closeSubpath()
    painter.drawPath(triangle)
    painter.drawLine(QPointF(10, 8), QPointF(10, 12))
    painter.drawEllipse(QPointF(10, 14.2), 0.8, 0.8)


def _search(painter: QPainter) -> None:
    painter.drawEllipse(QPointF(8.8, 8.8), 5.2, 5.2)
    painter.drawLine(QPointF(12.8, 12.8), QPointF(17, 17))


def _open(painter: QPainter) -> None:
    folder = QPainterPath()
    folder.moveTo(2.5, 6.5)
    folder.lineTo(8, 6.5)
    folder.lineTo(9.5, 8.5)
    folder.lineTo(17.5, 8.5)
    folder.lineTo(17.5, 16)
    folder.lineTo(2.5, 16)
    folder.closeSubpath()
    painter.drawPath(folder)
    painter.drawLine(QPointF(10, 12.5), QPointF(14, 12.5))
    painter.drawLine(QPointF(12.4, 10.9), QPointF(14, 12.5))
    painter.drawLine(QPointF(12.4, 14.1), QPointF(14, 12.5))


def _save(painter: QPainter) -> None:
    painter.drawRoundedRect(QRectF(3, 3.5, 14, 13), 1.5, 1.5)
    painter.drawRect(QRectF(6.5, 3.5, 7, 4.5))
    painter.drawRect(QRectF(6, 11, 8, 5.5))


def _quit(painter: QPainter) -> None:
    painter.drawArc(QRectF(4, 4, 12, 12), 300 * 16, 300 * 16)
    painter.drawLine(QPointF(10, 3), QPointF(10, 9.5))


def _refresh(painter: QPainter) -> None:
    painter.drawArc(QRectF(3.5, 3.5, 13, 13), 40 * 16, 280 * 16)
    painter.drawLine(QPointF(14.5, 3.5), QPointF(16.5, 7.5))
    painter.drawLine(QPointF(16.5, 7.5), QPointF(12.5, 7.5))


def _play(painter: QPainter) -> None:
    triangle = QPainterPath()
    triangle.moveTo(6.5, 4)
    triangle.lineTo(16, 10)
    triangle.lineTo(6.5, 16)
    triangle.closeSubpath()
    painter.drawPath(triangle)


def _stop(painter: QPainter) -> None:
    painter.drawRoundedRect(QRectF(5, 5, 10, 10), 1.5, 1.5)


def _add(painter: QPainter) -> None:
    painter.drawLine(QPointF(10, 4), QPointF(10, 16))
    painter.drawLine(QPointF(4, 10), QPointF(16, 10))


def _delete(painter: QPainter) -> None:
    painter.drawLine(QPointF(4, 6), QPointF(16, 6))
    painter.drawLine(QPointF(8, 4), QPointF(12, 4))
    painter.drawRoundedRect(QRectF(5.5, 6, 9, 11), 1, 1)
    painter.drawLine(QPointF(8.5, 9), QPointF(8.5, 14))
    painter.drawLine(QPointF(11.5, 9), QPointF(11.5, 14))


def _up(painter: QPainter) -> None:
    painter.drawLine(QPointF(5, 12.5), QPointF(10, 7.5))
    painter.drawLine(QPointF(10, 7.5), QPointF(15, 12.5))


def _down(painter: QPainter) -> None:
    painter.drawLine(QPointF(5, 7.5), QPointF(10, 12.5))
    painter.drawLine(QPointF(10, 12.5), QPointF(15, 7.5))


def _copy(painter: QPainter) -> None:
    painter.drawRoundedRect(QRectF(3, 6, 9, 10), 1, 1)
    painter.drawRoundedRect(QRectF(8, 4, 9, 10), 1, 1)


def _sun(painter: QPainter) -> None:
    painter.drawEllipse(QPointF(10, 10), 3.2, 3.2)
    for x1, y1, x2, y2 in (
        (10, 2.5, 10, 4.5),
        (10, 15.5, 10, 17.5),
        (2.5, 10, 4.5, 10),
        (15.5, 10, 17.5, 10),
        (4.7, 4.7, 6.1, 6.1),
        (13.9, 13.9, 15.3, 15.3),
        (4.7, 15.3, 6.1, 13.9),
        (13.9, 6.1, 15.3, 4.7),
    ):
        painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))


def _moon(painter: QPainter) -> None:
    moon = QPainterPath()
    moon.moveTo(13.5, 3.5)
    moon.quadTo(6, 5, 6, 11)
    moon.quadTo(6, 15.5, 11, 16.5)
    moon.quadTo(8, 13, 9.5, 9)
    moon.quadTo(10.5, 6, 13.5, 3.5)
    painter.drawPath(moon)


def _monitor(painter: QPainter) -> None:
    painter.drawRoundedRect(QRectF(2.5, 4, 15, 10), 1.5, 1.5)
    painter.drawLine(QPointF(10, 14), QPointF(10, 17))
    painter.drawLine(QPointF(6.5, 17), QPointF(13.5, 17))


def _language(painter: QPainter) -> None:
    painter.drawEllipse(QPointF(10, 10), 7, 7)
    painter.drawEllipse(QPointF(10, 10), 3, 7)
    painter.drawLine(QPointF(3, 10), QPointF(17, 10))


def _help(painter: QPainter) -> None:
    painter.drawEllipse(QPointF(10, 10), 7.5, 7.5)
    painter.drawArc(QRectF(7, 6, 6, 5), 180 * 16, 200 * 16)
    painter.drawLine(QPointF(10, 11.5), QPointF(10, 13))
    painter.drawEllipse(QPointF(10, 15.2), 0.7, 0.7)


def _info(painter: QPainter) -> None:
    painter.drawEllipse(QPointF(10, 10), 7.5, 7.5)
    painter.drawLine(QPointF(10, 9), QPointF(10, 14))
    painter.drawEllipse(QPointF(10, 6.5), 0.8, 0.8)


def _folder(painter: QPainter) -> None:
    folder = QPainterPath()
    folder.moveTo(2.5, 6)
    folder.lineTo(8, 6)
    folder.lineTo(9.5, 8)
    folder.lineTo(17.5, 8)
    folder.lineTo(17.5, 16)
    folder.lineTo(2.5, 16)
    folder.closeSubpath()
    painter.drawPath(folder)


_DRAWERS: dict[str, Callable[[QPainter], None]] = {
    "document": _document,
    "structure": _structure,
    "fields": _fields,
    "preview": _preview,
    "execute": _execute,
    "batch": _batch,
    "history": _history,
    "settings": _settings,
    "inbox": _inbox,
    "check": _check,
    "alert": _alert,
    "search": _search,
    "open": _open,
    "save": _save,
    "quit": _quit,
    "refresh": _refresh,
    "play": _play,
    "stop": _stop,
    "add": _add,
    "delete": _delete,
    "up": _up,
    "down": _down,
    "copy": _copy,
    "sun": _sun,
    "moon": _moon,
    "monitor": _monitor,
    "language": _language,
    "help": _help,
    "info": _info,
    "folder": _folder,
}


def icon_pixmap(name: str, size: int = 20, color: str = "#0d9488") -> QPixmap:
    """Draw one icon as a transparent pixmap of ``size`` logical pixels."""
    drawer = _DRAWERS.get(name)
    if drawer is None:
        raise KeyError(f"unknown icon {name!r}")
    ratio = 2
    pixmap = QPixmap(size * ratio, size * ratio)
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.scale(size / 20.0, size / 20.0)
    painter.setPen(
        QPen(
            QColor(color),
            1.6,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
    )
    painter.setBrush(Qt.BrushStyle.NoBrush)
    drawer(painter)
    painter.end()
    return pixmap


def icon(name: str, size: int = 20, color: str = "#0d9488") -> QIcon:
    """One icon as a QIcon."""
    return QIcon(icon_pixmap(name, size, color))


def tab_icon(name: str, *, dark: bool = False) -> QIcon:
    """A tab icon with muted normal, accent selected and dim disabled states."""
    palette = tokens(dark)
    result = QIcon()
    for mode, color in (
        (QIcon.Mode.Normal, palette["muted"]),
        (QIcon.Mode.Disabled, palette["dim"]),
    ):
        for state, ink in ((QIcon.State.Off, color), (QIcon.State.On, palette["acc"])):
            result.addPixmap(icon_pixmap(name, 18, ink), mode, state)
    return result


def menu_icon(name: str, *, dark: bool = False) -> QIcon:
    """A menu action icon using the accent colour, with an explicit dim disabled state.

    Menus used to mix the muted tab icon (the View menu) with the hard-coded light accent
    (every other menu). Both now use the active palette's accent and an explicit disabled
    colour, so a disabled item is visibly greyed rather than merely unresponsive.
    """
    palette = tokens(dark)
    result = QIcon()
    for mode, color in (
        (QIcon.Mode.Normal, palette["acc"]),
        (QIcon.Mode.Disabled, palette["dim"]),
    ):
        result.addPixmap(icon_pixmap(name, 18, color), mode, QIcon.State.Off)
    return result
