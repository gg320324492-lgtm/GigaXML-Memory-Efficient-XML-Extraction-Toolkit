"""The left navigation rail and the single GX brand lockup.

The rail replaces the old top tab strip. It carries the one in-app brand mark, the
grouped page list, and the window's drag handle; the page stack itself stays the
``QTabWidget`` the window already exposes, with its tab bar hidden.
"""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from gigaxml.gui.icons import tab_icon
from gigaxml.gui.logo import logo_pixmap
from gigaxml.gui.widgets.grouped_tab_bar import TAB_GROUPS
from gigaxml.gui.widgets.window_chrome import start_window_move, toggle_maximized
from gigaxml.workbench.i18n import tr

__all__ = ["Sidebar", "SidebarBrand"]


class SidebarBrand(QWidget):
    """The one in-app brand: the GX mark and the GigaXML wordmark."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("sidebar_brand")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(20, 18, 16, 18)
        layout.setSpacing(9)

        self._mark = QLabel(self)
        self._mark.setObjectName("brand_mark")
        self._mark.setPixmap(logo_pixmap(26))
        self._mark.setFixedSize(26, 26)
        self._mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._mark.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout.addWidget(self._mark)

        wordmark = QHBoxLayout()
        wordmark.setContentsMargins(0, 0, 0, 0)
        wordmark.setSpacing(0)
        giga = QLabel("Giga", self)
        giga.setObjectName("brand_giga")
        giga.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        xml = QLabel("XML", self)
        xml.setObjectName("brand_xml")
        xml.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        wordmark.addWidget(giga)
        wordmark.addWidget(xml)
        layout.addLayout(wordmark)
        layout.addStretch(1)

    def mark_label(self) -> QLabel:
        return self._mark

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt naming)
        if event.button() == Qt.MouseButton.LeftButton:
            start_window_move(self)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt naming)
        if event.button() == Qt.MouseButton.LeftButton:
            toggle_maximized(self)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class Sidebar(QWidget):
    """Grouped page navigation for the frameless window."""

    current_changed = Signal(int)

    def __init__(
        self,
        labels: Sequence[str],
        icon_names: Sequence[str],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("sidebar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedWidth(212)
        self._icon_names = tuple(icon_names)
        self._dark = False
        self._buttons: list[QPushButton] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._brand = SidebarBrand(self)
        layout.addWidget(self._brand)

        divider = QFrame(self)
        divider.setObjectName("sidebar_divider")
        divider.setFixedHeight(1)
        layout.addWidget(divider)

        nav = QWidget(self)
        nav.setObjectName("sidebar_nav")
        nav_layout = QVBoxLayout(nav)
        nav_layout.setContentsMargins(14, 8, 14, 14)
        nav_layout.setSpacing(2)

        for group_label, indices in TAB_GROUPS:
            label = QLabel(tr(group_label), nav)
            label.setObjectName("sidebar_group")
            nav_layout.addWidget(label)
            nav_layout.addSpacing(2)
            for index in indices:
                button = QPushButton(labels[index], nav)
                button.setObjectName("sidebar_item")
                button.setCheckable(True)
                button.setAutoExclusive(True)
                button.setIcon(tab_icon(self._icon_names[index]))
                button.setIconSize(QSize(18, 18))
                button.setMinimumHeight(38)
                button.setCursor(Qt.CursorShape.PointingHandCursor)
                button.clicked.connect(
                    lambda _checked=False, page=index: self.current_changed.emit(page)
                )
                nav_layout.addWidget(button)
                self._buttons.append(button)
            nav_layout.addSpacing(6)
        nav_layout.addStretch(1)
        layout.addWidget(nav, 1)

        if self._buttons:
            self._buttons[0].setChecked(True)

    def brand(self) -> SidebarBrand:
        return self._brand

    def brand_mark(self) -> QLabel:
        return self._brand.mark_label()

    def button(self, index: int) -> QPushButton:
        return self._buttons[index]

    def buttons(self) -> tuple[QPushButton, ...]:
        return tuple(self._buttons)

    def current(self) -> int:
        for index, button in enumerate(self._buttons):
            if button.isChecked():
                return index
        return -1

    def set_current(self, index: int) -> None:
        if 0 <= index < len(self._buttons):
            button = self._buttons[index]
            if not button.isChecked():
                button.setChecked(True)

    def is_dark(self) -> bool:
        return self._dark

    def set_dark(self, dark: bool) -> None:
        self._dark = dark
        for index, name in enumerate(self._icon_names):
            if index < len(self._buttons):
                self._buttons[index].setIcon(tab_icon(name, dark=dark))
