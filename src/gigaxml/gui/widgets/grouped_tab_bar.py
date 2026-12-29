"""A QTabBar with group labels, separators and an animated underline indicator."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPaintEvent,
    QPen,
    QResizeEvent,
    QShowEvent,
)
from PySide6.QtWidgets import QTabBar, QWidget

from gigaxml.gui.theme import tokens
from gigaxml.workbench.i18n import tr

__all__ = ["TAB_GROUPS", "GroupedTabBar"]

TAB_GROUPS: tuple[tuple[str, tuple[int, ...]], ...] = (
    ("Flow", (0, 1, 2, 3, 4)),
    ("Scale", (5,)),
    ("Assets", (6,)),
    ("Settings", (7,)),
)


class GroupedTabBar(QTabBar):
    """Draws group labels and a sliding accent bar over the standard tabs."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._dark = False
        self._indicator_x = 0.0
        self._indicator_width = 0.0
        self._animation = QVariantAnimation(self)
        self._animation.setDuration(200)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._animation.valueChanged.connect(self._on_indicator)
        self.currentChanged.connect(self._animate_to_current)
        self.setDrawBase(False)
        self.setExpanding(False)
        self.setUsesScrollButtons(True)

    def set_dark(self, dark: bool) -> None:
        if dark != self._dark:
            self._dark = dark
            self.update()

    def _on_indicator(self, value: object) -> None:
        if isinstance(value, (tuple, list)) and len(value) == 2:
            self._indicator_x = float(value[0])
            self._indicator_width = float(value[1])
            self.update()

    def _animate_to_current(self, index: int) -> None:
        rect = self.tabRect(index)
        if not rect.isValid():
            return
        start_x = self._indicator_x if self._indicator_width else float(rect.x())
        start_width = self._indicator_width or float(rect.width())
        self._animation.stop()
        self._animation.setStartValue((start_x, start_width))
        self._animation.setEndValue((float(rect.x()), float(rect.width())))
        self._animation.start()

    def _sync_indicator(self) -> None:
        rect = self.tabRect(self.currentIndex())
        if rect.isValid():
            self._indicator_x = float(rect.x())
            self._indicator_width = float(rect.width())
            self.update()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 (Qt naming)
        super().showEvent(event)
        self._sync_indicator()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt naming)
        super().resizeEvent(event)
        self._sync_indicator()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 (Qt naming)
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        palette = tokens(self._dark)

        for boundary in (4, 5, 6):
            left = self.tabRect(boundary)
            right = self.tabRect(boundary + 1)
            if left.isValid() and right.isValid():
                x = (left.right() + right.left()) / 2.0
                painter.setPen(QPen(QColor(palette["line2"]), 1))
                painter.drawLine(int(x), 22, int(x), self.height() - 10)

        label_font = QFont(self.font())
        label_font.setPointSizeF(8.0)
        label_font.setWeight(QFont.Weight.DemiBold)
        label_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.2)
        painter.setFont(label_font)
        painter.setPen(QColor(palette["dim"]))
        for label, indices in TAB_GROUPS:
            rect = self.tabRect(indices[0])
            if rect.isValid():
                painter.drawText(rect.x() + 14, 15, tr(label).upper())

        if self._indicator_width > 0:
            y = self.height() - 4.0
            gradient = QLinearGradient(
                self._indicator_x, 0.0, self._indicator_x + self._indicator_width, 0.0
            )
            gradient.setColorAt(0.0, QColor(palette["acc"]))
            gradient.setColorAt(0.55, QColor(palette["acc2"]))
            gradient.setColorAt(1.0, QColor(palette["blue"]))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(gradient))
            width = max(0.0, self._indicator_width - 16.0)
            painter.drawRoundedRect(QRectF(self._indicator_x + 8.0, y, width, 3.0), 1.5, 1.5)
